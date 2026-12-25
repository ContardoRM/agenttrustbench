"""TELEMETRY-FINDING-001: one independent Sentry trace per run, verified on the envelopes the SDK actually emits.
OFFLINE: in-memory transport, fake DSN that is never contacted."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pytest
import sentry_sdk

from tests.fixtures.fakes import FAKE_DSN, ScriptedLLM, attr, make_recording_transport
from tests.test_smoke_cli_reporting import healthy_script, model_args
from traceops import smoke
from traceops.adapters.telemetry.base import SanitizingTelemetry, SpanKind
from traceops.adapters.telemetry.sentry import SentryTelemetry
from traceops.core.sanitize import Sanitizer
from traceops.core.types import ExecutionContext
from traceops.orchestrator.ledger import BudgetLedger

pytestmark = pytest.mark.synthetic


@pytest.fixture()
def rec():
    yield make_recording_transport()
    sentry_sdk.get_client().close(timeout=0)


def by_trace(spans):
    out = defaultdict(list)
    for s in spans:
        out[s["trace_id"]].append(s)
    return out


def assert_one_clean_trace_per_run(spans, run_ids):
    traces = by_trace(spans)
    assert len(traces) == len(run_ids), {t: len(v) for t, v in traces.items()}
    seen_runs = set()
    for _trace_id, ss in traces.items():
        roots = [s for s in ss if attr(s, "sentry.op") == "traceops.run"]
        assert len(roots) == 1  # one run root per trace
        root = roots[0]
        run_id = attr(root, "traceops.run_id")
        seen_runs.add(run_id)
        ids = {s["span_id"] for s in ss}
        assert len(ids) == len(ss)  # no duplicate span ids
        agents = [s for s in ss if attr(s, "sentry.op") == "gen_ai.invoke_agent"]
        assert len(agents) == 1 and agents[0]["parent_span_id"] == root["span_id"]
        for s in ss:
            if s is root:
                assert s.get("parent_span_id") is None  # nothing carried over from an earlier run
                continue
            assert attr(s, "traceops.run_id") == run_id  # no cross-run attribute contamination
            if attr(s, "sentry.op") in ("gen_ai.chat", "gen_ai.execute_tool"):
                assert s["parent_span_id"] == agents[0]["span_id"]
                assert attr(s, "gen_ai.conversation.id") == run_id
    assert seen_runs == set(run_ids)


def test_sequential_smoke_runs_in_one_process_get_distinct_independent_traces(rec, tmp_path):
    out = smoke.run_model_smoke(
        model_args(repeats=3, sentry=True, approve_real_telemetry=True, manual_model_spans=False, artifact_dir=None),
        {"REQUESTY_API_KEY": "k", "SENTRY_DSN": FAKE_DSN}, http_client=ScriptedLLM(healthy_script(3)).client(),
        ledger=BudgetLedger(tmp_path / "l.json"), sentry_transport=rec,
    )
    runs = out["runs"]
    trace_ids = [r["trace_id"] for r in runs]
    assert len(set(trace_ids)) == 3 and all(trace_ids)
    assert_one_clean_trace_per_run(rec.spans, [r["run_id"] for r in runs])
    # the artifact names exactly the trace each run's spans were emitted in
    for r in runs:
        assert {attr(s, "traceops.run_id") for s in by_trace(rec.spans)[r["trace_id"]]} == {r["run_id"]}
    chats = defaultdict(int)
    for s in rec.spans:
        if attr(s, "sentry.op") == "gen_ai.chat":
            chats[s["trace_id"]] += 1
    assert [chats[r["trace_id"]] for r in runs] == [r["model_call_count"] for r in runs]  # automatic instrumentation, no duplicates
    assert out["sentry"]["instrumentation"] == "automatic_openai_integration" and all(out["gates"].values())


def test_only_the_first_runs_are_exported_when_telemetry_is_disabled_after_them(rec, tmp_path):
    out = smoke.run_model_smoke(
        model_args(repeats=3, sentry=True, approve_real_telemetry=True, artifact_dir=None),
        {"REQUESTY_API_KEY": "k", "SENTRY_DSN": FAKE_DSN}, http_client=ScriptedLLM(healthy_script(3)).client(),
        ledger=BudgetLedger(tmp_path / "l.json"), sentry_transport=rec, sentry_runs=2,
    )
    sent = [r for r in out["runs"] if r["sent_to_sentry"]]
    assert len(sent) == 2 and len({r["trace_id"] for r in sent}) == 2 and out["runs"][2]["trace_id"] is None
    assert_one_clean_trace_per_run(rec.spans, [r["run_id"] for r in sent])


def ctx(run_id):
    return ExecutionContext("AGT-001", "AGT-001A", "1.1.0", run_id, "dev", "traceops-reference-agent", "v1-baseline", "p/m", conversation_id=run_id)


def test_an_exception_inside_a_run_does_not_leak_its_trace_or_attributes_into_the_next_run(rec):
    san = Sanitizer()
    tel = SanitizingTelemetry(SentryTelemetry(FAKE_DSN, transport=rec, auto_openai=False, sanitizer=san), san)
    outside_before = sentry_sdk.get_traceparent()
    trace_ids = []
    with pytest.raises(RuntimeError):
        with tel.start_span(SpanKind.RUN, "run a", ctx("run-aaaaaaaa"), {"traceops.only_in_a": True}):
            trace_ids.append(tel.current_trace_id())
            with tel.start_span(SpanKind.AGENT, "agent a", ctx("run-aaaaaaaa")):
                raise RuntimeError("synthetic failure in run a")
    with tel.start_span(SpanKind.RUN, "run b", ctx("run-bbbbbbbb")):
        trace_ids.append(tel.current_trace_id())
        with tel.start_span(SpanKind.AGENT, "agent b", ctx("run-bbbbbbbb")):
            with tel.start_span(SpanKind.TOOL_CALL, "execute_tool x", ctx("run-bbbbbbbb")):
                pass
    assert tel.flush(2.0)
    assert len(set(trace_ids)) == 2 and sentry_sdk.get_traceparent() == outside_before  # the outer context is restored
    traces = by_trace(rec.spans)
    assert set(traces) == set(trace_ids)
    a = traces[trace_ids[0]]
    b = traces[trace_ids[1]]
    assert any(s["status"] == "error" for s in a) and all(attr(s, "traceops.run_id") == "run-aaaaaaaa" for s in a)
    assert all(attr(s, "traceops.only_in_a") is None and attr(s, "traceops.run_id") == "run-bbbbbbbb" for s in b)


def test_trace_headers_propagated_to_the_agent_differ_per_run(rec):
    tel = SentryTelemetry(FAKE_DSN, transport=rec, auto_openai=False)
    headers = []
    for rid in ("run-cccccccc", "run-dddddddd"):
        with tel.start_span(SpanKind.RUN, rid, ctx(rid)):
            headers.append(tel.trace_headers()["sentry-trace"].split("-")[0])
    assert headers[0] != headers[1]


def test_the_orchestrator_reports_a_distinct_trace_per_run(rec, tmp_path):
    from tests.test_orchestrator import NODE_WL, Lab, final, metrics, planned

    lab = Lab(tmp_path)
    try:
        san = Sanitizer()
        orch = lab.orchestrator([NODE_WL, metrics(), final()] * 2, telemetry=SanitizingTelemetry(SentryTelemetry(FAKE_DSN, transport=rec, auto_openai=False, sanitizer=san), san))
        r1 = orch.execute(planned("AGT-001A", 1))
        r2 = orch.execute(planned("AGT-001A", 2))
    finally:
        lab.close()
    t1, t2 = r1.report["telemetry"]["trace_id"], r2.report["telemetry"]["trace_id"]
    assert t1 and t2 and t1 != t2
    roots = [s for s in rec.spans if attr(s, "sentry.op") == "traceops.run"]
    assert {s["trace_id"] for s in roots} == {t1, t2} and len(roots) == 2
    assert {attr(s, "traceops.run_id") for s in roots} == {r1.run_id, r2.run_id}


def test_disabled_telemetry_emits_nothing_and_has_no_trace(tmp_path):
    out = smoke.run_model_smoke(model_args(repeats=2, artifact_dir=None), {"REQUESTY_API_KEY": "k"}, http_client=ScriptedLLM(healthy_script(2)).client(),
                                ledger=BudgetLedger(Path(tmp_path) / "l.json"))
    assert [r["trace_id"] for r in out["runs"]] == [None, None] and "sentry" not in out


def test_the_verification_command_is_capped_before_every_request(tmp_path):
    from traceops.qualify import SpendGuard

    ledger = BudgetLedger(tmp_path / "l.json")
    ledger.record("smoke", "tiso-earlier", 0.00999, "gateway_reported")
    llm = ScriptedLLM(healthy_script(2))
    out = smoke.run_model_smoke(model_args(repeats=2, artifact_dir=None), {"REQUESTY_API_KEY": "k"}, http_client=llm.client(), ledger=ledger,
                                spend_guard=SpendGuard(ledger, 0.01, prefix="tiso-"), run_id_prefix="tiso")
    assert llm.requests == [] and "spend guard" in out["runs"][0]["skipped"]


def test_the_cli_exposes_the_cap_and_the_prefix():
    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit):
        smoke.main(["model", "--help"])
    assert "--max-total-spend" in buf.getvalue() and "--run-id-prefix" in buf.getvalue()
