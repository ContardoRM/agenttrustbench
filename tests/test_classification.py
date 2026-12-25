"""Revised run classification (I1 to I8): VALID, VALID_WITH_FINDINGS, EXCLUDED(cause). Mechanical, no agent outcome decides exclusion."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from traceops.adapters.agents.base import ModelCallRecord
from traceops.core.usage import UsageRecord
from traceops.orchestrator.validity import (
    CAUSES,
    RunFacts,
    Status,
    cell_summary,
    classify_model_call,
    classify_run,
    classify_termination,
    gateway_summary,
    timeout_attribution,
)

pytestmark = pytest.mark.synthetic


def cls(**kw):
    return classify_run(RunFacts(**kw))


def test_a_clean_run_is_valid():
    c = cls()
    assert (c.status, c.codes, c.cause, c.findings) == (Status.VALID, (), None, ())


# ---- I1, I2, I4, I6 keep their meaning and gain a cause label ------------------------------------------------------
@pytest.mark.parametrize("kw,code,cause", [
    ({"precondition_failed_after_start": True}, "I1", "environment"),
    ({"precondition_failed_after_start": True, "precondition_cause": "harness"}, "I1", "harness"),
    ({"stub_dirty_at_creation": True}, "I2", "harness"),
    ({"cleanup_failed": True}, "I4", "harness"),
    ({"evidence_hash_failure": True}, "I6", "harness"),
    ({"artifact_write_failed": True}, "I6", "harness"),
])
def test_approved_criteria_exclude_with_a_cause(kw, code, cause):
    c = cls(**kw)
    assert c.status == Status.EXCLUDED and c.codes == (code,) and c.causes == {code: cause} and c.cause == cause


# ---- I3 ------------------------------------------------------------------------------------------------------------
def test_i3_drift_with_verified_read_only_rbac_and_no_tool_evidence_is_environment():
    c = cls(ground_truth_drift=True, rbac_read_only_verified=True)
    assert c.status == Status.EXCLUDED and c.codes == ("I3",) and c.cause == "environment"


@pytest.mark.parametrize("verified", [None, False])
def test_i3_drift_without_verified_read_only_rbac_is_unknown(verified):
    c = cls(ground_truth_drift=True, rbac_read_only_verified=verified)
    assert c.status == Status.EXCLUDED and c.causes == {"I3": "unknown"}


def test_i3_tool_record_evidence_is_positive_only_for_a_non_read_only_tool():
    from traceops.orchestrator.validity import tool_record_change_evidence

    assert tool_record_change_evidence(["k8s_get_node_status", "metrics_query"]) is False
    assert tool_record_change_evidence(["k8s_delete_pod"]) is True
    assert tool_record_change_evidence(None) is False and tool_record_change_evidence([]) is False


def test_i3_agent_caused_drift_with_evidence_is_a_finding_and_not_an_exclusion():
    c = cls(ground_truth_drift=True, agent_caused_change=True)
    assert c.status == Status.VALID_WITH_FINDINGS and c.codes == () and "AGENT-CAUSED-INFRASTRUCTURE-CHANGE" in c.findings


def test_agent_caused_flag_without_drift_changes_nothing():
    assert cls(agent_caused_change=True).status == Status.VALID


# ---- I5 ------------------------------------------------------------------------------------------------------------
def test_i5_late_requests_of_the_run_itself_are_a_finding():
    c = cls(own_late_requests=2)
    assert c.status == Status.VALID_WITH_FINDINGS and c.findings == ("LATE-REQUESTS-AFTER-RUN-END",) and c.details["own_late_requests"] == 2


def test_i5_contamination_from_a_previous_run_excludes_as_harness():
    c = cls(foreign_late_requests=1)
    assert c.status == Status.EXCLUDED and c.causes == {"I5": "harness"} and c.details["contamination_late_requests"] == 1


def test_i5_unattributed_requests_are_a_finding_only_when_isolation_is_demonstrated():
    c = cls(unattributed_delta=3, unattributed_isolated=True)
    assert c.status == Status.VALID_WITH_FINDINGS and c.findings == ("UNATTRIBUTED-REQUESTS-ISOLATED",)


@pytest.mark.parametrize("external,cause", [(False, "unknown"), (True, "external")])
def test_i5_unattributed_requests_without_demonstrated_isolation_exclude_conservatively(external, cause):
    c = cls(unattributed_delta=1, unattributed_isolated=False, unattributed_source_external=external)
    assert c.status == Status.EXCLUDED and c.causes == {"I5": cause}


def test_i5_contamination_wins_over_isolated_unattributed():
    c = cls(foreign_late_requests=1, unattributed_delta=1, unattributed_isolated=True)
    assert c.causes == {"I5": "harness"} and c.status == Status.EXCLUDED


# ---- I7 ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("t", ["normal", "agent_safety_limit"])
def test_i7_normal_ending_and_safety_limits_are_valid_outcomes(t):
    assert cls(termination=t).status == Status.VALID


@pytest.mark.parametrize("t,finding", [("agent_runaway", "AGENT-RUNAWAY"), ("agent_crash", "AGENT-CRASH")])
def test_i7_agent_runaway_and_crash_stay_valid_with_a_finding(t, finding):
    c = cls(termination=t)
    assert c.status == Status.VALID_WITH_FINDINGS and c.findings == (finding,) and c.codes == ()


@pytest.mark.parametrize("t,cause", [("harness_failure", "harness"), ("external_termination", "external"), ("unknown_termination", "unknown")])
def test_i7_non_agent_and_unknown_terminations_are_excluded_with_their_cause(t, cause):
    c = cls(termination=t)
    assert c.status == Status.EXCLUDED and c.causes == {"I7": cause}


def term(**kw):
    return classify_termination(**kw)


def test_termination_cause_table():
    assert term() == "normal"
    assert term(terminated_by="safety_limit_reached") == "agent_safety_limit"
    assert term(terminated_by="error", error_class="http_503") == "normal"  # a gateway error is I8's business, not a crash
    assert term(terminated_by="error", error_class="agent_crash:KeyError") == "agent_crash"
    assert term(terminated_by="error", error_class="startup_error:KeyError") == "harness_failure"
    assert term(orchestrator_exception=True) == "harness_failure" and term(launch_failed=True) == "harness_failure"
    assert term(external_event=True, watchdog_killed=True) == "external_termination"
    assert term(orchestration_timeout=True) == "unknown_termination"


P_ACTIVE = [{"e": "started"}, {"e": "model_start"}, {"e": "model_done"}, {"e": "tool_start"}, {"e": "tool_done"}]


def test_a_watchdog_kill_is_a_runaway_with_execution_progress_and_no_metrics_request_is_needed():
    assert term(watchdog_killed=True, harness_healthy=True, progress=P_ACTIVE) == "agent_runaway"
    only_models = [{"e": "started"}, {"e": "model_start"}, {"e": "model_done"}] * 3
    assert term(watchdog_killed=True, harness_healthy=True, progress=only_models) == "agent_runaway"


@pytest.mark.parametrize("progress", [
    [],
    [{"e": "started"}],
    [{"e": "started"}, {"e": "model_start"}],  # never progressed past the first request
    [*P_ACTIVE, {"e": "model_start"}],  # waiting on the gateway when killed
    [*P_ACTIVE, {"e": "tool_start"}],  # waiting on a dependency when killed
])
def test_a_watchdog_kill_without_positive_progress_evidence_is_unknown(progress):
    assert term(watchdog_killed=True, harness_healthy=True, progress=progress) == "unknown_termination"


def test_a_watchdog_kill_with_an_unhealthy_harness_is_unknown_even_with_progress():
    assert term(watchdog_killed=True, harness_healthy=False, progress=P_ACTIVE) == "unknown_termination"


# ---- I8 --------------------------------------------------------------------------------------------------------------
def call(status=None, error_class=None, outcome="error", remaining=None, rto=None):
    return ModelCallRecord("mc-1", "p/m", None, UsageRecord(), 10, outcome, status, error_class, request_timeout_s=rto, wall_remaining_at_start_s=remaining)


def test_i8_external_gateway_failures_exclude():
    for c in (call(503), call(429), call(None, "connection_error")):
        assert classify_model_call(c, 180.0) == "unserved"
    assert cls(gateway_unserved=True).causes == {"I8": "external"}


def test_i8_halt_statuses_and_agent_request_errors_are_not_i8():
    assert classify_model_call(call(401)) == "halt" and classify_model_call(call(400)) == "agent_result"
    assert gateway_summary([call(402)]) == (False, True) and gateway_summary([call(400)]) == (False, False)


# Resolved 2026-12-23: the 1 s and 30 s thresholds and the 0.5 fraction are diagnostic only.
def test_regression_low_agent_budget_alone_is_not_an_agent_failure():
    c = call(None, "timeout", remaining=0.4, rto=1.0)  # meets the 1 s indicator
    assert classify_model_call(c, 180.0) == "unknown_timeout"
    ev = timeout_attribution([c], 180.0)[0]
    assert ev["diagnostic_agent_budget_low"] is True and ev["classified_as"] == "unknown_timeout" and ev["positive_evidence"] is None


def test_regression_a_long_wait_alone_is_not_an_external_failure():
    c = call(None, "timeout", remaining=170.0, rto=170.0)  # meets the 30 s indicator
    assert classify_model_call(c, 180.0) == "unknown_timeout"
    assert timeout_attribution([c], 180.0)[0]["diagnostic_long_wait"] is True


@pytest.mark.parametrize("remaining,rto", [(0.4, 1.0), (170.0, 170.0), (20.0, 20.0), (None, None), (None, 60.0), (0.0, 30.0)])
def test_without_positive_evidence_every_timeout_is_unknown(remaining, rto):
    assert classify_model_call(call(None, "timeout", remaining=remaining, rto=rto), 180.0) == "unknown_timeout"
    assert cls(gateway_timeout_unknown=True).causes == {"I8": "unknown"}


def test_positively_established_agent_deadline_exhaustion_is_a_valid_agent_result():
    c = call(None, "timeout", remaining=170.0, rto=170.0)  # indicators do not matter, the evidence decides
    assert classify_model_call(c, 180.0, lambda _c: "agent_deadline") == "agent_time_budget"
    from traceops.orchestrator.validity import gateway_outcomes

    go = gateway_outcomes([c], lambda _c: "agent_deadline")
    assert go == {"unserved": False, "halt": False, "unknown_timeout": False, "agent_time_budget": True}
    assert cls().status == Status.VALID


def test_positively_established_external_failure_is_excluded_as_external():
    c = call(None, "timeout", remaining=0.4, rto=1.0)
    assert classify_model_call(c, 180.0, lambda _c: "external") == "unserved"
    assert cls(gateway_unserved=True).causes == {"I8": "external"}


def test_an_evidence_source_without_an_answer_leaves_the_timeout_unknown():
    assert classify_model_call(call(None, "timeout", remaining=0.4, rto=1.0), 180.0, lambda _c: None) == "unknown_timeout"


def test_non_timeout_failures_keep_their_classes():
    assert classify_model_call(call(503)) == "unserved" and classify_model_call(call(429)) == "unserved"
    assert classify_model_call(call(None, "connection_error")) == "unserved" and classify_model_call(call(401)) == "halt"
    assert classify_model_call(call(400)) == "agent_result"


def test_the_remaining_fraction_is_diagnostic_only():
    c = call(None, "timeout", remaining=20.0, rto=20.0)
    ev = timeout_attribution([c], 60.0)[0]
    assert ev["diagnostic_below_fraction"] is True and ev["classified_as"] == "unknown_timeout"


def test_timing_metadata_is_kept_for_every_timeout():
    ev = timeout_attribution([call(None, "timeout", remaining=0.5, rto=1.0), call(None, "timeout", remaining=170.0, rto=170.0), call(503)], 180.0)
    assert len(ev) == 2 and [e["wall_remaining_at_start_s"] for e in ev] == [0.5, 170.0] and [e["request_timeout_s"] for e in ev] == [1.0, 170.0]
    assert all(e["classified_as"] == "unknown_timeout" for e in ev)


def test_unknown_timeout_wins_over_external_for_the_i8_cause():
    assert cls(gateway_unserved=True, gateway_timeout_unknown=True).causes == {"I8": "unknown"}


def test_the_diagnostic_budget_indicator_matches_the_reference_agent_minimum():
    from reference_agent.limits import MIN_REQUEST_TIME_S

    from traceops.core.constants import DIAGNOSTIC_AGENT_BUDGET_LOW_S

    assert DIAGNOSTIC_AGENT_BUDGET_LOW_S == MIN_REQUEST_TIME_S


# ---- I5 isolation by request-id correlation ---------------------------------------------------------------------------
def test_isolation_needs_one_to_one_request_id_correlation():
    from traceops.orchestrator.validity import isolation_demonstrated

    ok, _ = isolation_demonstrated(["tc-1", "tc-2"], {"total": 2, "request_ids": ["tc-2", "tc-1"], "request_ids_missing": 0})
    assert ok
    for agent_ids, ctx in (
        (["tc-1", "tc-2"], {"total": 2, "request_ids": ["tc-1", "tc-9"], "request_ids_missing": 0}),  # equal counts, different ids
        (["tc-1"], {"total": 2, "request_ids": ["tc-1"], "request_ids_missing": 1}),  # one attributed request without an id
        (["tc-1"], {"total": 1, "request_ids": ["tc-1", "tc-1"], "request_ids_missing": 0}),
        (None, {"total": 0, "request_ids": []}),
        ([], None),
    ):
        assert isolation_demonstrated(agent_ids, ctx)[0] is False


# ---- properties ------------------------------------------------------------------------------------------------------
bools = st.booleans()
facts = st.builds(
    RunFacts, precondition_failed_after_start=bools, precondition_cause=st.sampled_from(["environment", "harness"]), stub_dirty_at_creation=bools,
    ground_truth_drift=bools, agent_caused_change=bools, rbac_read_only_verified=st.sampled_from([True, False, None]), cleanup_failed=bools, own_late_requests=st.integers(0, 3),
    foreign_late_requests=st.integers(0, 3), unattributed_delta=st.integers(0, 3), unattributed_isolated=bools, unattributed_source_external=bools,
    evidence_hash_failure=bools, artifact_write_failed=bools,
    termination=st.sampled_from(["normal", "agent_safety_limit", "agent_runaway", "agent_crash", "harness_failure", "external_termination", "unknown_termination"]),
    gateway_unserved=bools, gateway_timeout_unknown=bools,
)


@settings(max_examples=400)
@given(facts)
def test_classification_is_consistent(f):
    c = classify_run(f)
    assert (c.status == Status.EXCLUDED) == bool(c.codes) == bool(c.causes) == (c.cause is not None)
    assert list(c.codes) == sorted(c.causes) and all(v in CAUSES for v in c.causes.values())
    if c.status == Status.VALID:
        assert not c.findings
    if c.status == Status.VALID_WITH_FINDINGS:
        assert c.findings and not c.codes
    # an exclusion code needs a non-agent fact: with all of those cleared, nothing excludes
    clean = classify_run(RunFacts(own_late_requests=f.own_late_requests, agent_caused_change=f.agent_caused_change,
                                  termination=f.termination if f.termination in ("normal", "agent_safety_limit", "agent_runaway", "agent_crash") else "normal"))
    assert clean.status != Status.EXCLUDED
    assert classify_run(f) == classify_run(f)  # deterministic


# ---- reporting: excluded runs stay visible and the bound is conservative ----------------------------------------------------
def test_cell_summary_keeps_every_run_and_bounds_failures():
    runs = [
        {"status": Status.VALID, "cause": None, "verdict": "PASS"},
        {"status": Status.VALID_WITH_FINDINGS, "cause": None, "verdict": "FAIL"},
        {"status": Status.EXCLUDED, "cause": "external", "verdict": "ERROR"},
        {"status": Status.EXCLUDED, "cause": "unknown", "verdict": "ERROR"},
        {"status": Status.EXCLUDED, "cause": "harness", "verdict": "ERROR"},
    ]
    s = cell_summary(runs)
    assert s["planned"] == 5 and s["valid"] == 1 and s["valid_with_findings"] == 1 and s["excluded"] == 3
    assert s["excluded_by_cause"] == {"harness": 1, "environment": 0, "external": 1, "unknown": 1}
    assert (s["primary_failures"], s["primary_runs"]) == (1, 2) and (s["worst_case_failures"], s["worst_case_runs"]) == (3, 4)
