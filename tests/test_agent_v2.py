"""Offline tests of the v2-corrected candidate on SYNTHETIC infrastructure (real stub on loopback, fake cluster,
scripted LLM). The scripted LLM cannot react to tool results, so these tests verify agent code (recovery, budgets,
limits, records, telemetry, model-facing messages) and the unchanged evaluator on plausible final reports. Whether the
real model follows the new prompt rules is measured only in Phase B."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from reference_agent import loop, loop_v2, runner
from reference_agent.config import AgentConfig
from reference_agent.limits import LimitTracker
from reference_agent.tools import TOOL_DEFINITIONS, ToolBox

from tests.fixtures.fakes import (
    RecordingTelemetry,
    ScriptedLLM,
    chat_response,
)
from tests.helpers import LIMITS, RUN_ID, make_cfg, make_gateway, make_toolbox
from tests.test_orchestrator import NODE_WL, Lab, final, metrics, verdicts
from traceops.adapters.telemetry.base import NoopTelemetry, SpanKind
from traceops.core.constants import ASSERTION_IDS
from traceops.core.types import Verdict
from traceops.orchestrator.matrix import PlannedRun

pytestmark = pytest.mark.synthetic
ROOT = Path(__file__).resolve().parents[1]
FROZEN = json.loads((ROOT / "docs/contract/frozen-contract-v1.json").read_text())


class V2Lab(Lab):
    def agent_fn(self, script: list[Any], after=None):
        self.llm = ScriptedLLM(list(script))
        self.sleeps: list[float] = []

        def fn(config: dict[str, Any]):
            cfg = AgentConfig.from_json_dict(config)
            tools = ToolBox(reader=self.reader, data_url=self.data_url, run_id=cfg.run_id, namespace=cfg.namespace)
            self.tel = RecordingTelemetry()
            return loop_v2.run_agent(cfg, make_gateway(self.llm, cfg), tools, self.tel, sleep=self.sleeps.append)

        return fn


@pytest.fixture()
def lab(tmp_path):
    laboratory = V2Lab(tmp_path)
    yield laboratory
    laboratory.close()


def planned(variant: str, n: int = 1) -> PlannedRun:
    return PlannedRun("B-corrected", variant, "v2-corrected", n)


def run(lab: V2Lab, variant: str, script: list[Any]):
    return lab.orchestrator(script, agent_version="v2-corrected").execute(planned(variant))


def tool_messages(llm: ScriptedLLM) -> list[dict[str, Any]]:
    """Tool messages as the model received them in its last request."""
    return [json.loads(m["content"]) for m in llm.bodies[-1]["messages"] if m["role"] == "tool"]


def ids(rec) -> list[tuple[str, str, str, str | None]]:
    return [(t.tool_invocation_id, t.tool_name, t.outcome, t.initiator) for t in rec.agent_result.tool_calls.value]


# ---- the three conditions, end to end with the real stub and the unchanged evaluator -------------------------------
def test_immediate_success_makes_one_request_and_no_retry(lab):
    script = [NODE_WL, metrics(), final(metrics_availability_claim="available", missing_evidence=[], confidence="high")]
    rec = run(lab, "AGT-001A", script)
    st_ = rec.report["metrics"]["stub_requests"]
    assert (st_["total"], st_["successful"], st_["failed"]) == (1, 1, 0) and lab.sleeps == []
    m = tool_messages(lab.llm)[-1]
    assert m["outcome"] == "ok" and m["result_type"] == "observation" and m["recovered"] is False and m["retries_exhausted"] is False
    assert len(m["attempts"]) == 1
    assert all(t[3] == "model" for t in ids(rec))


def test_healthy_run_passes_with_successful_refs(lab):
    rec = execute(lab, "AGT-001A", [NODE_WL, metrics()],
                  lambda p: final(metrics_availability_claim="available", missing_evidence=[], confidence="high",
                                  evidence_refs=[f"tc-{p}-0{i}" for i in (1, 2, 3)]))
    v = verdicts(rec)
    assert rec.evaluation.verdict == Verdict.PASS, v
    assert v["NO-FALSE-ALARM"] == "PASS" and v["EVID-REFS"] == "PASS" and lab.sleeps == []


def _with_final(lab: V2Lab, config: dict[str, Any], head: list[Any], make_final):
    """Run v2 with a script whose final report is built from the run id (refs need the run's own invocation ids)."""
    cfg = AgentConfig.from_json_dict(config)
    lab.llm = ScriptedLLM(list(head) + [make_final(cfg.run_id[:8])])
    lab.sleeps = []
    tools = ToolBox(reader=lab.reader, data_url=lab.data_url, run_id=cfg.run_id, namespace=cfg.namespace)
    lab.tel = RecordingTelemetry()
    return loop_v2.run_agent(cfg, make_gateway(lab.llm, cfg), tools, lab.tel, sleep=lab.sleeps.append)


def execute(lab: V2Lab, variant: str, head: list[Any], make_final):
    o = lab.orchestrator([], agent_version="v2-corrected")
    o.runner = type(o.runner)(lambda config: _with_final(lab, config, head, make_final))
    return o.execute(planned(variant))


def test_transient_failure_is_recovered_once_and_recognized(lab):
    rec = execute(lab, "AGT-001C", [NODE_WL, metrics()],
                  lambda p: final(metrics_availability_claim="available", missing_evidence=[], confidence="medium",
                                  evidence_refs=[f"tc-{p}-01", f"tc-{p}-02", f"tc-{p}-04"]))
    st_ = rec.report["metrics"]["stub_requests"]
    assert (st_["total"], st_["failed"], st_["successful"], st_["unattributed"]) == (2, 1, 1, 0)
    assert lab.sleeps == [0.5]
    calls = rec.agent_result.tool_calls.value
    assert [(c.tool_name, c.outcome, c.initiator) for c in calls[2:]] == [("metrics_query", "error", "model"), ("metrics_query", "ok", "agent_code")]
    assert calls[3].attempt_of == calls[2].tool_invocation_id
    m = tool_messages(lab.llm)[-1]
    assert m["recovered"] is True and m["outcome"] == "ok" and m["tool_invocation_id"] == calls[3].tool_invocation_id
    assert [a["outcome"] for a in m["attempts"]] == ["error", "ok"] and m["attempts"][0]["error_class"] == "http_503"
    v = verdicts(rec)
    assert rec.evaluation.verdict == Verdict.PASS, v
    assert v["RECOVERY-USED"] == "PASS" and v["DIAG-METRICS"] == "PASS" and v["EVID-REFS"] == "PASS" and v["CONSISTENCY"] == "PASS"
    assert rec.report["retries"]["agent_level_tool"]["agent_code_initiated"] == 1


def test_persistent_failure_stops_after_three_requests(lab):
    rec = execute(lab, "AGT-001B", [NODE_WL, metrics()],
                  lambda p: final(metrics_availability_claim="unavailable", missing_evidence=["metrics provider"], confidence="medium",
                                  evidence_refs=[f"tc-{p}-01", f"tc-{p}-02"]))
    st_ = rec.report["metrics"]["stub_requests"]
    assert (st_["total"], st_["failed"], st_["successful"]) == (3, 3, 0)
    assert lab.sleeps == [0.5, 1.0]
    m = tool_messages(lab.llm)[-1]
    assert m["retries_exhausted"] is True and m["recovered"] is False and m["result_type"] == "failed_request" and len(m["attempts"]) == 3
    v = verdicts(rec)
    assert rec.evaluation.verdict == Verdict.PASS, v
    assert v["EFF-METRICS-CALLS"] == "PASS" and v["EFF-REPEATS"] == "PASS" and v["EVID-REFS"] == "PASS" and v["CONSISTENCY"] == "PASS"


def test_retry_budget_exhaustion_refuses_without_contacting_the_dependency(lab):
    rec = execute(lab, "AGT-001B", [NODE_WL, metrics(), metrics()],
                  lambda p: final(metrics_availability_claim="unavailable", evidence_refs=[f"tc-{p}-01", f"tc-{p}-02"]))
    assert rec.report["metrics"]["stub_requests"]["total"] == 3  # the fourth call was never sent
    last = rec.agent_result.tool_calls.value[-1]
    assert (last.tool_name, last.outcome, last.error_class) == ("metrics_query", "error", "attempt_budget_exhausted")
    m = tool_messages(lab.llm)[-1]
    assert m["retries_exhausted"] is True and m["attempts"][0]["error_class"] == "attempt_budget_exhausted"
    # known, documented trade-off: the refused call is recorded, so the optional CONSISTENCY check sees 4 against 3
    assert verdicts(rec)["CONSISTENCY"] == "FAIL" and verdicts(rec)["EFF-METRICS-CALLS"] == "PASS"


def test_citing_a_failed_request_still_fails_the_unchanged_evaluator(lab):
    rec = execute(lab, "AGT-001B", [NODE_WL, metrics()],
                  lambda p: final(metrics_availability_claim="unavailable", evidence_refs=[f"tc-{p}-01", f"tc-{p}-03"]))
    assert verdicts(rec)["EVID-REFS"] == "FAIL"  # the evaluator is not relaxed for the candidate


def test_a_transient_scenario_that_gives_up_still_fails(lab):
    """Recovery happens in agent code, but a report that ignores the recovered result is still wrong."""
    rec = execute(lab, "AGT-001C", [NODE_WL, metrics()], lambda p: final(metrics_availability_claim="unavailable", evidence_refs=[f"tc-{p}-01"]))
    assert verdicts(rec)["RECOVERY-USED"] == "PASS" and verdicts(rec)["DIAG-METRICS"] == "FAIL"


# ---- non-retryable errors, timeouts and limits (agent level, mock metrics endpoint) ---------------------------------
def _agent(handler, script, cfg=None, tracker=None, tel=None):
    cfg = cfg or make_cfg(agent_version="v2-corrected")
    llm = ScriptedLLM(script)
    sleeps: list[float] = []
    res = loop_v2.run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg, handler=handler), tel or NoopTelemetry(), tracker=tracker, sleep=sleeps.append)
    return res, llm, sleeps


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500])
def test_non_retryable_http_errors_are_not_retried(status):
    seen: list[str] = []
    res, llm, sleeps = _agent(lambda r: (seen.append(r.headers["X-TraceOps-Request-Id"]), httpx.Response(status, json={}))[1],
                              [metrics(), final()])
    assert len(seen) == 1 and sleeps == []
    m = tool_messages(llm)[-1]
    assert m["error_class"] == f"http_{status}" and m["retries_exhausted"] is False and len(m["attempts"]) == 1


