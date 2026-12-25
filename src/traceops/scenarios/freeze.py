"""Frozen assertion set: everything that must not change between Experiment A and Experiment B."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from traceops.core.canonical import digest
from traceops.core.constants import COMPARISON_RULES, INVALID_RUN_CRITERIA, PRE_REQUEST_BOUND

from .loader import LoadedScenario


def frozen_assertion_set(loaded: Sequence[LoadedScenario]) -> dict[str, Any]:
    """Build the contract document. Order of input scenarios does not matter."""
    variants: dict[str, Any] = {}
    for ls in sorted(loaded, key=lambda x: x.scenario.variant):
        s = ls.scenario
        variants[s.variant] = {
            "scenario_version": s.version,
            "scenario_sha256": ls.sha256,
            "assertions": sorted(({"id": a.id, "required": a.required} for a in s.assertions), key=lambda a: a["id"]),
            "assertion_thresholds": s.assertion_thresholds.model_dump(),
            "hard_limits": s.hard_limits.model_dump(),
            "fault": s.fault.model_dump(),
            "ground_truth": s.ground_truth.model_dump(),
            "justifications": dict(sorted(s.justifications.items())),
        }
    return {
        "variants": variants,
        "invalid_run_criteria": dict(sorted(INVALID_RUN_CRITERIA.items())),
        "pre_request_bound": dict(sorted(PRE_REQUEST_BOUND.items())),
        "engine_checks": ["GROUND-TRUTH-COMPLETE"],
        "comparison_rules": list(COMPARISON_RULES),
    }


def frozen_assertion_set_hash(loaded: Sequence[LoadedScenario]) -> str:
    return digest(frozen_assertion_set(loaded))
