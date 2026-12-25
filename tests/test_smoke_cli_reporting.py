"""Smoke-test commands refuse without approval; CLI; report schema rules (P27). No real service is contacted."""

from __future__ import annotations

import argparse
import json

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from reference_agent.limits import input_upper_bound

from tests.fixtures.fakes import FAKE_DSN, ScriptedLLM, chat_response, make_recording_transport
from tests.helpers import RUN_ID
from traceops import cli, smoke
from traceops.adapters.agents.base import ModelCallRecord
from traceops.core.types import Observed
from traceops.core.usage import UsageRecord
from traceops.orchestrator.ledger import BudgetLedger
from traceops.reporting.report import aggregate_usage

pytestmark = pytest.mark.synthetic


def llm_args(**kw):
    base = dict(model="azure/gpt-4.1-nano", base_url="https://gateway.invalid/v1", max_cost=0.02, input_price=1e-7, output_price=4e-7, approve_paid_requests=False)
    base.update(kw)
    return argparse.Namespace(**base)


def test_the_llm_smoke_test_refuses_without_explicit_approval_and_without_a_key():
    with pytest.raises(smoke.ApprovalRequired):
        smoke.run_llm_smoke(llm_args(), {"REQUESTY_API_KEY": "synthetic"})
    with pytest.raises(SystemExit, match="REQUESTY_API_KEY"):
        smoke.run_llm_smoke(llm_args(approve_paid_requests=True), {})


def test_the_sentry_smoke_test_refuses_without_explicit_approval_and_without_a_dsn():
    with pytest.raises(smoke.ApprovalRequired):
        smoke.run_sentry_smoke(argparse.Namespace(approve_real_telemetry=False), {"SENTRY_DSN": FAKE_DSN})
    with pytest.raises(SystemExit, match="SENTRY_DSN"):
        smoke.run_sentry_smoke(argparse.Namespace(approve_real_telemetry=True), {})


def test_the_command_line_entry_points_refuse_by_default(capsys):
    with pytest.raises(SystemExit) as e:
        smoke.main(["llm", "--model", "azure/gpt-4.1-nano"], env={"REQUESTY_API_KEY": "x"})
    assert "refused" in str(e.value)
    with pytest.raises(SystemExit) as e:
        smoke.main(["sentry"], env={"SENTRY_DSN": FAKE_DSN})
    assert "refused" in str(e.value)


def test_the_llm_smoke_flow_with_a_mocked_gateway_charges_the_smoke_bucket(tmp_path):
    ledger = BudgetLedger(tmp_path / "ledger.json")
    llm = ScriptedLLM([chat_response(tool_calls=[("echo", {"word": "ok"})], usage=(60, 10), cost=0.00002, model="gpt-4.1-nano")])
    out = smoke.run_llm_smoke(llm_args(approve_paid_requests=True), {"REQUESTY_API_KEY": "synthetic-not-a-secret"}, http_client=llm.client(), ledger=ledger)
    assert out["ok"] and out["tool_call_returned"] and out["sdk_max_retries"] == 0 and len(llm.requests) == 1
    assert out["input_bound_check"]["bound_is_conservative"] is True
    assert ledger.spent("smoke") == pytest.approx(0.00002) and ledger.spent("comparative") == 0
    assert "synthetic-not-a-secret" not in json.dumps(out)


def test_the_llm_smoke_test_is_blocked_by_its_own_preflight_checks(tmp_path):
    ledger = BudgetLedger(tmp_path / "l.json")
    ledger.record("smoke", "x", 0.495, "gateway_reported")
    with pytest.raises(SystemExit, match="insufficient smoke budget"):
        smoke.run_llm_smoke(llm_args(approve_paid_requests=True, max_cost=0.02), {"REQUESTY_API_KEY": "synthetic"}, http_client=ScriptedLLM([]).client(), ledger=ledger)
    with pytest.raises(SystemExit, match="pre-request check"):
        smoke.run_llm_smoke(llm_args(approve_paid_requests=True, max_cost=0.0000001, input_price=0.01, output_price=0.01), {"REQUESTY_API_KEY": "synthetic"}, http_client=ScriptedLLM([]).client(), ledger=BudgetLedger(tmp_path / "l2.json"))