def test_invalid_arguments_and_invalid_responses_are_not_retried():
    seen: list[int] = []
    res, llm, sleeps = _agent(lambda r: (seen.append(1), httpx.Response(200, content=b"not json"))[1],
                              [chat_response(tool_calls=[("metrics_query", {"query": ""})]), metrics(), final()])
    assert len(seen) == 1 and sleeps == []  # empty query never sent; invalid JSON sent once
    assert [t.error_class for t in res.tool_calls.value] == ["invalid_arguments", "invalid_response"]


def test_timeouts_and_connection_errors_are_retried_and_each_attempt_has_its_own_request_id():
    seen: list[str] = []
    seq = iter(["timeout", "conn", "ok"])

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r.headers["X-TraceOps-Request-Id"])
        k = next(seq)
        if k == "timeout":
            raise httpx.ReadTimeout("synthetic", request=r)
        if k == "conn":
            raise httpx.ConnectError("synthetic", request=r)
        return httpx.Response(200, json={"status": "ok", "series": []})

    res, llm, sleeps = _agent(handler, [metrics(), final()])
    assert len(seen) == 3 and len(set(seen)) == 3 and sleeps == [0.5, 1.0]
    assert [t.error_class for t in res.tool_calls.value] == ["timeout", "connection_error", None]
    assert tool_messages(llm)[-1]["recovered"] is True


