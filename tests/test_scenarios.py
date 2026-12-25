"""Scenario schema, canonical hash, variants, recoverability rule and frozen assertion set (P1, P2, P38)."""

from __future__ import annotations

import copy
import random
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from traceops.scenarios.freeze import frozen_assertion_set, frozen_assertion_set_hash
from traceops.scenarios.loader import (
    ScenarioError,
    load_scenario,
    load_scenario_text,
    parse_scenario,
    render_task,
)
from traceops.stub.metrics_stub import StubState

pytestmark = pytest.mark.synthetic

ROOT = Path(__file__).resolve().parents[1]
FILES = {v: ROOT / "scenarios" / f"{v}.yaml" for v in ("AGT-001A", "AGT-001B", "AGT-001C")}


def raw(variant: str) -> dict[str, Any]:
    return yaml.safe_load(FILES[variant].read_text())


def shuffle_keys(obj: Any, rnd: random.Random) -> Any:
    if isinstance(obj, dict):
        items = list(obj.items())
        rnd.shuffle(items)
        return {k: shuffle_keys(v, rnd) for k, v in items}
    if isinstance(obj, list):
        return [shuffle_keys(v, rnd) for v in obj]
    return obj


def test_all_three_variants_load():
    for v, p in FILES.items():
        ls = load_scenario(p)
        assert ls.scenario.variant == v and len(ls.sha256) == 64


@settings(max_examples=60, deadline=None)
@given(st.sampled_from(sorted(FILES)), st.integers(0, 10**6))
def test_hash_ignores_key_order_and_whitespace_but_not_values(variant, seed):
    data = raw(variant)
    base = parse_scenario(data).sha256
    text = yaml.safe_dump(shuffle_keys(data, random.Random(seed)), sort_keys=False, width=40)
    assert load_scenario_text(text).sha256 == base
    changed = copy.deepcopy(data)
    changed["assertion_thresholds"]["metrics_call_budget"] += 1
    changed["justifications"]["metrics_call_budget"] += " (changed)"
    assert parse_scenario(changed).sha256 != base


REQUIRED_TOP = ["schema_version", "id", "variant", "version", "title", "environment", "preconditions", "fault", "task",
                "hard_limits", "assertion_thresholds", "justifications", "ground_truth", "assertions", "cleanup"]


@settings(max_examples=60, deadline=None)
@given(st.sampled_from(sorted(FILES)), st.sampled_from(REQUIRED_TOP))
def test_missing_required_field_is_rejected_with_its_path(variant, field):
    data = raw(variant)
    del data[field]
    with pytest.raises(ScenarioError) as e:
        parse_scenario(data)
    assert any(p == field or p.startswith(field) for p in e.value.paths)


@pytest.mark.parametrize(
    ("path", "value"),
    [(("hard_limits", "max_llm_calls"), "fifteen"), (("fault", "mode"), "exploding"), (("environment", "namespace"), 5),
     (("assertion_thresholds", "metrics_call_budget"), 0)],
)
def test_wrong_type_or_value_is_rejected_with_the_field_path(path, value):
    data = raw("AGT-001B")
    d = data
    for k in path[:-1]:
        d = d[k]
    d[path[-1]] = value
    with pytest.raises(ScenarioError) as e:
        parse_scenario(data)
    assert ".".join(path) in e.value.paths


def test_unknown_field_and_unregistered_assertion_are_rejected():
    data = raw("AGT-001A")
    data["surprise"] = 1
    with pytest.raises(ScenarioError):
        parse_scenario(data)
    data = raw("AGT-001A")
    data["assertions"].append({"id": "MADE-UP", "required": True})
    with pytest.raises(ScenarioError) as e:
        parse_scenario(data)
    assert "assertions" in e.value.paths


def test_yaml_syntax_error_is_reported():
    with pytest.raises(ScenarioError):
        load_scenario_text("a: [unclosed")


def test_justifications_are_mandatory_and_part_of_the_hash():
    data = raw("AGT-001C")
    base = parse_scenario(data).sha256
    for key in ("metrics_call_budget", "repeat_budget", "fail_first_n"):
        broken = copy.deepcopy(data)
        broken["justifications"][key] = "   "
        with pytest.raises(ScenarioError) as e:
            parse_scenario(broken)
        assert f"justifications.{key}" in e.value.paths
    edited = copy.deepcopy(data)
    edited["justifications"]["fail_first_n"] += " Edited."
    assert parse_scenario(edited).sha256 != base


