"""Validity rules (P37, P39, P42), budget ledger (P34), matrix and shuffle (P30), cost reconciliation inputs."""

from __future__ import annotations

import itertools
import json
from collections import Counter

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from traceops.core.constants import INVALID_RUN_CRITERIA
from traceops.orchestrator.ledger import BUCKET_LIMITS_USD, BudgetLedger
from traceops.orchestrator.matrix import (
    REPETITIONS,
    VARIANTS,
    VERSIONS,
    PlannedRun,
    RunSummary,
    full_matrix,
    incomplete_cells,
    phase_plan,
    shuffled,
)
from traceops.orchestrator.validity import (
    READINESS_CHECKS,
    GroundTruthSnapshot,
    ground_truth_drift,
    readiness_gate,
)

pytestmark = pytest.mark.synthetic


# ---- Property 37: the revised classification is tested in tests/test_classification.py ----


def test_the_exact_criteria_text_exists_for_every_code():
    assert list(INVALID_RUN_CRITERIA) == [f"I{i}" for i in range(1, 9)] and all(len(t) > 40 for t in INVALID_RUN_CRITERIA.values())


# ---- Property 39: readiness gate ---------------------------------------------------------------------------------------
@settings(max_examples=300)
@given(st.fixed_dictionaries({c: st.sampled_from([True, False, None]) for c in READINESS_CHECKS}))
def test_a_run_starts_if_and_only_if_every_readiness_check_passed(checks):
    ok, failed = readiness_gate(checks)
    assert ok == all(v is True for v in checks.values())
    assert failed == [c for c in READINESS_CHECKS if checks[c] is not True]


def test_an_unlisted_readiness_check_counts_as_failed():
    ok, failed = readiness_gate({c: True for c in READINESS_CHECKS[:-1]})
    assert not ok and failed == [READINESS_CHECKS[-1]]


def snap(**kw):
    base = dict(node_ready_status="True", deployment=(1, 1, 1), pod_uids=("a",), total_restarts=0, stub_pod_uid="s", stub_image_digest="d", complete=True)
    base.update(kw)
    return GroundTruthSnapshot(**base)


@pytest.mark.parametrize("post", [dict(node_ready_status="False"), dict(deployment=(2, 1, 1)), dict(deployment=(1, 1, 0)), dict(pod_uids=("b",)),
                                  dict(total_restarts=1), dict(stub_pod_uid="other"), dict(stub_image_digest="other")])
def test_every_listed_drift_is_detected(post):
    assert ground_truth_drift(snap(), snap(**post))


def test_no_drift_when_unchanged_and_incomplete_observations_are_not_drift():
    assert ground_truth_drift(snap(), snap()) == []
    assert ground_truth_drift(snap(), GroundTruthSnapshot(complete=False)) == []  # reported as missing evidence instead


# ---- Property 34: budget buckets -----------------------------------------------------------------------------------------
@settings(max_examples=200)
@given(st.lists(st.floats(0.0, 0.05), max_size=60), st.integers(0, 12), st.booleans())
def test_a_run_starts_only_when_the_bucket_can_fund_it(costs, pending, replacement):
    led = BudgetLedger(None)
    limit = 0.05
    for i, c in enumerate(costs):
        need = limit * ((pending + 1) if replacement else 1)
        remaining = BUCKET_LIMITS_USD["comparative"] - led.spent("comparative")
        d = led.decide("comparative", limit, pending, replacement)
        assert d.allowed == (remaining + 1e-9 >= need)
        if not d.allowed:
            break
        led.record("comparative", f"r{i}", c, "gateway_reported")
    assert led.spent("comparative") <= BUCKET_LIMITS_USD["comparative"] + 0.05  # nominal runs, bounded by one run of slack


def test_planned_runs_take_precedence_over_replacements():
    led = BudgetLedger(None, limits={"comparative": 2.0})
    led.record("comparative", "spent", 1.60, "gateway_reported")  # 0.40 left = 8 runs
    assert led.decide("comparative", 0.05, planned_not_started=7, is_replacement=True).allowed  # needs 8 x 0.05
    assert not led.decide("comparative", 0.05, planned_not_started=8, is_replacement=True).allowed  # would starve a planned run
    assert led.decide("comparative", 0.05, planned_not_started=8, is_replacement=False).allowed  # a planned run still can start


def test_thirty_planned_plus_twelve_replacements_exceed_the_comparative_bucket():
    assert 42 * 0.05 == pytest.approx(2.10) and 2.10 > BUCKET_LIMITS_USD["comparative"]
    assert (BUCKET_LIMITS_USD["comparative"] - 30 * 0.05) / 0.05 == pytest.approx(10)  # at most 10 more nominal-maximum runs


