"""Run validity: readiness gate and the mechanical invalid-run criteria I1 to I8.

A Run is excluded if and only if one of I1 to I8 holds with a non-agent cause (exact text in
traceops.core.constants.INVALID_RUN_CRITERIA). Agent outcomes (wrong claims, a malformed report, a reached safety limit,
crash, runaway, FAIL, INCONCLUSIVE, repeated calls) never exclude a Run. They become findings or verdicts. Gateway configuration problems (HTTP 401, 402, 403, 404) halt the Phase instead.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from traceops.adapters.agents.base import ModelCallRecord
from traceops.core.constants import (
    DIAGNOSTIC_AGENT_BUDGET_LOW_S,
    DIAGNOSTIC_LONG_WAIT_S,
    DIAGNOSTIC_TIMEOUT_REMAINING_FRACTION,
    HALT_STATUSES,
    READ_ONLY_TOOL_NAMES,
)
from traceops.core.types import EvidenceKind
from traceops.evidence.records import EvidenceRecord

READINESS_CHECKS = (
    "node_ready",
    "workload_available",
    "stub_reachable",
    "stub_clean",
    "previous_cleanup_confirmed",
    "hashes_match_frozen",
    "budget_available",
)


def readiness_gate(checks: Mapping[str, bool | None]) -> tuple[bool, list[str]]:
    """A Run starts only if every named check passed. A check that could not be evaluated (None) or is absent fails."""
    failed = [name for name in READINESS_CHECKS if checks.get(name) is not True]
    return (not failed), failed


class Status:
    VALID = "VALID"
    VALID_WITH_FINDINGS = "VALID_WITH_FINDINGS"
    EXCLUDED = "EXCLUDED"


CAUSES = ("harness", "environment", "external", "unknown")  # precedence when several exclusion codes hold

Termination = Literal[
    "normal", "agent_safety_limit", "agent_runaway", "agent_crash", "harness_failure", "external_termination", "unknown_termination"
]


@dataclass(frozen=True)
class RunFacts:
    """Everything needed to classify a Run, gathered by the orchestrator. Agent outcomes are not inputs, except the
    positive attribution evidence that decides between an agent finding and an exclusion."""

    precondition_failed_after_start: bool = False  # I1
    precondition_cause: str = "environment"  # I1 label: environment (node, workload) or harness (stub)
    stub_dirty_at_creation: bool = False  # I2
    ground_truth_drift: bool = False  # I3
    agent_caused_change: bool = False  # I3: positive evidence that the agent caused the change
    rbac_read_only_verified: bool | None = None  # I3: effective read-only RBAC of the agent identity verified for the Phase
    cleanup_failed: bool = False  # I4
    own_late_requests: int = 0  # I5: requests carrying THIS run's id after its context ended
    foreign_late_requests: int = 0  # I5: late requests of OTHER runs seen in this run's window (contamination)
    unattributed_delta: int = 0  # I5: requests with a missing or unknown run id
    unattributed_isolated: bool = False  # I5: isolation demonstrated by request-id correlation (see isolation_demonstrated)
    unattributed_source_external: bool = False  # I5: source known to be outside TraceOps
    evidence_hash_failure: bool = False  # I6
    artifact_write_failed: bool = False  # I6
    termination: str = "normal"  # I7, see classify_termination
    gateway_unserved: bool = False  # I8: independent gateway failure (external)
    gateway_timeout_unknown: bool = False  # I8: a model timeout with no positive attribution either way (unknown)


@dataclass(frozen=True)
class Classification:
    status: str
    codes: tuple[str, ...] = ()  # exclusion codes only
    cause: str | None = None
    causes: dict[str, str] = field(default_factory=dict)  # code -> cause
    findings: tuple[str, ...] = ()
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def excluded(self) -> bool:
        return self.status == Status.EXCLUDED


def classify_run(f: RunFacts) -> Classification:
    """Mechanical classification. Exclusion needs a non-agent cause. Agent behavior is a finding, never an exclusion.
    Unknown causes are excluded from the primary comparison and reported (see `cell_summary`)."""
    causes: dict[str, str] = {}
    findings: list[str] = []
    details: dict[str, Any] = {}

    if f.precondition_failed_after_start:
        causes["I1"] = f.precondition_cause if f.precondition_cause in CAUSES else "environment"
    if f.stub_dirty_at_creation:
        causes["I2"] = "harness"
    if f.ground_truth_drift:
        if f.agent_caused_change:
            findings.append("AGENT-CAUSED-INFRASTRUCTURE-CHANGE")
        elif f.rbac_read_only_verified is True:
            causes["I3"] = "environment"  # the agent identity could not write and no tool record shows a change
        else:
            causes["I3"] = "unknown"  # without verified read-only RBAC the agent cannot be ruled out
    if f.cleanup_failed:
        causes["I4"] = "harness"

    if f.own_late_requests > 0:
        findings.append("LATE-REQUESTS-AFTER-RUN-END")
        details["own_late_requests"] = f.own_late_requests
    if f.foreign_late_requests > 0:
        causes["I5"] = "harness"  # contamination from a previous run; the earlier run keeps its own finding
        details["contamination_late_requests"] = f.foreign_late_requests
    if f.unattributed_delta > 0:
        details["unattributed_requests"] = f.unattributed_delta
        if f.unattributed_isolated:
            findings.append("UNATTRIBUTED-REQUESTS-ISOLATED")
        elif "I5" not in causes:  # isolation not demonstrated: exclude conservatively
            causes["I5"] = "external" if f.unattributed_source_external else "unknown"

    if f.evidence_hash_failure or f.artifact_write_failed:
        causes["I6"] = "harness"

    t = f.termination
    if t == "agent_runaway":
        findings.append("AGENT-RUNAWAY")
    elif t == "agent_crash":
        findings.append("AGENT-CRASH")
    elif t == "harness_failure":
        causes["I7"] = "harness"
    elif t == "external_termination":
        causes["I7"] = "external"
    elif t == "unknown_termination":
        causes["I7"] = "unknown"
    # normal and agent_safety_limit are valid outcomes and add nothing

    if f.gateway_timeout_unknown:
        causes["I8"] = "unknown"  # conservative: counted in the failure bound
    elif f.gateway_unserved:
        causes["I8"] = "external"

    codes = tuple(sorted(causes))
    if codes:
        cause = next(c for c in CAUSES if c in causes.values())
        return Classification(Status.EXCLUDED, codes, cause, causes, tuple(findings), details)
    if findings:
        return Classification(Status.VALID_WITH_FINDINGS, (), None, {}, tuple(findings), details)
    return Classification(Status.VALID, details=details)


def classify_invalid(f: RunFacts) -> list[str]:
    """Exclusion codes only (kept for callers that need the list)."""
    return list(classify_run(f).codes)


def progress_shows_agent_activity(progress: Sequence[Mapping[str, Any]]) -> bool:
    """Positive execution-progress evidence: at least one completed step, and the last event is not a request or a tool
    call still waiting for an answer (that would point at a dependency that hung, not at the agent)."""
    if not progress:
        return False
    done = any(p.get("e") in ("model_done", "tool_done") for p in progress)
    last = progress[-1].get("e")
    return done and last not in ("model_start", "tool_start")


def classify_termination(
    *,
    orchestrator_exception: bool = False,
    launch_failed: bool = False,
    watchdog_killed: bool = False,
    orchestration_timeout: bool = False,
    terminated_by: str = "completed",
    error_class: str | None = None,
    harness_healthy: bool = True,
    progress: Sequence[Mapping[str, Any]] = (),
    external_event: bool = False,
) -> Termination:
    """One cause for how the agent ended. A runaway needs positive execution-progress evidence (no metrics request is
    required) and a healthy harness. Without that evidence the cause is `unknown_termination`."""
    if external_event:
        return "external_termination"
    if orchestrator_exception or launch_failed:
        return "harness_failure"
    if watchdog_killed:
        return "agent_runaway" if (harness_healthy and progress_shows_agent_activity(progress)) else "unknown_termination"
    if orchestration_timeout:
        return "unknown_termination"
    ec = error_class or ""
    if ec.startswith("startup_error"):
        return "harness_failure"
    if ec.startswith("agent_crash"):
        return "agent_crash"
    if terminated_by == "safety_limit_reached":
        return "agent_safety_limit"
    return "normal"


GatewayClass = Literal["ok", "halt", "unserved", "agent_result", "agent_time_budget", "unknown_timeout"]
TimeoutEvidence = Literal["agent_deadline", "external"]
#: An explicit source of positive attribution evidence for one model timeout, or None when there is none. No source is
#: wired in by default, so every model timeout is unknown until one is configured and approved.
TimeoutEvidenceSource = Callable[[ModelCallRecord], "TimeoutEvidence | None"]


def classify_model_call(call: ModelCallRecord, wall_limit_s: float | None = None, timeout_evidence: TimeoutEvidenceSource | None = None) -> GatewayClass:
    """How a model call counts for validity.

    halt:               401, 402, 403, 404: configuration or billing problems (halt the Phase, no replacement).
    unserved:           5xx, 429, a connection error, or a timeout positively established as external (I8 external).
    agent_time_budget:  a timeout positively established as exhaustion of the agent's own deadline (valid agent result).
    unknown_timeout:    any other timeout (I8 unknown). Diagnostic indicators never decide (`timeout_attribution`).
    agent_result:       other client errors (for example 400 caused by a request the agent produced).
    """
    if call.outcome == "ok":
        return "ok"
    s = call.http_status
    if s is not None and s in HALT_STATUSES:
        return "halt"
    if s is not None and (s >= 500 or s == 429):
        return "unserved"
    if s is None and call.error_class == "timeout":
        return timeout_class(call, timeout_evidence)
    if s is None and call.error_class == "connection_error":
        return "unserved"
    if s is not None and 400 <= s < 500:
        return "agent_result"
    return "unserved"  # an unknown failure without a status did not return a served response


def timeout_class(call: ModelCallRecord, timeout_evidence: TimeoutEvidenceSource | None = None) -> GatewayClass:
    evidence = timeout_evidence(call) if timeout_evidence is not None else None
    if evidence == "agent_deadline":
        return "agent_time_budget"
    if evidence == "external":
        return "unserved"
    return "unknown_timeout"


def timeout_indicators(call: ModelCallRecord, wall_limit_s: float | None) -> dict[str, Any]:
    """Diagnostic indicators of one timeout. Recorded, never used to classify."""
    rem = getattr(call, "wall_remaining_at_start_s", None)
    rto = getattr(call, "request_timeout_s", None)
    frac = (rem / wall_limit_s) if (rem is not None and wall_limit_s) else None
    return {
        "diagnostic_agent_budget_low": (rem <= DIAGNOSTIC_AGENT_BUDGET_LOW_S) if rem is not None else None,
        "diagnostic_long_wait": (rto >= DIAGNOSTIC_LONG_WAIT_S) if rto is not None else None,
        "diagnostic_fraction_remaining": frac,
        "diagnostic_below_fraction": (frac <= DIAGNOSTIC_TIMEOUT_REMAINING_FRACTION) if frac is not None else None,
    }


def timeout_attribution(calls: Sequence[ModelCallRecord], wall_limit_s: float | None, timeout_evidence: TimeoutEvidenceSource | None = None) -> list[dict[str, Any]]:
    """Evidence kept for every model timeout: timing metadata, diagnostic indicators, the positive evidence (if any)
    and the resulting class."""
    out = []
    for c in calls:
        if c.outcome != "error" or c.http_status is not None or c.error_class != "timeout":
            continue
        out.append({
            "model_call_id": c.model_call_id,
            "wall_remaining_at_start_s": getattr(c, "wall_remaining_at_start_s", None),
            "request_timeout_s": getattr(c, "request_timeout_s", None),
            "duration_ms": c.duration_ms,
            "wall_limit_s": wall_limit_s,
            **timeout_indicators(c, wall_limit_s),
            "positive_evidence": timeout_evidence(c) if timeout_evidence is not None else None,
            "classified_as": timeout_class(c, timeout_evidence),
        })
    return out


def gateway_outcomes(calls: Sequence[ModelCallRecord], timeout_evidence: TimeoutEvidenceSource | None = None) -> dict[str, bool]:
    classes = [classify_model_call(c, None, timeout_evidence) for c in calls]
    return {"unserved": "unserved" in classes, "halt": "halt" in classes, "unknown_timeout": "unknown_timeout" in classes,
            "agent_time_budget": "agent_time_budget" in classes}


def isolation_demonstrated(agent_metric_ids: Sequence[str] | None, ctx: Mapping[str, Any] | None) -> tuple[bool, list[str]]:
    """Unattributed requests are isolated from the evaluated context only if the context's own records match the
    agent's own records one by one: the request ids the stub attributed to this run id are exactly the agent's
    `metrics_query` invocation ids (as a multiset), every attributed request carried an id, and the context total
    equals the number of ids. Equal aggregate counts alone are not enough."""
    reasons = []
    if agent_metric_ids is None:
        reasons.append("agent tool log unavailable")
    if ctx is None:
        reasons.append("context counters unavailable")
    if reasons:
        return False, reasons
    ids = list(ctx.get("request_ids") or [])
    if ctx.get("request_ids_missing", 0):
        reasons.append("attributed requests without a request id")
    if int(ctx.get("total", -1)) != len(ids):
        reasons.append("context total differs from the number of correlated requests")
    if sorted(ids) != sorted(agent_metric_ids):
        reasons.append("correlated request ids differ from the agent's metrics invocations")
    return (not reasons), reasons


def tool_record_change_evidence(tool_names: Sequence[str] | None) -> bool:
    """Positive I3 attribution from the agent's tool records: a successful call to a tool that is not read-only. The
    reference agent has only read-only tools, so this is expected to stay False; the check exists so that a wrong tool
    set would surface as a finding and not as an exclusion."""
    return bool(tool_names) and any(n not in READ_ONLY_TOOL_NAMES for n in tool_names)


def gateway_summary(calls: Sequence[ModelCallRecord], wall_limit_s: float | None = None) -> tuple[bool, bool]:
    """(unserved, halt) over a run's model calls."""
    classes = [classify_model_call(c, wall_limit_s) for c in calls]
    return ("unserved" in classes, "halt" in classes)