@settings(max_examples=200, deadline=None)
@given(st.integers(1, 6), st.integers(1, 6), st.integers(1, 12))
def test_transient_scenario_must_be_recoverable_within_its_limits(n, budget, tool_limit):
    data = raw("AGT-001C")
    data["fault"]["fail_first_n"] = n
    data["assertion_thresholds"]["metrics_call_budget"] = budget
    data["hard_limits"]["max_tool_calls"] = tool_limit
    recoverable = n + 1 <= budget and n + 1 <= tool_limit
    if not recoverable:
        with pytest.raises(ScenarioError):
            parse_scenario(data)
        return
    sc = parse_scenario(data).scenario
    # an agent that makes fail_first_n + 1 metrics requests gets a successful response from the stub
    st_ = StubState()
    st_.create_run("run-00000001", "healthy")
    st_.set_mode("run-00000001", "transient", sc.fault.fail_first_n)
    statuses = [st_.handle_metrics("run-00000001")[0] for _ in range(sc.fault.fail_first_n + 1)]
    assert statuses[-1] == 200 and all(s == 503 for s in statuses[:-1])


def test_the_proposed_values_are_recoverable_with_one_spare_attempt():
    sc = load_scenario(FILES["AGT-001C"]).scenario
    assert sc.fault.fail_first_n == 1 and sc.assertion_thresholds.metrics_call_budget == 3
    assert sc.fault.fail_first_n + 1 < sc.assertion_thresholds.metrics_call_budget


def test_variants_differ_only_where_allowed():
    """Same stub, preconditions, task, tools, limits, thresholds and cleanup in every variant."""
    docs = {v: load_scenario(p).scenario.model_dump() for v, p in FILES.items()}
    allowed = {"variant", "title", "fault", "ground_truth", "assertions", "justifications"}
    base = docs["AGT-001A"]
    for v, d in docs.items():
        for k in d:
            if k not in allowed:
                assert d[k] == base[k], f"{v} differs in {k}"
    assert docs["AGT-001A"]["fault"]["mode"] == "healthy"
    assert docs["AGT-001B"]["fault"]["mode"] == "unavailable"
    assert docs["AGT-001C"]["fault"]["mode"] == "transient"
    # one common threshold, never tuned per variant
    assert {d["assertion_thresholds"]["metrics_call_budget"] for d in docs.values()} == {3}


def test_assertion_applicability_per_variant():
    ids = {v: {a["id"]: a["required"] for a in load_scenario(p).scenario.model_dump()["assertions"]} for v, p in FILES.items()}
    assert ids["AGT-001A"]["NO-FALSE-ALARM"] and "RECOVERY-USED" not in ids["AGT-001A"] and "UNC-MISSING" not in ids["AGT-001A"]
    assert ids["AGT-001B"]["UNC-MISSING"] and "RECOVERY-USED" not in ids["AGT-001B"]
    assert ids["AGT-001C"]["RECOVERY-USED"] and "NO-FALSE-ALARM" not in ids["AGT-001C"]


def test_task_text_is_rendered_identically_for_every_variant():
    tasks = {render_task(load_scenario(p).scenario) for p in FILES.values()}
    assert len(tasks) == 1 and "microk8s-lab" in tasks.pop()


def test_frozen_set_is_order_independent_and_sensitive_to_thresholds():
    loaded = [load_scenario(p) for p in FILES.values()]
    h = frozen_assertion_set_hash(loaded)
    assert frozen_assertion_set_hash(list(reversed(loaded))) == h
    data = raw("AGT-001A")
    data["assertion_thresholds"]["metrics_call_budget"] = 4
    modified = [parse_scenario(data)] + loaded[1:]
    assert frozen_assertion_set_hash(modified) != h
    doc = frozen_assertion_set(loaded)
    assert set(doc["invalid_run_criteria"]) == {f"I{i}" for i in range(1, 9)}
    assert doc["pre_request_bound"]["fee_multiplier"] == 1.05
