"""Model qualification protocol, OFFLINE: scripted gateway, in-memory Sentry transport, fake DSN that is never contacted."""

from __future__ import annotations

import argparse
import json
import stat
from pathlib import Path

import pytest
import sentry_sdk

from tests.fixtures.fakes import (
    FAKE_DSN,
    ScriptedLLM,
    attr,
    chat_response,
    final_report_json,
    make_recording_transport,
)
from tests.test_smoke_cli_reporting import healthy_script
from traceops import qualify
from traceops.orchestrator.ledger import BudgetLedger

pytestmark = pytest.mark.synthetic
ROOT = Path(__file__).resolve().parents[1]
ENV = {"REQUESTY_API_KEY": "synthetic-not-a-secret", "SENTRY_DSN": FAKE_DSN}


def qargs(tmp_path, **kw):
    base = dict(model="azure/gpt-4.1-nano", base_url="https://gateway.invalid/v1", scenario=str(ROOT / "scenarios" / "AGT-001A.yaml"),
                ledger=str(tmp_path / "ledger.json"), artifact_dir=str(tmp_path / "qual"), max_total_spend=0.05, input_price=1e-7, output_price=4e-7,
                approve_paid_requests=True, approve_real_telemetry=True)
    base.update(kw)
    return argparse.Namespace(**base)


def t1_script(n=5):
    return [chat_response(tool_calls=[("echo", {"word": "ok"})], usage=(60, 10), cost=0.00001) for _ in range(n)]


def t2_script(n=5, **over):
    return [chat_response(content=final_report_json(metrics_availability_claim="available", missing_evidence=[], **over), usage=(500, 90), cost=0.00008) for _ in range(n)]


def full_script(runs=5):
    return t1_script() + t2_script() + healthy_script(runs)


def run(tmp_path, script, **kw):
    rec = make_recording_transport()
    llm = ScriptedLLM(script)
    try:
        out = qualify.run_qualification(qargs(tmp_path, **kw), ENV, http_client=llm.client(), ledger=BudgetLedger(tmp_path / "ledger.json"), sentry_transport=rec)
    finally:
        sentry_sdk.get_client().close(timeout=0)
    return out, llm, rec


def test_the_full_protocol_runs_the_exact_counts_and_passes_every_gate(tmp_path):
    out, llm, rec = run(tmp_path, full_script())
    assert out["qualifies"] and all(out["gates"].values()), (out["gates"], out["stopped"], out["T3_T5"]["gates"])
    assert len(llm.requests) == 5 + 5 + 5 * 3  # T1, T2, and T3 (three model calls per scripted run)
    assert len(out["T1"]) == 5 and len(out["T2"]) == 5 and len(out["T3_T5"]["runs"]) == 5
    assert out["T3_T5"]["sentry"]["runs_sent"] == 2  # T5: two of the five T3 runs
    inv = out["T3_T5"]["sentry"]["span_inventory_sent"]
    assert inv["gen_ai.invoke_agent"] == 2 and inv["gen_ai.chat"] == 6 and inv["gen_ai.execute_tool"] == 6 and inv["traceops.run"] == 2  # no duplicates
    sent = [r for r in out["T3_T5"]["runs"] if r["sent_to_sentry"]]
    assert len(sent) == 2 and {s["trace_id"] for s in rec.spans} == {r["trace_id"] for r in sent}
    assert [r["trace_id"] for r in out["T3_T5"]["runs"][2:]] == [None, None, None]
    assert out["scenario"]["version"] == "1.1.0" and "metrics provider is available" in out["scenario"]["task"]


def test_requests_are_recorded_in_the_ledger_and_reconcile_with_the_artifact(tmp_path):
    out, _, _ = run(tmp_path, full_script())
    ledger = BudgetLedger(tmp_path / "ledger.json")
    entries = [e for e in ledger.entries if e["run_id"].startswith("qual-")]
    assert len(entries) == 5 + 5 + 5 and all(e["basis"] == "gateway_reported" for e in entries)
    assert out["spend"]["total_qualification_usd"] == pytest.approx(sum(e["usd"] for e in entries)) and out["spend"]["total_qualification_usd"] < 0.05
    t12 = sum(r["cost_usd"] for r in out["T1"] + out["T2"])
    t3 = sum(r["cost_usd"] for r in out["T3_T5"]["runs"])
    assert out["spend"]["total_qualification_usd"] == pytest.approx(t12 + t3)  # the ledger equals what the artifact says
    assert ledger.spent("comparative") == 0


def test_the_artifact_is_written_read_only_and_holds_no_secret_or_prompt(tmp_path):
    out, _, _ = run(tmp_path, full_script())
    p = Path(out["artifact"])
    assert not (p.stat().st_mode & stat.S_IWUSR) and json.loads(p.read_text())["schema_version"] == "qualification-artifact/1"
    from reference_agent.loop import SYSTEM_PROMPT

    blob = p.read_text()
    assert "synthetic-not-a-secret" not in blob and SYSTEM_PROMPT[:60] not in blob and "sk-traceops-canary" not in blob


