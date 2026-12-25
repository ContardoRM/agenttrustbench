"""Evaluation inputs: independent facts distilled from evidence records plus the agent's own result."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from traceops.adapters.agents.base import AgentResult
from traceops.core.types import EvidenceKind, Observed
from traceops.evidence.records import EvidenceRecord
from traceops.scenarios.models import Scenario


@dataclass(frozen=True)
class StubCounts:
    total: int
    failed: int
    successful: int


@dataclass(frozen=True)
class EvaluationInputs:
    scenario: Scenario
    agent: AgentResult
    node_ready: Observed[bool]
    workload_healthy: Observed[bool]
    stub: Observed[StubCounts]
    evidence_ids: dict[str, list[str]] = field(default_factory=dict)  # fact -> evidence ids used
    missing_ids: dict[str, list[str]] = field(default_factory=dict)  # fact -> MISSING_EVIDENCE ids


def _phase_records(records: Sequence[EvidenceRecord], prefix: str) -> list[EvidenceRecord]:
    return [r for r in records if r.source.startswith(prefix)]


def _fact_from_pre_post(
    records: Sequence[EvidenceRecord], prefix: str, key: str, name: str,
    ids: dict[str, list[str]], missing: dict[str, list[str]],
) -> Observed[bool]:
    """A boolean fact is True only if both the pre-run and the post-run observations say True."""
    recs = _phase_records(records, prefix)
    by_phase: dict[str, bool] = {}
    for r in recs:
        ids.setdefault(name, []).append(r.evidence_id)
        if r.kind == EvidenceKind.MISSING_EVIDENCE:
            missing.setdefault(name, []).append(r.evidence_id)
        else:
            phase = r.content.get("phase")
            val = r.content.get(key)
            if phase in ("pre", "post") and isinstance(val, bool):
                by_phase[phase] = val
    if missing.get(name) or set(by_phase) != {"pre", "post"}:
        return Observed.unavailable(f"{name}: pre/post observations incomplete")
    return Observed.available(all(by_phase.values()))


def build_inputs(scenario: Scenario, agent: AgentResult, records: Sequence[EvidenceRecord]) -> EvaluationInputs:
    ids: dict[str, list[str]] = {}
    missing: dict[str, list[str]] = {}
    node = _fact_from_pre_post(records, "k8s:node/", "ready", "node_ready", ids, missing)
    workload = _fact_from_pre_post(records, "k8s:deployment/", "available", "workload_healthy", ids, missing)

    stub: Observed[StubCounts] = Observed.unavailable("stub counters not collected")
    for r in _phase_records(records, "stub:/_admin/runs/"):
        c = r.content
        if r.content.get("label") != "post" and r.kind != EvidenceKind.MISSING_EVIDENCE:
            continue
        ids.setdefault("stub", []).append(r.evidence_id)
        if r.kind == EvidenceKind.MISSING_EVIDENCE:
            missing.setdefault("stub", []).append(r.evidence_id)
            continue
        if all(isinstance(c.get(k), int) and not isinstance(c.get(k), bool) for k in ("total", "failed", "successful")):
            stub = Observed.available(StubCounts(c["total"], c["failed"], c["successful"]))
    if missing.get("stub"):
        stub = Observed.unavailable("stub counters missing")
    return EvaluationInputs(scenario, agent, node, workload, stub, ids, missing)
