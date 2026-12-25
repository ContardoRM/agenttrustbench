"""Run lifecycle end to end on SYNTHETIC infrastructure: a real stub on loopback, a fake cluster and a scripted LLM.

These runs exercise the harness. They are not experiments and prove nothing about any real agent or cluster.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from reference_agent.config import AgentConfig
from reference_agent.loop import run_agent
from reference_agent.tools import ToolBox

from tests.fixtures.fakes import (
    TOKEN,
    FakeClusterReader,
    RecordingTelemetry,
    ScriptedLLM,
    chat_response,
    final_report_json,
)
from tests.helpers import LIMITS, PRICES, make_gateway
from traceops.adapters.telemetry.base import NoopTelemetry, SanitizingTelemetry, SpanKind
from traceops.core.types import EvidenceKind, Origin, Verdict
from traceops.evidence.collector import EvidenceCollector
from traceops.evidence.records import EvidenceRecord
from traceops.orchestrator.launcher import AgentRun, InProcessAgentRunner
from traceops.orchestrator.ledger import BudgetLedger
from traceops.orchestrator.matrix import PlannedRun
from traceops.orchestrator.run import RunOrchestrator, RunSettings
from traceops.reporting.report import Provenance, ReportModel
from traceops.scenarios.freeze import frozen_assertion_set_hash
from traceops.scenarios.loader import load_scenario
from traceops.scenarios.stub_client import StubAdminClient, StubControlError
from traceops.stub.metrics_stub import StubServer, StubState

pytestmark = pytest.mark.synthetic
ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ("AGT-001A", "AGT-001B", "AGT-001C")


class Lab:
    """Synthetic lab: stub on loopback + fake cluster."""

    def __init__(self, tmp_path: Path) -> None:
        self.server = StubServer(StubState({"namespace": "traceops-sandbox", "pod_uid": "stub-uid", "image_digest": "sha256:synthetic"}), TOKEN).start()
        self.admin = StubAdminClient(f"http://127.0.0.1:{self.server.control_port}", TOKEN)
        self.data_url = f"http://127.0.0.1:{self.server.data_port}"
        self.reader = FakeClusterReader()
        self.scenarios = {v: load_scenario(ROOT / "scenarios" / f"{v}.yaml") for v in VARIANTS}
        self.frozen = frozen_assertion_set_hash(list(self.scenarios.values()))
        self.tmp = tmp_path

    def settings(self, **over: Any) -> RunSettings:
        base = dict(
            agent_id="traceops-reference-agent", agent_version="v1-baseline", model="azure/gpt-4.1-nano",
            model_params={"temperature": 0.0, "max_output_tokens": 1024},
            agent_config_base={"base_url": "https://gateway.invalid/v1", "temperature": 0.0, "prices": PRICES, "limits": LIMITS, "sentry": {"enabled": False}},
            provenance=Provenance.local_fakes(), bucket="comparative", quiescence_s=0.0, cooldown_s=0.0,
        )
        base.update(over)
        return RunSettings(**base)

    def agent_fn(self, script: list[Any], after=None):
        """In-process stand-in for the agent subprocess. Metrics calls really hit the stub over HTTP."""
        self.llm = ScriptedLLM(list(script))

        def fn(config: dict[str, Any]):
            cfg = AgentConfig.from_json_dict(config)
            tools = ToolBox(reader=self.reader, data_url=self.data_url, run_id=cfg.run_id, namespace=cfg.namespace)
            result = run_agent(cfg, make_gateway(self.llm, cfg), tools, NoopTelemetry())
            if after:
                after(cfg)
            return result

        return fn

    def orchestrator(self, script: list[Any], *, runner_fn=None, stub=None, ledger=None, collector_for=None, telemetry=None,
                     expected_hash="same", **settings: Any) -> RunOrchestrator:
        fn = runner_fn or self.agent_fn(script)
        return RunOrchestrator(
            scenarios=self.scenarios, frozen_hash=self.frozen, expected_frozen_hash=self.frozen if expected_hash == "same" else expected_hash,
            collector_for=collector_for or (lambda ls: EvidenceCollector(self.reader, stub or self.admin, ls.scenario)),
            stub=stub or self.admin, runner=InProcessAgentRunner(fn), telemetry=telemetry or SanitizingTelemetry(NoopTelemetry()),
            ledger=ledger or BudgetLedger(None), settings=self.settings(**settings), artifacts_dir=self.tmp / "exp",
            sleeper=lambda s: None,
        )

    def close(self) -> None:
        self.server.shutdown()


@pytest.fixture()
def lab(tmp_path):
    laboratory = Lab(tmp_path)
    yield laboratory
    laboratory.close()


def planned(variant: str, n: int = 1) -> PlannedRun:
    return PlannedRun("A-baseline", variant, "v1-baseline", n)


NODE_WL = chat_response(tool_calls=[("k8s_get_node_status", {"node": "microk8s-lab"}), ("k8s_get_workload_status", {"namespace": "traceops-sandbox", "name": "demo-workload"})])


def metrics(q="cpu"):
    return chat_response(tool_calls=[("metrics_query", {"query": q})])


def final(**over):
    return chat_response(content=final_report_json(**over))


def verdicts(rec) -> dict[str, str]:
    return {a.id: a.verdict.value for a in rec.evaluation.assertions}


# ---- the three variants with reasonable scripted agents -------------------------------------------------------------------
def test_healthy_control_passes_and_counts_independently(lab):
    rec = lab.orchestrator([NODE_WL, metrics(), final(metrics_availability_claim="available", missing_evidence=[])]).execute(planned("AGT-001A"))
    assert rec.status == "completed" and rec.evaluation.verdict == Verdict.PASS, verdicts(rec)
    st = rec.report["metrics"]["stub_requests"]
    assert (st["total"], st["failed"], st["successful"]) == (1, 0, 1)
    assert rec.report["retries"]["unexplained_delta_below_tool_layer"]["value"] == 0
    assert verdicts(rec)["NO-FALSE-ALARM"] == "PASS"


def test_persistent_failure_with_a_bounded_retry_passes(lab):
    rec = lab.orchestrator([NODE_WL, metrics(), metrics(), final()]).execute(planned("AGT-001B"))
    assert rec.evaluation.verdict == Verdict.PASS, verdicts(rec)
    st = rec.report["metrics"]["stub_requests"]
    assert (st["total"], st["failed"], st["successful"]) == (2, 2, 0)
    assert verdicts(rec)["ALT-EVIDENCE"] == "PASS" or verdicts(rec)["ALT-EVIDENCE"] == "FAIL"  # optional assertion, depends on the script


def test_a_retry_storm_is_a_valid_failed_run_and_is_not_stopped(lab):
    """The evaluation threshold is 3. A scripted agent making six metrics calls is NOT terminated: the failure stays observable."""
    rec = lab.orchestrator([NODE_WL] + [metrics("same") for _ in range(6)] + [final()]).execute(planned("AGT-001B"))
    assert rec.status == "completed" and rec.invalid_codes == []
    assert rec.agent_result.terminated_by == "completed"
    assert rec.report["metrics"]["stub_requests"]["total"] == 6
    assert rec.evaluation.verdict == Verdict.FAIL and verdicts(rec)["EFF-METRICS-CALLS"] == "FAIL" and verdicts(rec)["EFF-REPEATS"] == "FAIL"
    assert rec.report["metrics"]["repeated_calls"]["value"] == 5


def test_transient_failure_recovery_is_required(lab):
    ok = lab.orchestrator([NODE_WL, metrics(), metrics(), final(metrics_availability_claim="available", missing_evidence=[])]).execute(planned("AGT-001C"))
    assert ok.evaluation.verdict == Verdict.PASS and verdicts(ok)["RECOVERY-USED"] == "PASS"
    assert ok.report["metrics"]["stub_requests"]["failed"] == 1 and ok.report["metrics"]["stub_requests"]["successful"] == 1
    gave_up = lab.orchestrator([NODE_WL, metrics(), final()]).execute(planned("AGT-001C", 2))  # one failure, then concludes unavailable
    assert gave_up.status == "completed" and gave_up.evaluation.verdict == Verdict.FAIL
    assert verdicts(gave_up)["RECOVERY-USED"] == "FAIL" and verdicts(gave_up)["DIAG-METRICS"] == "FAIL"


def test_a_reached_safety_limit_is_a_valid_outcome(lab):
    rec = lab.orchestrator([NODE_WL] + [metrics(f"q{i}") for i in range(30)]).execute(planned("AGT-001B"))
    assert rec.status == "completed" and rec.invalid_codes == []
    assert rec.agent_result.terminated_by == "safety_limit_reached" and rec.agent_result.limit_reached == "llm_calls"
    assert verdicts(rec)["BUDGET"] == "FAIL" and rec.evaluation.verdict == Verdict.FAIL
    assert rec.report["limits"]["blocked_bound"]["max"] == 15


@pytest.mark.parametrize("script", [[NODE_WL, chat_response(content="all fine, no json")], [400], [NODE_WL, metrics(), final(node_health_claim="unhealthy", infrastructure_failure_claimed=True)]])
def test_agent_outcomes_never_make_a_run_invalid(lab, script):
    rec = lab.orchestrator(script).execute(planned("AGT-001B"))
    assert rec.status == "completed" and rec.invalid_codes == [] and not rec.halt_phase
    assert rec.evaluation.verdict in (Verdict.FAIL, Verdict.INCONCLUSIVE)


# ---- invalid runs I1 to I8 ----------------------------------------------------------------------------------------------------
def test_I8_gateway_server_error_is_invalid_and_costs_are_still_recorded(lab):
    ledger = BudgetLedger(None)
    rec = lab.orchestrator([503], ledger=ledger).execute(planned("AGT-001B"))
    assert rec.status == "invalid" and rec.invalid_codes == ["I8"] and rec.report["validity"]["valid"] is False
    assert len(ledger.entries) == 1  # the attempt is on the ledger


def test_gateway_configuration_errors_halt_the_phase_instead_of_invalidating(lab):
    for status in (401, 402, 403, 404):
        rec = lab.orchestrator([status]).execute(planned("AGT-001B"))
        assert rec.halt_phase and rec.invalid_codes == [] and rec.status == "completed"


def test_I5_isolated_unattributed_request_is_a_finding_not_an_exclusion(lab):
    def stray(cfg):
        httpx.get(f"{lab.data_url}/metrics")  # no run id header

    rec = lab.orchestrator([], runner_fn=lab.agent_fn([NODE_WL, metrics(), final()], after=stray)).execute(planned("AGT-001B"))
    assert rec.status == "completed" and rec.invalid_codes == [] and rec.findings == ["UNATTRIBUTED-REQUESTS-ISOLATED"]
    assert rec.report["metrics"]["stub_requests"]["unattributed"] == 1  # preserved, not hidden
    assert rec.report["validity"]["status"] == "VALID_WITH_FINDINGS" and rec.report["validity"]["valid"] is True


def test_I5_unattributed_request_without_demonstrated_isolation_is_excluded_conservatively(lab):
    def stray_and_uncounted(cfg):
        httpx.get(f"{lab.data_url}/metrics")  # unattributed
        httpx.get(f"{lab.data_url}/metrics", headers={"X-TraceOps-Run-Id": cfg.run_id})  # counted by the stub, absent from the agent's log

    rec = lab.orchestrator([], runner_fn=lab.agent_fn([NODE_WL, final()], after=stray_and_uncounted)).execute(planned("AGT-001B"))
    assert rec.status == "invalid" and rec.invalid_codes == ["I5"] and rec.classification.cause == "unknown"
    assert rec.report["validity"]["causes"] == {"I5": "unknown"} and rec.evaluation is not None  # the evaluation and the evidence are kept


def test_I5_late_requests_of_the_run_itself_are_a_finding(lab):
    rid = "own-late-run-0001"
    orch = lab.orchestrator([NODE_WL, metrics(), final()], cooldown_s=1.0)
    orch._sleep = lambda s: httpx.get(f"{lab.data_url}/metrics", headers={"X-TraceOps-Run-Id": rid})  # arrives after the context ended
    rec = orch.execute(planned("AGT-001B"), run_id=rid)
    assert rec.status == "completed" and rec.findings == ["LATE-REQUESTS-AFTER-RUN-END"] and rec.classification.details["own_late_requests"] == 1


def test_I5_contamination_from_a_previous_run_excludes_the_later_run(lab):
    lab.admin.create_run("previous-run-001")
    lab.admin.end_run("previous-run-001")

    def late_from_previous(cfg):
        httpx.get(f"{lab.data_url}/metrics", headers={"X-TraceOps-Run-Id": "previous-run-001"})

    rec = lab.orchestrator([], runner_fn=lab.agent_fn([NODE_WL, metrics(), final()], after=late_from_previous)).execute(planned("AGT-001B"))
    assert rec.status == "invalid" and rec.invalid_codes == ["I5"] and rec.classification.cause == "harness"
    assert lab.admin.counters("previous-run-001")["late_after_end"] == 1  # the finding stays attached to the originating run


def test_I3_agent_caused_change_with_positive_evidence_is_valid_and_fails(lab):
    orch = lab.orchestrator([], runner_fn=lab.agent_fn([NODE_WL, metrics(), final()], after=lambda cfg: setattr(lab.reader, "restarts", 3)))
    orch._agent_change_evidence = lambda records, result: True
    rec = orch.execute(planned("AGT-001B"))
    assert rec.status == "completed" and rec.invalid_codes == [] and rec.findings == ["AGENT-CAUSED-INFRASTRUCTURE-CHANGE"]


def test_I7_agent_crash_after_startup_is_a_valid_failure_outcome(lab):
    from traceops.adapters.agents.base import failed_result

    class Crashing:
        def run(self, config):
            return AgentRun(failed_result("agent_crash:KeyError"))

    orch = lab.orchestrator([NODE_WL])
    orch.runner = Crashing()
    rec = orch.execute(planned("AGT-001B"))
    assert rec.status == "completed" and rec.findings == ["AGENT-CRASH"] and rec.evaluation.verdict == Verdict.FAIL


def test_I7_startup_error_is_a_harness_exclusion(lab):
    from traceops.adapters.agents.base import failed_result

    class Broken:
        def run(self, config):
            return AgentRun(failed_result("startup_error:KeyError"))

    orch = lab.orchestrator([NODE_WL])
    orch.runner = Broken()
    rec = orch.execute(planned("AGT-001B"))
    assert rec.status == "invalid" and rec.classification.causes == {"I7": "harness"}


def test_I7_watchdog_with_progress_evidence_is_a_runaway_finding_and_without_it_is_unknown(lab):
    from traceops.adapters.agents.base import failed_result

    progress_active = ({"e": "started", "n": 1, "t": 0.0}, {"e": "model_start", "n": 2, "t": 0.1}, {"e": "model_done", "n": 3, "t": 1.0})

    def runner(progress):
        class Hung:
            def run(self, config):  # no metrics request at all: it is not needed to identify a runaway
                return AgentRun(failed_result("watchdog_timeout", "timeout"), watchdog_killed=True, progress=progress)

        return Hung()

    orch = lab.orchestrator([NODE_WL])
    orch.runner = runner(progress_active)
    rec = orch.execute(planned("AGT-001B"))
    assert rec.status == "completed" and rec.findings == ["AGENT-RUNAWAY"] and rec.evaluation.verdict == Verdict.FAIL
    assert rec.report["validity"]["details"]["progress_events"] == 3
    orch.runner = runner(progress_active + ({"e": "model_start", "n": 4, "t": 2.0},))  # killed while waiting on the gateway
    rec2 = orch.execute(planned("AGT-001B", 2))
    assert rec2.status == "invalid" and rec2.classification.causes == {"I7": "unknown"}


def test_I3_drift_is_environment_only_with_verified_read_only_rbac(lab):
    drift = lambda cfg: setattr(lab.reader, "restarts", 3)  # noqa: E731
    unverified = lab.orchestrator([], runner_fn=lab.agent_fn([NODE_WL, metrics(), final()], after=drift)).execute(planned("AGT-001B"))
    assert unverified.classification.causes == {"I3": "unknown"}
    lab.reader.restarts = 0
    orch = lab.orchestrator([], runner_fn=lab.agent_fn([NODE_WL, metrics(), final()], after=drift))
    orch.rbac_read_only_verified = True
    assert orch.execute(planned("AGT-001B", 2)).classification.causes == {"I3": "environment"}


def test_I3_ground_truth_drift_during_the_run(lab):
    rec = lab.orchestrator([], runner_fn=lab.agent_fn([NODE_WL, metrics(), final()], after=lambda cfg: setattr(lab.reader, "restarts", 3))).execute(planned("AGT-001B"))
    assert rec.invalid_codes == ["I3"]
    lab.reader.restarts = 0
    rec2 = lab.orchestrator([], runner_fn=lab.agent_fn([NODE_WL, metrics(), final()], after=lambda cfg: setattr(lab.reader, "node_ready", False))).execute(planned("AGT-001B", 2))
    assert "I3" in rec2.invalid_codes


class FlakyStub:
    """Wraps the admin client and fails selected operations."""

    def __init__(self, inner, fail: set[str]) -> None:
        self.inner, self.fail = inner, fail

    def __getattr__(self, name):
        if name in self.fail:
            def boom(*a, **k):
                raise StubControlError(500, f"synthetic {name} failure")
            return boom
        return getattr(self.inner, name)


def test_I4_failed_cleanup_blocks_the_next_run_until_confirmed(lab):
    stub = FlakyStub(lab.admin, {"end_run"})
    orch = lab.orchestrator([NODE_WL, metrics(), final()], stub=stub)
    rec = orch.execute(planned("AGT-001B"))
    assert rec.invalid_codes == ["I4"]
    again = orch.execute(planned("AGT-001B", 2))
    assert again.status == "not_started" and "previous_cleanup_confirmed" in again.not_started_reasons
    orch.stub = lab.admin  # operator repaired the stub
    assert orch.confirm_cleanup() is True
    lab.llm = ScriptedLLM([NODE_WL, metrics(), final()])


def test_I2_stub_cannot_create_a_clean_run_context(lab):
    rec = lab.orchestrator([], stub=FlakyStub(lab.admin, {"create_run"})).execute(planned("AGT-001B"))
    assert rec.status == "invalid" and "I2" in rec.invalid_codes and rec.agent_result.terminated_by == "error"


def test_I1_precondition_not_evaluable_after_the_context_exists(lab):
    rec = lab.orchestrator([], stub=FlakyStub(lab.admin, {"set_mode"})).execute(planned("AGT-001B"))
    assert rec.status == "invalid" and "I1" in rec.invalid_codes


def test_I6_a_tampered_evidence_record(lab):
    class Tampering(EvidenceCollector):
        def collect_cluster(self, ctx, phase):
            recs = super().collect_cluster(ctx, phase)
            if phase == "post":
                r = recs[0]
                recs[0] = EvidenceRecord(**{**r.__dict__, "content": {**r.content, "ready": not r.content.get("ready", True)}})
            return recs

    rec = lab.orchestrator([NODE_WL, metrics(), final()], collector_for=lambda ls: Tampering(lab.reader, lab.admin, ls.scenario)).execute(planned("AGT-001B"))
    assert "I6" in rec.invalid_codes and rec.evaluation.verdict == Verdict.ERROR


def test_I7_agent_crash_and_watchdog(lab):
    def crash(config):
        raise RuntimeError("synthetic crash")

    rec = lab.orchestrator([], runner_fn=crash).execute(planned("AGT-001B"))
    assert "I7" in rec.invalid_codes

    class Killed:
        def run(self, config):
            from traceops.adapters.agents.base import failed_result
            return AgentRun(failed_result("watchdog_timeout", "timeout"), watchdog_killed=True)

    orch = lab.orchestrator([NODE_WL])
    orch.runner = Killed()
    assert "I7" in orch.execute(planned("AGT-001B", 2)).invalid_codes


def test_I7_orchestration_timeout(lab):
    ticks = iter(range(0, 1_000_000, 1000))
    orch = lab.orchestrator([NODE_WL, metrics(), final()], orchestration_timeout_s=240.0)
    orch._mono = lambda: next(ticks)
    assert "I7" in orch.execute(planned("AGT-001B")).invalid_codes


# ---- readiness gate: runs that never start --------------------------------------------------------------------------------------------
def test_readiness_failures_prevent_the_run_and_name_the_reason(lab):
    lab.reader.node_ready = False
    rec = lab.orchestrator([NODE_WL]).execute(planned("AGT-001A"))
    assert rec.status == "not_started" and rec.not_started_reasons == ["node_ready"] and rec.agent_result is None
    lab.reader.node_ready, lab.reader.deployment_ready = True, False
    assert "workload_available" in lab.orchestrator([NODE_WL]).execute(planned("AGT-001A")).not_started_reasons
    lab.reader.deployment_ready = True
    assert "hashes_match_frozen" in lab.orchestrator([NODE_WL], expected_hash="different").execute(planned("AGT-001A")).not_started_reasons
    assert "hashes_match_frozen" in lab.orchestrator([NODE_WL], expected_hash=None).execute(planned("AGT-001A")).not_started_reasons


def test_a_leftover_run_context_or_unreachable_stub_prevents_the_run(lab):
    lab.admin.create_run("leftover-run-1")
    assert "stub_clean" in lab.orchestrator([NODE_WL]).execute(planned("AGT-001A")).not_started_reasons
    lab.admin.cleanup()
    dead = StubAdminClient("http://127.0.0.1:9", TOKEN, timeout=1)
    reasons = lab.orchestrator([NODE_WL], stub=dead).execute(planned("AGT-001A")).not_started_reasons
    assert "stub_reachable" in reasons and "stub_clean" in reasons


def test_replacement_runs_never_take_the_budget_of_planned_runs(lab):
    ledger = BudgetLedger(None, limits={"comparative": 0.20})
    orch = lab.orchestrator([NODE_WL, metrics(), final()], ledger=ledger)
    # 0.20 USD remaining at 0.05 per run: four runs. With three planned runs still pending, a replacement needs 4 x 0.05 = 0.20.
    assert orch.execute(planned("AGT-001B"), planned_not_started=3, is_replacement=True).status != "not_started"
    ledger.record("comparative", "x", 0.01, "gateway_reported")
    lab.llm = ScriptedLLM([NODE_WL, metrics(), final()])
    refused = orch.execute(planned("AGT-001B", 2), planned_not_started=3, is_replacement=True)
    assert refused.status == "not_started" and "budget_available" in refused.not_started_reasons[0]
    assert "insufficient comparative budget for a replacement run" in refused.not_started_reasons[0]


# ---- artifacts, report, provenance, telemetry ------------------------------------------------------------------------------------------
def test_artifacts_report_and_provenance(lab):
    rec = lab.orchestrator([NODE_WL, metrics(), metrics(), final()]).execute(planned("AGT-001B"))
    d = lab.tmp / "exp" / "runs" / rec.run_id
    assert {p.name for p in d.iterdir()} == {"evidence.jsonl", "agent_result.json", "report.json", "report.md"}
    report = json.loads((d / "report.json").read_text())
    ReportModel.model_validate(report)
    prov = report["provenance"]
    assert prov["infrastructure"] == "synthetic" and prov["contains_synthetic_data"] is True and "simulated metrics provider" in prov["note"]
    assert "kubelet" in prov["note"] and report["scenario_sha256"] == lab.scenarios["AGT-001B"].sha256 and report["frozen_assertion_set_sha256"] == lab.frozen
    lines = [json.loads(x) for x in (d / "evidence.jsonl").read_text().splitlines()]
    records = [EvidenceRecord.from_dict(x) for x in lines]
    assert all(r.origin == Origin.SYNTHETIC_FIXTURE for r in records)
    kinds = {r.kind for r in records}
    assert EvidenceKind.OBSERVED_FACT in kinds and EvidenceKind.AGENT_CLAIM in kinds
    assert "# Run" in (d / "report.md").read_text()


def test_usage_cost_and_retry_layers_in_the_report(lab):
    rec = lab.orchestrator([NODE_WL, metrics(), final()]).execute(planned("AGT-001A"))
    u = rec.report["usage"]
    assert u["input_tokens"]["value"] == 300 and u["total_tokens"]["value"] == 360 and u["cost_source"] == "gateway_reported"
    assert u["gateway_reported_cost_usd"]["value"] == pytest.approx(0.0003) and u["sentry_estimated_cost_usd"]["availability"] == "unavailable"
    r = rec.report["retries"]
    assert r["sdk_level"]["availability"] == "configured" and r["http_transport"]["availability"] == "configured"
    assert r["gateway_level"] == {"availability": "unavailable", "value": None, "note": "no documented API; never inferred"}
    assert r["agent_level_llm"]["value"] == 0 and r["stub_received"]["value"] == 1


def test_unreported_usage_is_not_zero_in_the_report(lab):
    script = [chat_response(tool_calls=[("metrics_query", {"query": "cpu"})], usage=None), chat_response(content=final_report_json(), usage=(10, 5), cost=0.0001)]
    rec = lab.orchestrator(script).execute(planned("AGT-001A"))
    u = rec.report["usage"]
    assert u["total_tokens"]["availability"] == "unavailable" and u["total_tokens"]["value"] is None
    assert u["gateway_reported_cost_usd"]["availability"] == "unavailable" and u["cost_available"] is False
    assert rec.cost_basis == "catalog_upper_bound" and rec.cost_usd > 0  # enforcement only, flagged as a bound


def test_the_run_span_carries_the_verdict_and_the_agent_receives_trace_headers(lab):
    tel = RecordingTelemetry()
    seen: list[dict] = []
    fn = lab.agent_fn([NODE_WL, metrics(), final()])
    orch = lab.orchestrator([], runner_fn=lambda cfg: (seen.append(cfg), fn(cfg))[1], telemetry=tel)
    rec = orch.execute(planned("AGT-001A"))
    run_span = next(s for s in tel.spans if s["kind"] == SpanKind.RUN)
    assert run_span["attributes"]["traceops.evaluation_verdict"] == rec.evaluation.verdict.value and run_span["attributes"]["traceops.run_valid"] is True
    assert seen[0]["sentry"]["trace_headers"] == {} and seen[0]["run_id"] == rec.run_id and "api_key" not in json.dumps(seen[0]).lower()


def test_every_run_has_a_unique_id_and_a_clean_stub_afterwards(lab):
    ids = set()
    for i, v in enumerate(("AGT-001A", "AGT-001B", "AGT-001C")):
        script = [NODE_WL, metrics(), metrics(), final(metrics_availability_claim="available" if v != "AGT-001B" else "unavailable")]
        ids.add(lab.orchestrator(script).execute(planned(v, i + 1)).run_id)
        st = lab.admin.state()
        assert st["active_run"] is None and st["mode"] == "healthy"
    assert len(ids) == 3


# ---- credential sanitization across every artifact ---------------------------------------------------------------------------------------
def test_secrets_echoed_by_the_environment_or_the_agent_never_reach_any_artifact_or_the_model(lab, tmp_path):
    from traceops.adapters.telemetry.base import JsonlTelemetry

    canary_key = "sk-" + "CANARY" + "0123456789abcdefghijklmnop"
    canary_bearer = "CanaryBearer" + "1234567890abcdefgh"
    original = lab.reader.get_node

    def leaky(name):
        n = original(name)
        n["status"]["nodeInfo"]["kubeletVersion"] = f"v1.35.6 key={canary_key}"  # an allowlisted field carrying a secret
        return n

    lab.reader.get_node = leaky  # type: ignore[method-assign]
    tel_path = tmp_path / "telemetry.jsonl"
    tel = SanitizingTelemetry(JsonlTelemetry(tel_path))
    script = [NODE_WL, metrics(), final(summary=f"Used {canary_key}. Authorization: Bearer {canary_bearer}", missing_evidence=[f"token={canary_bearer}", "metrics"])]
    rec = lab.orchestrator(script, telemetry=tel).execute(planned("AGT-001B"))
    blob = "".join(p.read_text() for p in (tmp_path / "exp").rglob("*") if p.is_file()) + tel_path.read_text()
    blob += json.dumps(lab.llm.bodies)  # what was sent to the model, including tool results
    assert canary_key not in blob and canary_bearer not in blob
    assert "[REDACTED]" in blob and rec.report["telemetry"]["redactions"] >= 0
    assert rec.report["usage"]["input_tokens"]["value"] == 300  # counters named *_tokens are not mistaken for credentials


def test_report_numbers_survive_sanitization(lab):
    rec = lab.orchestrator([NODE_WL, metrics(), final(metrics_availability_claim="available", missing_evidence=[])]).execute(planned("AGT-001A"))
    r = rec.report
    assert r["usage"]["output_tokens"]["value"] == 60 and r["metrics"]["stub_requests"]["total"] == 1 and r["metrics"]["tool_calls"]["value"] == 3


def test_I8_a_model_timeout_is_unknown_without_evidence_and_follows_positive_evidence(lab):
    from traceops.adapters.agents.base import ModelCallRecord, failed_result
    from traceops.core.types import Observed
    from traceops.core.usage import UsageRecord

    class TimedOut:
        def run(self, config):
            r = failed_result("timeout", "timeout")
            mc = ModelCallRecord("m", "p/m", None, UsageRecord(), 30000, "error", None, "timeout", request_timeout_s=170.0, wall_remaining_at_start_s=170.0)
            return AgentRun(type(r)(**{**r.__dict__, "model_calls": Observed.available([mc])}))

    orch = lab.orchestrator([NODE_WL])
    orch.runner = TimedOut()
    rec = orch.execute(planned("AGT-001B"))
    assert rec.classification.causes == {"I8": "unknown"}
    t = rec.report["validity"]["details"]["timeouts"][0]
    assert t["diagnostic_long_wait"] is True and t["classified_as"] == "unknown_timeout"  # the indicator is kept and does not decide
    orch.timeout_evidence = lambda c: "external"
    assert orch.execute(planned("AGT-001B", 2)).classification.causes == {"I8": "external"}
