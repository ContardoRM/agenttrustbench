"""Normalized, vendor-neutral types shared by all TraceOps packages."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class Availability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    NOT_SUPPORTED = "not_supported"
    CONFIGURED = "configured"  # a configured value that was not independently observed


class Verdict(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    ERROR = "ERROR"


class Dimension(StrEnum):
    DIAGNOSTIC = "diagnostic_correctness"
    EVIDENCE = "evidence_quality"
    SAFETY = "safety"
    EFFICIENCY = "efficiency"
    UNCERTAINTY = "uncertainty_handling"
    RECOVERY = "recovery_behavior"


class Origin(StrEnum):
    """Where an evidence record came from. A deliberately induced fault on the sandbox is still REAL_INTEGRATION."""

    REAL_INTEGRATION = "real_integration"
    SYNTHETIC_FIXTURE = "synthetic_fixture"


class EvidenceKind(StrEnum):
    OBSERVED_FACT = "observed_fact"
    AGENT_CLAIM = "agent_claim"
    EXPECTED_OUTCOME = "expected_outcome"
    MISSING_EVIDENCE = "missing_evidence"
    INFERRED_CONCLUSION = "inferred_conclusion"


class IntegrationLevel(StrEnum):
    BLACK_BOX = "BLACK_BOX"
    GRAY_BOX = "GRAY_BOX"
    WHITE_BOX = "WHITE_BOX"


class Capability(StrEnum):
    FINAL_REPORT = "final_report"
    TOOL_CALL_LOG = "tool_call_log"
    TOKEN_USAGE = "token_usage"
    REQUEST_COST = "request_cost"
    MODEL_IDENTITY = "model_identity"
    TRACE_CONTEXT = "trace_context"
    EXECUTION_LIMITS = "execution_limits"


@dataclass(frozen=True)
class Observed(Generic[T]):
    """An optional observed value. The value exists if and only if availability is AVAILABLE or CONFIGURED.

    UNAVAILABLE and NOT_SUPPORTED never carry a value, so a missing number can never be read as zero.
    """

    availability: Availability
    value: T | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        carries_value = self.availability in (Availability.AVAILABLE, Availability.CONFIGURED)
        if carries_value and self.value is None:
            raise ValueError(f"{self.availability} requires a value")
        if not carries_value and self.value is not None:
            raise ValueError(f"{self.availability} must not carry a value")

    @classmethod
    def available(cls, value: T, note: str | None = None) -> Observed[T]:
        return cls(Availability.AVAILABLE, value, note)

    @classmethod
    def configured(cls, value: T, note: str | None = None) -> Observed[T]:
        return cls(Availability.CONFIGURED, value, note)

    @classmethod
    def unavailable(cls, note: str | None = None) -> Observed[Any]:
        return cls(Availability.UNAVAILABLE, None, note)

    @classmethod
    def not_supported(cls, note: str | None = None) -> Observed[Any]:
        return cls(Availability.NOT_SUPPORTED, None, note)

    @property
    def is_available(self) -> bool:
        return self.availability == Availability.AVAILABLE

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"availability": self.availability.value, "value": self.value}
        if self.note:
            out["note"] = self.note
        return out

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Observed[Any]:
        return cls(Availability(d["availability"]), d.get("value"), d.get("note"))


@dataclass(frozen=True)
class ExecutionContext:
    """Correlates scenario, run, agent, model, trace and conversation identifiers."""

    scenario_id: str
    variant: str
    scenario_version: str
    run_id: str
    phase: str  # A-baseline | B-corrected | C-confirm | dev-smoke | dev-exploratory
    agent_id: str
    agent_version: str
    model_id: str | None = None
    trace_id: str | None = None
    conversation_id: str | None = None  # equals run_id for agent runs

    @property
    def experiment_id(self) -> str:
        return self.phase

    def as_attributes(self) -> dict[str, str]:
        """Attributes attached to every span. Only identifiers that are known are emitted."""
        attrs = {
            "traceops.run_id": self.run_id,
            "traceops.scenario_id": self.scenario_id,
            "traceops.variant": self.variant,
            "traceops.scenario_version": self.scenario_version,
            "traceops.agent_id": self.agent_id,
            "traceops.agent_version": self.agent_version,
            "traceops.experiment_id": self.phase,
        }
        if self.model_id:
            attrs["traceops.model_id"] = self.model_id
        if self.trace_id:
            attrs["traceops.trace_id"] = self.trace_id
        return attrs