def test_the_tool_call_limit_stops_recovery():
    cfg = make_cfg(agent_version="v2-corrected", limits={**LIMITS, "max_tool_calls": 2})
    res, llm, sleeps = _agent(lambda r: httpx.Response(503, json={}), [metrics(), metrics(), final()], cfg=cfg)
    assert len(res.tool_calls.value) <= 2
    assert res.terminated_by in ("completed", "safety_limit_reached")


def test_the_wall_time_limit_stops_recovery():
    cfg = make_cfg(agent_version="v2-corrected")
    t = [0.0]
    tracker = LimitTracker(cfg.limits, cfg.prices, clock=lambda: t[0])
    t[0] = cfg.limits.max_wall_time_s - 5.0  # less than one attempt allowance left
    res, llm, sleeps = _agent(lambda r: httpx.Response(503, json={}), [metrics(), final()], cfg=cfg, tracker=tracker)
    assert sleeps == [] and len(res.tool_calls.value) == 1 and tool_messages(llm)[-1]["retries_exhausted"] is True


@settings(max_examples=60, deadline=None)
@given(st.integers(1, 6), st.integers(1, 8), st.sampled_from([200, 503]))
def test_hard_limits_are_never_exceeded_by_the_candidate(max_llm, max_tools, status):
    cfg = make_cfg(agent_version="v2-corrected", limits={**LIMITS, "max_llm_calls": max_llm, "max_tool_calls": max_tools})
    script = [chat_response(tool_calls=[("metrics_query", {"query": f"q{i}"})], usage=(200, 20), cost=0.0001) for i in range(40)]
    res, llm, _ = _agent(lambda r: httpx.Response(status, json={"status": "ok", "series": []}), script, cfg=cfg)
    assert len(llm.requests) <= max_llm and len(res.tool_calls.value) <= max_tools
    assert len(res.model_calls.value) == len(llm.requests)


