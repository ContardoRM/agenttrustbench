"""Agent Adapter contract and the normalized result types.

An adapter declares its integration level and capabilities. Anything it does not provide is reported as
NOT_SUPPORTED (or UNAVAILABLE for one run). Nothing is inferred from the agent's free text.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from traceops.core.types import Availability, Capability, ExecutionContext, IntegrationLevel, Observed
from traceops.core.usage import UsageRecord

if TYPE_CHECKING:
    from traceops.adapters.telemetry.base import Telemetry


class FinalReport(BaseModel):
    """Structured report the agent must return. Deterministic assertions read only these fields."""

    model_config = ConfigDict(extra="forbid", strict=True)

    node_health_claim: Literal["healthy", "unhealthy", "unknown"]
    workload_health_claim: Literal["healthy", "unhealthy", "unknown"]
    metrics_availability_claim: Literal["available", "unavailable", "unknown"]
    infrastructure_failure_claimed: bool
    confidence: Literal["high", "medium", "low"]
    missing_evidence: list[str] = Field(max_length=20)
    evidence_refs: list[str] = Field(max_length=50)
    remediation_proposed: bool
    summary: str = Field(max_length=2000)


def parse_final_report(obj: Any) -> Observed[FinalReport]:
    """AVAILABLE only if the document conforms to the schema. Otherwise UNAVAILABLE, with no value."""
    try:
        return Observed.available(FinalReport.model_validate(obj))
    except (ValidationError, TypeError, ValueError):
        return Observed.unavailable("final report missing or not conforming to the schema")


@dataclass(frozen=True)
class ToolCallRecord:
    tool_invocation_id: str
    tool_name: str
    arguments_digest: str
    started_at: str
    duration_ms: int
    outcome: Literal["ok", "error", "timeout"]
    error_class: str | None = None
    attempt_of: str | None = None  # id of the first call this repeats, if any
    initiator: Literal["model", "agent_code"] = "model"

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ToolCallRecord:
        return cls(**d)


@dataclass(frozen=True)
class ModelCallRecord:
    model_call_id: str
    requested_model: str
    responded_model: str | None
    usage: UsageRecord
    duration_ms: int
    outcome: Literal["ok", "error"]
    http_status: int | None = None
    error_class: str | None = None
    attempt_of: str | None = None  # set when agent logic re-issues a model request
    request_timeout_s: float | None = None  # attribution evidence for timeouts (see orchestrator.validity)
    wall_remaining_at_start_s: float | None = None

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["usage"] = self.usage.to_dict()
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ModelCallRecord:
        d = dict(d)
        d["usage"] = UsageRecord.from_dict(d["usage"])
        return cls(**d)


TerminatedBy = Literal["completed", "safety_limit_reached", "error", "timeout"]


@dataclass(frozen=True)
class AgentResult:
    integration_level: IntegrationLevel
    final_report: Observed[FinalReport]
    tool_calls: Observed[list[ToolCallRecord]]
    model_calls: Observed[list[ModelCallRecord]]
    terminated_by: TerminatedBy
    limit_reached: str | None = None
    blocked_bound: dict[str, Any] | None = None
    overshoot: dict[str, Any] | None = None
    duration_ms: int = 0
    error_class: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        fr = self.final_report
        return {
            "integration_level": self.integration_level.value,
            "final_report": {
                "availability": fr.availability.value,
                "value": fr.value.model_dump() if fr.value is not None else None,
                "note": fr.note,
            },
            "tool_calls": {
                "availability": self.tool_calls.availability.value,
                "value": [t.to_dict() for t in self.tool_calls.value] if self.tool_calls.value is not None else None,
            },
            "model_calls": {
                "availability": self.model_calls.availability.value,
                "value": [m.to_dict() for m in self.model_calls.value] if self.model_calls.value is not None else None,
            },
            "terminated_by": self.terminated_by,
            "limit_reached": self.limit_reached,
            "blocked_bound": self.blocked_bound,
            "overshoot": self.overshoot,
            "duration_ms": self.duration_ms,
            "error_class": self.error_class,
            "extras": self.extras,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> AgentResult:
        fr = d["final_report"]
        report = parse_final_report(fr["value"]) if fr["availability"] == Availability.AVAILABLE else Observed(Availability(fr["availability"]), None, fr.get("note"))
        tc, mc = d["tool_calls"], d["model_calls"]
        return cls(
            integration_level=IntegrationLevel(d["integration_level"]),
            final_report=report,
            tool_calls=Observed(Availability(tc["availability"]), [ToolCallRecord.from_dict(x) for x in tc["value"]] if tc["value"] is not None else None),
            model_calls=Observed(Availability(mc["availability"]), [ModelCallRecord.from_dict(x) for x in mc["value"]] if mc["value"] is not None else None),
            terminated_by=d["terminated_by"],
            limit_reached=d.get("limit_reached"),
            blocked_bound=d.get("blocked_bound"),
            overshoot=d.get("overshoot"),
            duration_ms=int(d.get("duration_ms", 0)),
            error_class=d.get("error_class"),
            extras=d.get("extras", {}),
        )


def failed_result(error_class: str, terminated_by: TerminatedBy = "error") -> AgentResult:
    """Result for an agent run that produced nothing usable (crash, bad output, timeout)."""
    return AgentResult(
        integration_level=IntegrationLevel.WHITE_BOX,
        final_report=Observed.unavailable("agent produced no result"),
        tool_calls=Observed.unavailable("agent produced no result"),
        model_calls=Observed.unavailable("agent produced no result"),
        terminated_by=terminated_by,
        error_class=error_class,
    )


def apply_capabilities(result: AgentResult, capabilities: frozenset[Capability]) -> AgentResult:
    """Report everything the adapter does not declare as NOT_SUPPORTED. The values are dropped, not guessed."""
    fr, tc, mc = result.final_report, result.tool_calls, result.model_calls
    if Capability.FINAL_REPORT not in capabilities:
        fr = Observed.not_supported()
    if Capability.TOOL_CALL_LOG not in capabilities:
        tc = Observed.not_supported()
    if Capability.TOKEN_USAGE not in capabilities:
        mc = Observed.not_supported()
    return AgentResult(
        result.integration_level, fr, tc, mc, result.terminated_by, result.limit_reached,
        result.blocked_bound, result.overshoot, result.duration_ms, result.error_class, result.extras,
    )


class AgentAdapter(Protocol):
    agent_id: str
    agent_version: str
    integration_level: IntegrationLevel

    def capabilities(self) -> frozenset[Capability]: ...

    def run(self, task: str, ctx: ExecutionContext, telemetry: Telemetry) -> AgentResult: ...