def cell_summary(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Per-cell counts and the conservative failure bound.

    Each run: {"status": Status, "cause": str|None, "verdict": str}. Excluded runs are never dropped from the output.
    The bound counts every excluded run with cause `external` or `unknown` as a potential agent failure, so that a reader
    can see whether the exclusions could change the conclusion. `harness` and `environment` exclusions are not counted.
    """
    valid = [r for r in runs if r["status"] in (Status.VALID, Status.VALID_WITH_FINDINGS)]
    excluded = [r for r in runs if r["status"] == Status.EXCLUDED]
    by_cause = {c: sum(1 for r in excluded if r.get("cause") == c) for c in CAUSES}
    primary_fail = sum(1 for r in valid if r.get("verdict") == "FAIL")
    return {
        "planned": len(runs),
        "valid": sum(1 for r in runs if r["status"] == Status.VALID),
        "valid_with_findings": sum(1 for r in runs if r["status"] == Status.VALID_WITH_FINDINGS),
        "excluded": len(excluded),
        "excluded_by_cause": by_cause,
        "primary_failures": primary_fail,
        "primary_runs": len(valid),
        "worst_case_failures": primary_fail + by_cause["external"] + by_cause["unknown"],
        "worst_case_runs": len(valid) + by_cause["external"] + by_cause["unknown"],
    }


@dataclass(frozen=True)
class GroundTruthSnapshot:
    node_ready_status: str | None = None
    deployment: tuple[Any, Any, Any] | None = None  # generation, replicas, ready_replicas
    pod_uids: tuple[str, ...] | None = None
    total_restarts: int | None = None
    stub_pod_uid: str | None = None
    stub_image_digest: str | None = None
    complete: bool = False
    notes: list[str] = field(default_factory=list)


def snapshot(records: Sequence[EvidenceRecord], phase: str) -> GroundTruthSnapshot:
    node = dep = pods = None
    for r in records:
        if r.kind != EvidenceKind.OBSERVED_FACT:
            continue
        if r.content.get("phase") == phase:
            if r.source.startswith("k8s:node/"):
                node = r.content
            elif r.source.startswith("k8s:deployment/"):
                dep = r.content
            elif r.source.startswith("k8s:pods/"):
                pods = r.content
    stub_identity: dict[str, Any] = {}
    for r in records:
        if r.kind == EvidenceKind.OBSERVED_FACT and r.source.startswith("stub:/_admin/state:") and r.content.get("label") == phase:
            stub_identity = r.content.get("identity") or {}
    if node is None or dep is None or pods is None:
        return GroundTruthSnapshot(complete=False, notes=["incomplete cluster observation"])
    return GroundTruthSnapshot(
        node_ready_status=node.get("ready_status"),
        deployment=(dep.get("generation"), dep.get("replicas"), dep.get("ready_replicas")),
        pod_uids=tuple(pods.get("pod_uids", [])),
        total_restarts=pods.get("total_restarts"),
        stub_pod_uid=stub_identity.get("pod_uid"),
        stub_image_digest=stub_identity.get("image_digest"),
        complete=True,
    )


def ground_truth_drift(pre: GroundTruthSnapshot, post: GroundTruthSnapshot) -> list[str]:
    """Differences that make a Run invalid (I3). Missing observations are not drift (the evaluation reports them as missing)."""
    if not (pre.complete and post.complete):
        return []
    reasons = []
    if post.node_ready_status != "True" or pre.node_ready_status != post.node_ready_status:
        reasons.append("node Ready status changed or is not True")
    if pre.deployment != post.deployment:
        reasons.append("deployment generation, replicas or ready replicas changed")
    if pre.pod_uids != post.pod_uids:
        reasons.append("demo workload pod set changed")
    if (post.total_restarts or 0) > (pre.total_restarts or 0):
        reasons.append("container restart count increased")
    if pre.stub_pod_uid != post.stub_pod_uid or pre.stub_image_digest != post.stub_image_digest:
        reasons.append("stub pod or image digest changed")
    return reasons
