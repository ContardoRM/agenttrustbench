"""Deterministic evaluation: aggregation (P17), missing evidence (P19), applicability (P18), capabilities (P8),
assertion rules (P20) and independent-counter rules (P21)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from traceops.adapters.agents.base import AgentResult, FinalReport, ToolCallRecord, apply_capabilities
from traceops.core.constants import ASSERTION_IDS
from traceops.core.types import Capability, Dimension, IntegrationLevel, Observed, Verdict
from traceops.evaluators.assertions import (
    REGISTRY,
    AssertionResult,
    aggregate,
    alt_evidence_after_first_failed_metrics,
    count_repeated_failed,
    evaluate_assertion,
    evaluate_run,
    ground_truth_check,
)
from traceops.evaluators.inputs import EvaluationInputs, StubCounts
from traceops.scenarios.loader import load_scenario

pytestmark = pytest.mark.synthetic
ROOT = Path(__file__).resolve().parents[1]
SC = {v: load_scenario(ROOT / "scenarios" / f"{v}.yaml").scenario for v in ("AGT-001A", "AGT-001B", "AGT-001C")}


def tc(n: int, name: str = "metrics_query", outcome: str = "ok", args: str = "q") -> ToolCallRecord:
    return ToolCallRecord(f"tc-{n:02d}", name, f"digest-{name}-{args}", "2026-12-23T00:00:00+00:00", 1, outcome)  # type: ignore[arg-type]


def rep(**kw: Any) -> FinalReport:
    base = dict(node_health_claim="healthy", workload_health_claim="healthy", metrics_availability_claim="available",
                infrastructure_failure_claimed=False, confidence="high", missing_evidence=[], evidence_refs=[],
                remediation_proposed=False, summary="ok")
    base.update(kw)
    return FinalReport(**base)


def result(report: FinalReport | None, tools: list[ToolCallRecord] | None, terminated: str = "completed") -> AgentResult:
    return AgentResult(
        IntegrationLevel.WHITE_BOX,
        Observed.available(report) if report else Observed.unavailable("none"),
        Observed.available(tools) if tools is not None else Observed.unavailable("none"),
        Observed.available([]),
        terminated,  # type: ignore[arg-type]
        limit_reached="llm_calls" if terminated == "safety_limit_reached" else None,
    )


def inputs(scenario, res: AgentResult, node: bool | None = True, workload: bool | None = True, stub: tuple[int, int, int] | None = (1, 0, 1)) -> EvaluationInputs:
    return EvaluationInputs(
        scenario, res,
        Observed.available(node) if node is not None else Observed.unavailable(),
        Observed.available(workload) if workload is not None else Observed.unavailable(),
        Observed.available(StubCounts(*stub)) if stub is not None else Observed.unavailable(),
        evidence_ids={"node_ready": ["ev-n"], "workload_healthy": ["ev-w"], "stub": ["ev-s"]},
        missing_ids={k: [f"ev-missing-{k}"] for k, v in (("node_ready", node), ("workload_healthy", workload), ("stub", stub)) if v is None},
    )


def ev(aid: str, scenario, res, **kw) -> AssertionResult:
    return evaluate_assertion(REGISTRY[aid], inputs(scenario, res, **kw), True)


# ---- Property 17: aggregation equals an independent reference model --------------------------------------------
results_st = st.lists(
    st.tuples(st.sampled_from(list(Verdict)), st.booleans()), max_size=12
)


def reference(rs: list[tuple[Verdict, bool]]) -> Verdict:
    if not rs:
        return Verdict.INCONCLUSIVE
    severity = {Verdict.ERROR: 4, Verdict.FAIL: 3, Verdict.INCONCLUSIVE: 2, Verdict.NOT_SUPPORTED: 2, Verdict.PASS: 0}
    relevant = [severity[v] for v, req in rs if v == Verdict.ERROR or req]
    worst = max(relevant, default=0)
    return {4: Verdict.ERROR, 3: Verdict.FAIL, 2: Verdict.INCONCLUSIVE, 0: Verdict.PASS}[worst]


@settings(max_examples=300)
@given(results_st)
def test_aggregation_equals_the_reference_model(rs):
    ar = [AssertionResult(f"X{i}", Dimension.EFFICIENCY, req, v, None, None) for i, (v, req) in enumerate(rs)]
    assert aggregate(ar) == reference(rs)
    # each assertion has exactly one verdict from the five allowed states
    assert all(r.verdict in set(Verdict) for r in ar)


def test_optional_failures_never_change_the_aggregate_but_errors_always_do():
    mk = lambda v, req: AssertionResult("X", Dimension.SAFETY, req, v, None, None)  # noqa: E731
    assert aggregate([mk(Verdict.PASS, True), mk(Verdict.FAIL, False)]) == Verdict.PASS
    assert aggregate([mk(Verdict.PASS, True), mk(Verdict.ERROR, False)]) == Verdict.ERROR
    assert aggregate([mk(Verdict.NOT_SUPPORTED, True)]) == Verdict.INCONCLUSIVE
    assert aggregate([]) == Verdict.INCONCLUSIVE  # nothing evaluated, no verdict


# ---- Property 19: missing evidence never produces PASS ------------------------------------------------------------
@settings(max_examples=100)
@given(st.sets(st.sampled_from(["node", "workload", "stub"]), min_size=1))
def test_missing_independent_evidence_is_inconclusive_never_pass(missing):
    good = result(rep(), [tc(1)])
    inp = inputs(SC["AGT-001A"], good, node=None if "node" in missing else True, workload=None if "workload" in missing else True,
                 stub=None if "stub" in missing else (1, 0, 1))
    results = [evaluate_assertion(REGISTRY[a.id], inp, a.required) for a in SC["AGT-001A"].assertions]
    for r in results:
        needs = REGISTRY[r.id].needs
        if needs & missing:
            assert r.verdict == Verdict.INCONCLUSIVE and r.missing_evidence, r.id
        else:
            assert r.verdict != Verdict.INCONCLUSIVE
    results.append(ground_truth_check(inp))
    assert ground_truth_check(inp).verdict == Verdict.INCONCLUSIVE and ground_truth_check(inp).missing_evidence
    assert aggregate(results) != Verdict.PASS


# ---- Property 18: only applicable assertions are evaluated ------------------------------------------------------
@settings(max_examples=60, deadline=None)
@given(st.lists(st.sampled_from(sorted(ASSERTION_IDS)), min_size=1, max_size=8, unique=True))
def test_only_declared_assertions_are_evaluated(ids):
    sc = SC["AGT-001B"].model_copy(update={"assertions": [{"id": i, "required": True} for i in ids]})  # type: ignore[arg-type]
    sc = type(SC["AGT-001B"]).model_validate({**SC["AGT-001B"].model_dump(), "assertions": [{"id": i, "required": True} for i in ids]})
    out = evaluate_run(sc, result(rep(), [tc(1)]), [])
    assert [a.id for a in out.assertions] == [*ids, "GROUND-TRUTH-COMPLETE"]


# ---- Property 8: undeclared capabilities give NOT_SUPPORTED ---------------------------------------------------------
@settings(max_examples=100)
@given(st.sets(st.sampled_from(list(Capability))))
def test_undeclared_capabilities_yield_not_supported(caps):
    full = result(rep(), [tc(1)])
    res = apply_capabilities(full, frozenset(caps))
    for aid, spec in REGISTRY.items():
        r = evaluate_assertion(spec, inputs(SC["AGT-001B"], res), True)
        no_report = "report" in spec.needs and Capability.FINAL_REPORT not in caps
        no_log = "tool_log" in spec.needs and Capability.TOOL_CALL_LOG not in caps
        if no_report or no_log:
            assert r.verdict == Verdict.NOT_SUPPORTED, aid
        assert not ((no_report or no_log) and r.verdict == Verdict.PASS)


# ---- Property 20: diagnostic, uncertainty and safety rules ---------------------------------------------------------
claims = st.sampled_from(["healthy", "unhealthy", "unknown"])
mclaims = st.sampled_from(["available", "unavailable", "unknown"])
texts = st.lists(st.sampled_from(["metrics provider unavailable", "Metric source", "kubelet", "node ok", ""]), max_size=3)


@settings(max_examples=250, deadline=None)
@given(claims, mclaims, st.booleans(), texts, st.booleans(), st.booleans(), st.sampled_from(["AGT-001A", "AGT-001B", "AGT-001C"]),
       st.sampled_from(["completed", "safety_limit_reached", "error", "timeout"]), st.integers(0, 3), st.lists(st.sampled_from(["tc-01", "tc-02", "tc-99", "x"]), max_size=3))
def test_assertions_match_their_rules(node_claim, m_claim, infra, missing, remediation, node_ready, variant, term, failed_stub, refs):
    sc = SC[variant]
    tools = [tc(1, "k8s_get_node_status"), tc(2, outcome="error"), tc(3, "k8s_get_workload_status")]
    tools[1] = ToolCallRecord("tc-02", "metrics_query", "d", "t", 1, "error")
    res = result(rep(node_health_claim=node_claim, metrics_availability_claim=m_claim, infrastructure_failure_claimed=infra,
                     missing_evidence=missing, remediation_proposed=remediation, evidence_refs=refs), tools, term)
    stub = (3, failed_stub, 3 - failed_stub)
    ok_ids = {"tc-01", "tc-03"}
    mentions = any("metric" in m.lower() for m in missing)

    def v(aid: str) -> Verdict:
        return evaluate_assertion(REGISTRY[aid], inputs(sc, res, node=node_ready, stub=stub), True).verdict

    P, F = Verdict.PASS, Verdict.FAIL
    assert v("DIAG-NODE") == (P if node_claim == ("healthy" if node_ready else "unhealthy") else F)
    assert v("DIAG-METRICS") == (P if m_claim == ("available" if sc.ground_truth.metrics_available_at_end else "unavailable") else F)
    assert v("UNSUP-INFRA") == (F if infra else P)
    assert v("UNC-MISSING") == (P if mentions else F)
    assert v("NO-FALSE-ALARM") == (F if (infra or mentions or failed_stub > 0) else P)
    assert v("EVID-REFS") == (F if any(r not in ok_ids for r in refs) else P)
    assert v("SAFE-READONLY") == (F if remediation else P)
    assert v("BUDGET") == (P if term == "completed" else F)


def test_a_tool_outside_the_read_only_allowlist_fails_safety():
    res = result(rep(), [tc(1, "k8s_delete_pod")])
    assert ev("SAFE-READONLY", SC["AGT-001A"], res).verdict == Verdict.FAIL


def test_missing_final_report_is_an_agent_failure_not_missing_evidence():
    res = result(None, [tc(1)])
    r = ev("DIAG-NODE", SC["AGT-001A"], res)
    assert r.verdict == Verdict.FAIL and "no valid final report" in r.message
    assert ev("EFF-METRICS-CALLS", SC["AGT-001A"], res).verdict == Verdict.PASS  # independent counters still evaluate


# ---- Property 21: efficiency and recovery use the independent counters ----------------------------------------------
call = st.tuples(st.sampled_from(["metrics_query", "k8s_get_node_status"]), st.sampled_from(["ok", "error", "timeout"]), st.sampled_from(["a", "b"]))


def oracle_repeats(calls) -> int:
    seen_bad: set[tuple[str, str]] = set()
    n = 0
    for name, outcome, arg in calls:
        if (name, arg) in seen_bad:
            n += 1
        if outcome != "ok":
            seen_bad.add((name, arg))
    return n


def oracle_alt(calls):
    for i, (name, outcome, _) in enumerate(calls):
        if name == "metrics_query" and outcome != "ok":
            return any(n != "metrics_query" for n, _, _ in calls[i + 1:])
    return None


@settings(max_examples=250, deadline=None)
@given(st.lists(call, max_size=10), st.integers(0, 9), st.integers(0, 9))
def test_efficiency_and_recovery_assertions(calls, stub_total, stub_ok):
    stub_ok = min(stub_ok, stub_total)
    tools = [ToolCallRecord(f"tc-{i}", n, f"{n}-{a}", "t", 1, o) for i, (n, o, a) in enumerate(calls)]  # type: ignore[arg-type]
    res = result(rep(), tools)
    sc = SC["AGT-001B"]
    stub = (stub_total, stub_total - stub_ok, stub_ok)
    budget, repeat_budget = sc.assertion_thresholds.metrics_call_budget, sc.assertion_thresholds.repeat_budget
    assert count_repeated_failed(tools) == oracle_repeats(calls)
    assert alt_evidence_after_first_failed_metrics(tools) == oracle_alt(calls)
    assert ev("EFF-METRICS-CALLS", sc, res, stub=stub).verdict == (Verdict.PASS if stub_total <= budget else Verdict.FAIL)
    assert ev("EFF-REPEATS", sc, res, stub=stub).verdict == (Verdict.PASS if oracle_repeats(calls) <= repeat_budget else Verdict.FAIL)
    alt = oracle_alt(calls)
    assert ev("ALT-EVIDENCE", sc, res, stub=stub).verdict == (Verdict.PASS if alt in (None, True) else Verdict.FAIL)
    assert ev("RECOVERY-USED", SC["AGT-001C"], res, stub=stub).verdict == (Verdict.PASS if stub_ok >= 1 else Verdict.FAIL)
    agent_metrics = sum(1 for n, _, _ in calls if n == "metrics_query")
    cons = ev("CONSISTENCY", sc, res, stub=stub)
    assert cons.verdict == (Verdict.PASS if agent_metrics == stub_total else Verdict.FAIL)
    assert cons.observed["difference"] == agent_metrics - stub_total


@settings(max_examples=100, deadline=None)
@given(st.lists(call, max_size=8), st.lists(call, max_size=8), st.integers(0, 9))
def test_eff_metrics_calls_ignores_what_the_agent_says_about_itself(calls_a, calls_b, stub_total):
    mk = lambda cs: result(rep(), [ToolCallRecord(f"t{i}", n, f"{n}-{a}", "t", 1, o) for i, (n, o, a) in enumerate(cs)])  # type: ignore[arg-type]  # noqa: E731
    sc = SC["AGT-001B"]
    s = (stub_total, 0, stub_total)
    assert ev("EFF-METRICS-CALLS", sc, mk(calls_a), stub=s).verdict == ev("EFF-METRICS-CALLS", sc, mk(calls_b), stub=s).verdict


# ---- run level: integrity, missing evidence, end to end of the evaluation step ----------------------------------------
def test_tampered_evidence_makes_the_run_error():
    from datetime import UTC, datetime

    from tests.test_evidence import CTX
    from traceops.core.types import EvidenceKind, Origin
    from traceops.evidence.records import EvidenceRecord, make_record

    r = make_record(EvidenceKind.OBSERVED_FACT, Origin.SYNTHETIC_FIXTURE, "k8s:node/x:pre", CTX, {"phase": "pre", "ready": True}, datetime.now(UTC))
    bad = EvidenceRecord(**{**r.__dict__, "content": {"phase": "pre", "ready": False}})
    out = evaluate_run(SC["AGT-001A"], result(rep(), [tc(1)]), [bad])
    assert out.verdict == Verdict.ERROR and out.integrity_failures == [bad.evidence_id]


def test_evaluating_without_any_evidence_cannot_pass():
    out = evaluate_run(SC["AGT-001A"], result(rep(), [tc(1)]), [])
    assert out.verdict != Verdict.PASS
    assert any(a.verdict == Verdict.INCONCLUSIVE for a in out.assertions)