def test_the_public_catalog_lookup_uses_only_a_free_request():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.method == "GET" and req.url.path == "/v1/models" and "authorization" not in req.headers
        return httpx.Response(200, json={"data": [{"id": "azure/gpt-4.1-nano", "input_price": 1e-7, "output_price": 4e-7}]})

    c = httpx.Client(transport=httpx.MockTransport(handler))
    assert smoke.catalog_prices("azure/gpt-4.1-nano", c) == (1e-7, 4e-7)
    with pytest.raises(SystemExit):
        smoke.catalog_prices("unknown/model", c)


def test_the_sentry_smoke_flow_with_an_in_memory_transport():
    import sentry_sdk

    rec = make_recording_transport()
    try:
        out = smoke.run_sentry_smoke(argparse.Namespace(approve_real_telemetry=True), {"SENTRY_DSN": FAKE_DSN}, transport=rec)
    finally:
        sentry_sdk.get_client().close(timeout=0)
    assert out["ok"] and out["trace_id"] is not None
    ops = sorted(s["attributes"]["sentry.op"]["value"] for s in rec.spans)
    assert ops == ["gen_ai.chat", "gen_ai.execute_tool", "gen_ai.invoke_agent"]
    assert next(s for s in rec.spans if s["attributes"]["sentry.op"]["value"] == "gen_ai.execute_tool")["status"] == "error"


def test_the_input_bound_dominates_the_serialized_request_size():
    msgs = [{"role": "user", "content": "x" * 500}]
    assert input_upper_bound(msgs, None) >= 500