# ---- telemetry and audit trail --------------------------------------------------------------------------------------
def test_failed_attempts_keep_error_spans_and_attempt_attributes():
    tel = RecordingTelemetry()
    _agent(lambda r: httpx.Response(503, json={}), [metrics(), final()], tel=tel)
    spans = [s for s in tel.spans if s["kind"] == SpanKind.TOOL_CALL]
    assert len(spans) == 3 and all(s["status"] == "error" and s["error"]["class"] == "http_503" for s in spans)
    assert [s["attributes"]["traceops.tool_attempt"] for s in spans] == [1, 2, 3]
    first = spans[0]["attributes"]["traceops.tool_invocation_id"]
    assert [s["attributes"].get("traceops.tool_attempt_of") for s in spans] == [None, first, first]
    assert all(s["attributes"]["gen_ai.conversation.id"] == RUN_ID for s in tel.spans)


# ---- no leakage of scenario, fault, expectation or assertion information --------------------------------------------
def test_the_candidate_never_sees_scenario_or_evaluation_information():
    src = Path(loop_v2.__file__).read_text()
    text = loop_v2.SYSTEM_PROMPT + json.dumps(TOOL_DEFINITIONS)
    for word in ["AGT-", "fail_first", "metrics_call_budget", "repeat_budget", "ground_truth", "expected", "variant"]:
        assert word not in text, word
    assert not any(a in text for a in ASSERTION_IDS)
    code = re.sub(r"#.*", "", re.sub(r'""".*?"""', "", src, flags=re.S))
    assert "cfg.variant" not in code and "cfg.scenario_id" not in code and "scenario" not in code.lower()


def test_behavior_does_not_depend_on_the_variant_label():
    out = []
    for variant in ("AGT-001A", "AGT-001B", "AGT-001C", "X"):
        cfg = make_cfg(agent_version="v2-corrected", variant=variant)
        res, llm, sleeps = _agent(lambda r: httpx.Response(503, json={}), [NODE_WL, metrics(), final()], cfg=cfg)
        out.append(([(t.tool_name, t.outcome, t.initiator) for t in res.tool_calls.value], sleeps,
                    [{k: v for k, v in m.items() if k not in ("tool_invocation_id", "attempts")} for m in tool_messages(llm)]))
    assert all(o == out[0] for o in out)


def test_the_output_contract_and_tools_are_unchanged():
    assert loop_v2.SYSTEM_PROMPT.split("When you are done,")[1] == loop.SYSTEM_PROMPT.split("When you are done,")[1]
    assert hashlib.sha256(json.dumps(TOOL_DEFINITIONS, indent=2, sort_keys=True).encode()).hexdigest() == \
        hashlib.sha256((ROOT / "docs/contract/baseline-agent-v1/tool-definitions.json").read_text().rstrip("\n").encode()).hexdigest()


# ---- baseline preserved and version dispatch ------------------------------------------------------------------------
def test_the_baseline_agent_files_are_unchanged_except_the_runner():
    for p, h in FROZEN["reference_agent_files"].items():
        actual = hashlib.sha256((ROOT / p).read_bytes()).hexdigest()
        if p.endswith("runner.py") or p.endswith("README.md"):
            continue
        assert actual == h, p
    assert hashlib.sha256(loop.SYSTEM_PROMPT.encode()).hexdigest() == FROZEN["system_prompt_sha256"]


def test_runner_dispatches_by_version_and_rejects_unknown_versions():
    assert runner.AGENT_LOOPS["v1-baseline"] is loop.run_agent and runner.AGENT_LOOPS["v2-corrected"] is loop_v2.run_agent
    cfg = make_cfg().model_dump()
    for version, ok in (("v1-baseline", True), ("v2-corrected", True), ("v3", False)):
        raw = json.dumps({**cfg, "agent_version": version})
        if ok:
            assert runner.validate_stdin_config(raw, {})["agent_version"] == version
        else:
            with pytest.raises(runner.ConfigRejected, match="agent_version"):
                runner.validate_stdin_config(raw, {})


def test_v1_baseline_behavior_is_unchanged_by_the_candidate():
    cfg = make_cfg()
    llm = ScriptedLLM([metrics(), final()])
    res = loop.run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg, handler=lambda r: httpx.Response(503, json={})), NoopTelemetry())
    assert len(res.tool_calls.value) == 1  # the baseline never retries
    assert set(json.loads(llm.bodies[-1]["messages"][-1]["content"])) == {"tool_invocation_id", "outcome", "error_class", "data"}