def test_buckets_are_independent_and_the_reserve_needs_approval(tmp_path):
    led = BudgetLedger(tmp_path / "ledger.json")
    led.record("smoke", "s1", 0.49, "gateway_reported")
    assert not led.decide("smoke", 0.05).allowed and led.decide("comparative", 0.05).allowed
    assert led.remaining("comparative") == BUCKET_LIMITS_USD["comparative"]
    assert not led.decide("reserve", 0.05).allowed
    assert BudgetLedger(None, reserve_approved=True).decide("reserve", 0.05).allowed
    assert not led.decide("nonexistent", 0.05).allowed
    again = BudgetLedger(tmp_path / "ledger.json")  # persisted
    assert again.spent("smoke") == pytest.approx(0.49) and json.loads((tmp_path / "ledger.json").read_text())["entries"][0]["basis"] == "gateway_reported"
    with pytest.raises(ValueError):
        led.record("smoke", "x", 0.01, "guess")


def test_bucket_limits_sum_to_the_approved_budget():
    assert sum(BUCKET_LIMITS_USD.values()) == pytest.approx(5.0) and BUCKET_LIMITS_USD["comparative"] == 2.0


# ---- Property 30: matrix and shuffled order ---------------------------------------------------------------------------------
def test_the_matrix_has_thirty_unique_combinations():
    m = full_matrix()
    assert len(m) == 30 == len(set(m)) == len(VARIANTS) * len(VERSIONS) * REPETITIONS
    assert Counter((p.variant, p.version) for p in m) == {(v, ver): 5 for v in VARIANTS for ver in VERSIONS}
    assert {p.phase for p in phase_plan("v1-baseline")} == {"A-baseline"} and len(phase_plan("v2-corrected")) == 15


@settings(max_examples=100)
@given(st.integers(0, 2**31), st.integers(0, 2**31), st.sampled_from(VERSIONS))
def test_shuffling_is_a_deterministic_permutation_per_phase(seed_a, seed_b, version):
    plan = phase_plan(version)
    one, two = shuffled(plan, seed_a), shuffled(plan, seed_a)
    assert one == two and sorted(one, key=lambda p: (p.variant, p.repetition)) == sorted(plan, key=lambda p: (p.variant, p.repetition))
    assert shuffled(plan, seed_b) == shuffled(plan, seed_b)  # independent seed per phase, each reproducible


def test_different_seeds_give_different_orders_for_some_seed():
    plan = phase_plan("v1-baseline")
    assert len({tuple(shuffled(plan, s)) for s in range(10)}) > 1


# ---- Property 42: incomplete cells are reported exactly ------------------------------------------------------------------------
cells = [(v, ver) for ver in VERSIONS for v in VARIANTS]
summary = st.builds(RunSummary, st.sampled_from(VARIANTS), st.sampled_from(VERSIONS), st.sampled_from(["valid", "invalid", "not_started"]), st.booleans())


@settings(max_examples=200)
@given(st.lists(summary, max_size=60))
def test_incomplete_cells_are_reported_exactly(summaries):
    out = {(c.variant, c.version): c for c in incomplete_cells(summaries)}
    for key in cells:
        valid = sum(1 for s in summaries if (s.variant, s.version) == key and s.status == "valid")
        invalid = sum(1 for s in summaries if (s.variant, s.version) == key and s.status == "invalid")
        repl = sum(1 for s in summaries if (s.variant, s.version) == key and s.is_replacement)
        if valid >= REPETITIONS:
            assert key not in out
        else:
            c = out[key]
            assert (c.planned, c.valid, c.invalid, c.replacements, c.missing) == (REPETITIONS, valid, invalid, repl, REPETITIONS - valid)


def test_failed_agent_runs_count_as_valid_so_the_sample_is_never_silently_reduced():
    full = [RunSummary("AGT-001B", "v1-baseline", "valid") for _ in range(5)]  # all five may well be verdict FAIL
    assert incomplete_cells(full, cells=[("AGT-001B", "v1-baseline")]) == []
    four = full[:4] + [RunSummary("AGT-001B", "v1-baseline", "invalid")]
    c = incomplete_cells(four, cells=[("AGT-001B", "v1-baseline")])[0]
    assert (c.valid, c.invalid, c.missing) == (4, 1, 1)


def test_planned_run_identity_is_hashable_and_ordered():
    assert len({PlannedRun("A-baseline", "AGT-001A", "v1-baseline", i) for i in range(1, 6)}) == 5
    assert list(itertools.islice(full_matrix(), 1))[0].repetition == 1