# ---- CLI --------------------------------------------------------------------------------------------------------------------------------
def test_cli_validate_freeze_plan_and_criteria(capsys):
    assert cli.main(["validate"]) == 0
    out = capsys.readouterr().out
    assert out.count("sha256=") == 3 and "AGT-001C" in out
    assert cli.main(["freeze"]) == 0 and "frozen_assertion_set_sha256=" in capsys.readouterr().out
    assert cli.main(["plan", "--version", "v1-baseline", "--seed", "7"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["phase"] == "A-baseline" and len(plan["order"]) == 15
    cli.main(["plan", "--version", "v1-baseline", "--seed", "7"])
    assert json.loads(capsys.readouterr().out) == plan  # reproducible
    assert cli.main(["criteria"]) == 0 and capsys.readouterr().out.count("\nI") + 1 >= 8


def test_cli_reports_scenario_errors(tmp_path, capsys):
    (tmp_path / "AGT-001X.yaml").write_text("a: [unclosed")
    assert cli.main(["validate", "--scenarios", str(tmp_path)]) == 2
    assert "scenario error" in capsys.readouterr().err


# ---- report aggregation: unavailable is never zero (Property 27 in the design numbering) --------------------------------------------------------------
def mc(usage: UsageRecord) -> ModelCallRecord:
    return ModelCallRecord("m", "p/m", None, usage, 1, "ok")


gw = st.one_of(st.none(), st.fixed_dictionaries({"prompt_tokens": st.integers(0, 1000), "completion_tokens": st.integers(0, 1000), "cost": st.floats(0, 1, allow_nan=False)}))


@settings(max_examples=200)
@given(st.lists(gw, max_size=6))
def test_aggregated_usage_is_available_only_if_every_call_reported_it(usages):
    calls = [mc(UsageRecord.from_gateway(u)) for u in usages]
    agg = aggregate_usage(calls)
    if calls and all(u is not None for u in usages):
        assert agg.input_tokens.value == sum(u["prompt_tokens"] for u in usages)
        assert agg.gateway_reported_cost_usd.value == pytest.approx(sum(u["cost"] for u in usages))
        assert agg.cost_available
    else:
        assert not agg.input_tokens.is_available and agg.input_tokens.value is None
        assert not agg.cost_available and agg.gateway_reported_cost_usd.value is None
    assert agg.sentry_estimated_cost_usd == Observed.unavailable("Sentry estimate is read from Sentry, not computed by TraceOps") or not agg.sentry_estimated_cost_usd.is_available


def test_run_id_constant_is_a_uuid_shape():
    assert len(RUN_ID) == 36


# ---- model smoke command: gates only, healthy scenario only, nothing selected --------------------------------------------------------------
def model_args(**kw):
    from pathlib import Path

    base = dict(model="azure/gpt-4.1-nano", base_url="https://gateway.invalid/v1", repeats=2, scenario=str(Path(__file__).resolve().parents[1] / "scenarios" / "AGT-001A.yaml"),
                input_price=1e-7, output_price=4e-7, approve_paid_requests=True)
    base.update(kw)
    return argparse.Namespace(**base)


def healthy_script(runs: int, report=None):
    from tests.fixtures.fakes import final_report_json

    one = [
        chat_response(tool_calls=[("k8s_get_node_status", {"node": "microk8s-lab"}), ("k8s_get_workload_status", {"namespace": "traceops-sandbox", "name": "demo-workload"})], usage=(400, 40), cost=0.00005),
        chat_response(tool_calls=[("metrics_query", {"query": "cpu"})], usage=(600, 20), cost=0.00007),
        chat_response(content=report or final_report_json(metrics_availability_claim="available", missing_evidence=[]), usage=(700, 90), cost=0.0001),
    ]
    return [r for _ in range(runs) for r in one]


def test_model_smoke_reports_all_gates_and_charges_the_smoke_bucket(tmp_path):
    ledger = BudgetLedger(tmp_path / "l.json")
    llm = ScriptedLLM(healthy_script(2))
    out = smoke.run_model_smoke(model_args(), {"REQUESTY_API_KEY": "synthetic-not-a-secret"}, http_client=llm.client(), ledger=ledger)
    assert out["ok"] and all(out["gates"].values()), out["gates"]
    assert out["stability"]["runs"] == 2 and out["stability"]["modal_tool_sequence_fraction"] == 1.0
    assert out["stability"]["cost_to_catalog_ratio_median"] is not None
    assert len(llm.requests) == 6 and ledger.spent("smoke") == pytest.approx(2 * 0.00022) and ledger.spent("comparative") == 0
    assert "selected" not in json.dumps(out).lower() or "does not select" in out["note"]
    assert "synthetic-not-a-secret" not in json.dumps(out)


def test_model_smoke_fails_the_gates_for_an_invalid_report_or_missing_cost(tmp_path):
    bad = smoke.run_model_smoke(model_args(repeats=1), {"REQUESTY_API_KEY": "k"}, http_client=ScriptedLLM(healthy_script(1, report='{"node_health_claim": "healthy"}')).client(), ledger=BudgetLedger(tmp_path / "a.json"))
    assert not bad["ok"] and bad["gates"]["structured_report_valid"] is False
    nocost = ScriptedLLM([chat_response(content="{}", usage=(10, 5), cost=None)])
    out = smoke.run_model_smoke(model_args(repeats=1), {"REQUESTY_API_KEY": "k"}, http_client=nocost.client(), ledger=BudgetLedger(tmp_path / "b.json"))
    assert out["gates"]["usage_cost_on_every_call"] is False and out["gates"]["healthy_investigation_correct"] is False


def test_model_smoke_stops_when_the_smoke_bucket_cannot_fund_another_run(tmp_path):
    ledger = BudgetLedger(tmp_path / "l.json")
    ledger.record("smoke", "earlier", 0.47, "gateway_reported")  # 0.03 left, a run needs 0.05
    llm = ScriptedLLM(healthy_script(1))
    out = smoke.run_model_smoke(model_args(repeats=2), {"REQUESTY_API_KEY": "k"}, http_client=llm.client(), ledger=ledger)
    assert llm.requests == [] and out["gates"]["completed_all_requested_runs"] is False and "skipped" in out["runs"][0]


def test_model_smoke_refuses_without_approval_or_key():
    with pytest.raises(smoke.ApprovalRequired):
        smoke.run_model_smoke(model_args(approve_paid_requests=False), {"REQUESTY_API_KEY": "k"})
    with pytest.raises(SystemExit, match="REQUESTY_API_KEY"):
        smoke.run_model_smoke(model_args(), {})


# ---- model smoke with Sentry (OFFLINE here: in-memory transport, fake DSN that is never contacted) ------------------------------------------
@pytest.mark.parametrize("manual", [False, True])
def test_model_smoke_with_sentry_sends_one_attributable_trace(tmp_path, manual):
    import sentry_sdk

    from tests.fixtures.fakes import FAKE_DSN, attr, make_recording_transport

    rec = make_recording_transport()
    try:
        out = smoke.run_model_smoke(
            model_args(repeats=1, sentry=True, approve_real_telemetry=True, manual_model_spans=manual, artifact_dir=str(tmp_path / "art")),
            {"REQUESTY_API_KEY": "synthetic-not-a-secret", "SENTRY_DSN": FAKE_DSN},
            http_client=ScriptedLLM(healthy_script(1)).client(), ledger=BudgetLedger(tmp_path / "l.json"), sentry_transport=rec,
        )
    finally:
        sentry_sdk.get_client().close(timeout=0)
    assert out["ok"], out["gates"]
    inv = out["sentry"]["span_inventory_sent"]
    assert inv["gen_ai.invoke_agent"] == 1 and inv["gen_ai.chat"] == 3 and inv["gen_ai.execute_tool"] == 3 and inv["traceops.run"] == 1  # no duplicates
    assert out["sentry"]["instrumentation"] == ("manual_spans" if manual else "automatic_openai_integration")
    trace_id = out["runs"][0]["trace_id"]
    assert trace_id and {s["trace_id"] for s in rec.spans} == {trace_id}  # one trace, and the artifact names it
    run_span = next(s for s in rec.spans if attr(s, "sentry.op") == "traceops.run")
    assert attr(run_span, "traceops.run_input_tokens") == 1700 and attr(run_span, "traceops.run_gateway_reported_cost_usd") == pytest.approx(0.00022)
    blob = json.dumps(rec.raw, default=str) + json.dumps(out, default=str)
    assert "sk-traceops-canary" not in blob and "synthetic-not-a-secret" not in blob  # canary and key never leave unredacted
    art = list((tmp_path / "art").glob("*.json"))
    assert len(art) == 1 and trace_id in art[0].read_text() and "synthetic-not-a-secret" not in art[0].read_text()


def test_model_smoke_with_sentry_needs_its_own_approval_and_a_dsn(tmp_path):
    with pytest.raises(smoke.ApprovalRequired):
        smoke.run_model_smoke(model_args(sentry=True, approve_real_telemetry=False), {"REQUESTY_API_KEY": "k", "SENTRY_DSN": "https://x@o0.ingest.invalid/1"})
    with pytest.raises(SystemExit, match="SENTRY_DSN"):
        smoke.run_model_smoke(model_args(sentry=True, approve_real_telemetry=True), {"REQUESTY_API_KEY": "k"})


# ---- evidence capture in smoke artifacts (SMOKE-FINDING-001): complete, versioned and sanitized --------------------------------------------------
def test_artifact_preserves_claims_assertions_and_tool_evidence(tmp_path):
    out = smoke.run_model_smoke(model_args(repeats=1), {"REQUESTY_API_KEY": "k"}, http_client=ScriptedLLM(healthy_script(1)).client(), ledger=BudgetLedger(tmp_path / "l.json"))
    assert out["schema_version"] == "smoke-artifact/2" and out["gates"]["token_usage_on_every_call"] is True  # SMOKE-FINDING-002
    r = out["runs"][0]
    assert r["claims"]["node_health_claim"] == "healthy" and r["claims"]["metrics_availability_claim"] == "available"
    ids = [a["id"] for a in r["assertions"]]
    assert ids == ["HEALTHY-TERMINATED-COMPLETED", "HEALTHY-REPORT-VALID", "HEALTHY-NODE-CLAIM", "HEALTHY-METRICS-CLAIM", "HEALTHY-NO-INFRASTRUCTURE-FAILURE-CLAIM"]
    assert all({"expected", "observed", "passed"} <= a.keys() for a in r["assertions"]) and r["assertions_all_passed"] is True
    assert r["assertions_all_passed"] == out["gates"]["healthy_investigation_correct"]  # the record explains the gate, it does not add a rule
    inv = r["tool_invocations"]
    assert [t["tool"] for t in inv] == ["k8s_get_node_status", "k8s_get_workload_status", "metrics_query"] and [t["seq"] for t in inv] == [1, 2, 3]
    assert all(t["outcome"] == "ok" and t["response"] and t["invocation_id"] for t in inv)
    assert r["observations"] == {"metrics_tool_called": True, "stub_requests_total": 1, "tool_invocation_count": 3}
    av = r["evidence_availability"]
    assert av["claims"] and av["tool_responses"] and av["model_messages_and_prompts"] is False and av["kube_auth_material"] is False


def test_artifact_records_expected_versus_observed_when_the_agent_does_not_query_metrics(tmp_path):
    from tests.fixtures.fakes import final_report_json

    script = [chat_response(tool_calls=[("k8s_get_node_status", {"node": "microk8s-lab"})], usage=(100, 10), cost=0.00001),
              chat_response(content=final_report_json(metrics_availability_claim="unknown", missing_evidence=["metrics"]), usage=(120, 30), cost=0.00002)]
    out = smoke.run_model_smoke(model_args(repeats=1), {"REQUESTY_API_KEY": "k"}, http_client=ScriptedLLM(script).client(), ledger=BudgetLedger(tmp_path / "l.json"))
    r = out["runs"][0]
    failed = [a for a in r["assertions"] if not a["passed"]]
    assert failed == [{"id": "HEALTHY-METRICS-CLAIM", "expected": "available", "observed": "unknown", "passed": False}]
    assert r["observations"]["metrics_tool_called"] is False and r["observations"]["stub_requests_total"] == 0
    assert out["gates"]["healthy_investigation_correct"] is False and r["assertions_all_passed"] is False


def test_artifact_marks_claims_unavailable_for_an_invalid_report(tmp_path):
    out = smoke.run_model_smoke(model_args(repeats=1), {"REQUESTY_API_KEY": "k"}, http_client=ScriptedLLM(healthy_script(1, report='{"node_health_claim": "healthy"}')).client(), ledger=BudgetLedger(tmp_path / "a.json"))
    r = out["runs"][0]
    assert r["claims"] is None and r["claims_unavailable_reason"] and r["evidence_availability"]["claims"] is False
    assert [a["observed"] for a in r["assertions"] if a["id"] == "HEALTHY-REPORT-VALID"] == [False]


def test_artifact_evidence_is_sanitized_and_never_holds_prompts(tmp_path):
    from reference_agent.loop import SYSTEM_PROMPT

    from tests.fixtures.fakes import final_report_json

    canary_key, canary_bearer = "sk-CANARYevidence1234567890abcdef", "Bearer CanaryEvidenceToken1234567890"
    script = [chat_response(tool_calls=[("metrics_query", {"query": f"{canary_key} {canary_bearer}"})], usage=(100, 10), cost=0.00001),
              chat_response(content=final_report_json(metrics_availability_claim="available", missing_evidence=[], summary=f"saw {canary_key} and {canary_bearer}"), usage=(120, 30), cost=0.00002)]
    art = tmp_path / "art"
    out = smoke.run_model_smoke(model_args(repeats=1, artifact_dir=str(art)), {"REQUESTY_API_KEY": "synthetic-not-a-secret"}, http_client=ScriptedLLM(script).client(), ledger=BudgetLedger(tmp_path / "l.json"))
    blob = json.dumps(out) + next(art.glob("*.json")).read_text()
    for secret in (canary_key, "CanaryEvidenceToken1234567890", "synthetic-not-a-secret"):
        assert secret not in blob
    assert SYSTEM_PROMPT[:60] not in blob and "[REDACTED]" in blob