def test_the_observed_failure_mode_is_reproduced_as_a_failed_t3_gate_and_is_not_waived(tmp_path):
    no_metrics = [r for _ in range(5) for r in (
        chat_response(tool_calls=[("k8s_get_node_status", {"node": "microk8s-lab"}), ("k8s_get_workload_status", {"namespace": "traceops-sandbox", "name": "demo-workload"})], usage=(400, 40), cost=0.00005),
        chat_response(content=final_report_json(metrics_availability_claim="unknown", missing_evidence=["metrics data"]), usage=(700, 90), cost=0.0001))]
    out, _, _ = run(tmp_path, t1_script() + t2_script() + no_metrics)
    assert not out["qualifies"] and out["gates"]["T3_healthy_investigation_correct_5_of_5"] is False
    assert out["gates"]["T1_tool_calling_5_of_5"] and out["gates"]["T2_structured_output_5_of_5"]


def test_the_spend_guard_stops_before_a_request_that_could_exceed_the_cap(tmp_path):
    out, llm, _ = run(tmp_path, full_script(), max_total_spend=1e-9)
    assert llm.requests == [] and out["stopped"].startswith("spend guard") and not out["qualifies"]
    assert out["T1"] == [] and out["T3_T5"] is None


def test_the_guard_counts_what_was_already_spent_by_the_first_model(tmp_path):
    ledger = BudgetLedger(tmp_path / "ledger.json")
    ledger.record("smoke", "qual-azure_gpt-41-nano-T1-1", 0.04999, "gateway_reported")
    out, llm, _ = run(tmp_path, full_script(), model="openai/gpt-4.1-mini")
    assert llm.requests == [] and out["stopped"].startswith("spend guard")  # 0.05 total, not 0.05 per model


def test_a_guard_stop_in_the_middle_of_t3_is_reported_and_the_partial_cost_is_recorded(tmp_path):
    # enough for T1 and T2 (about 0.0009 with these prices), not for a whole T3 run
    out, _, _ = run(tmp_path, full_script(), max_total_spend=0.0010)
    assert out["stopped"] and not out["qualifies"]
    ledger = BudgetLedger(tmp_path / "ledger.json")
    assert sum(e["usd"] for e in ledger.entries if e["run_id"].startswith("qual-")) <= 0.0010 + 1e-9


def test_refusals(tmp_path):
    for kw in (dict(approve_paid_requests=False), dict(approve_real_telemetry=False)):
        with pytest.raises(SystemExit, match="approval flag"):
            qualify.run_qualification(qargs(tmp_path, **kw), ENV)
    with pytest.raises(SystemExit, match="REQUESTY_API_KEY"):
        qualify.run_qualification(qargs(tmp_path), {"SENTRY_DSN": FAKE_DSN})
    with pytest.raises(SystemExit, match="SENTRY_DSN"):
        qualify.run_qualification(qargs(tmp_path), {"REQUESTY_API_KEY": "k"})
    with pytest.raises(SystemExit, match="not a candidate"):
        qualify.run_qualification(qargs(tmp_path, model="anthropic/claude-x"), ENV)


def test_canned_messages_are_a_complete_healthy_investigation_without_a_cluster():
    msgs = qualify.canned_messages("task text")
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "tool", "tool", "tool"]
    ids = [c["id"] for c in msgs[2]["tool_calls"]]
    assert ids == [m["tool_call_id"] for m in msgs[3:]]
    assert [c["function"]["name"] for c in msgs[2]["tool_calls"]] == ["k8s_get_node_status", "k8s_get_workload_status", "metrics_query"]
    assert attr({"attributes": {}}, "x") is None


# ---- the frozen selection rule -------------------------------------------------------------------------------------------
def art(model, qualifies=True, consistency=1.0, cost=0.0005, failing=()):
    gates = {"T1": True, "T2": True, "T3": True, **{g: False for g in failing}}
    return {"model": model, "qualifies": qualifies and not failing, "gates": gates, "t7_stability": {"tool_sequence_consistency": consistency, "measured_cost_usd_per_t3_run_mean": cost}}


N, M = qualify.CANDIDATES


def test_neither_passes_means_stop_and_ask_and_no_gate_is_waived():
    out = qualify.select_model([art(N, failing=("T3",)), art(M, failing=("T3",))])
    assert out["decision"] == "stop_and_ask_user" and out["selected"] is None and out["rule"].startswith("3")


def test_only_one_passing_is_selected():
    assert qualify.select_model([art(N, failing=("T3",)), art(M)])["selected"] == M
    assert qualify.select_model([art(N), art(M, failing=("T2",))])["selected"] == N


def test_both_passing_with_equal_consistency_chooses_the_lower_measured_cost():
    out = qualify.select_model([art(N, cost=0.00018), art(M, cost=0.00076)])
    assert out["selected"] == N and out["rule"].startswith("2") and "lower measured cost" in out["rule"]


def test_a_consistency_difference_of_at_least_the_margin_decides_before_cost():
    out = qualify.select_model([art(N, consistency=0.6, cost=0.0001), art(M, consistency=1.0, cost=0.9)])
    assert out["selected"] == M and "higher tool-sequence consistency" in out["rule"]
    close = qualify.select_model([art(N, consistency=0.85, cost=0.0001), art(M, consistency=1.0, cost=0.9)])
    assert close["selected"] == N  # difference 0.15 < 0.2


def test_equal_cost_is_not_decided_by_the_rule():
    assert qualify.select_model([art(N, cost=0.1), art(M, cost=0.1)])["decision"] == "stop_and_ask_user"


def test_select_accepts_only_the_two_candidates():
    with pytest.raises(SystemExit):
        qualify.select_model([art(N), art("anthropic/claude-x")])
    with pytest.raises(SystemExit):
        qualify.select_model([art(N), art(N)])
