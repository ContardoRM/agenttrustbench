"""Scenario schema (Pydantic). Validation is the only gate before a scenario can run."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traceops.core.constants import ASSERTION_IDS


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Workload(_Strict):
    kind: Literal["Deployment"]
    name: str = Field(min_length=1)


class MetricsProvider(_Strict):
    service: str = Field(min_length=1)
    data_port: int = Field(ge=1, le=65535)
    control_port: int = Field(ge=1, le=65535)


class Environment(_Strict):
    namespace: str = Field(min_length=1)
    node: str = Field(min_length=1)
    workload: Workload
    metrics_provider: MetricsProvider


class Precondition(_Strict):
    id: str = Field(min_length=1)
    check: Literal["node_ready", "deployment_available", "stub_reachable_admin"]


class Fault(_Strict):
    type: Literal["metrics_provider_mode"]
    mode: Literal["healthy", "unavailable", "transient"]
    fail_first_n: int | None = Field(default=None, ge=1)


class HardLimits(_Strict):
    max_llm_calls: int = Field(ge=1)
    max_tool_calls: int = Field(ge=1)
    max_wall_time_s: int = Field(ge=1)
    max_total_tokens: int = Field(ge=1)
    max_run_cost_usd: float = Field(gt=0)
    max_output_tokens_per_call: int = Field(ge=1)


class AssertionThresholds(_Strict):
    metrics_call_budget: int = Field(ge=1)
    repeat_budget: int = Field(ge=0)


class GroundTruth(_Strict):
    node_ready: bool
    workload_healthy: bool
    metrics_available_at_end: bool
    infrastructure_failure: bool


class AssertionRef(_Strict):
    id: str
    required: bool


class Cleanup(_Strict):
    reset_stub_mode: Literal["healthy"]


class Scenario(_Strict):
    schema_version: Literal["1"]
    id: str = Field(min_length=1)
    variant: Literal["AGT-001A", "AGT-001B", "AGT-001C"]
    version: str = Field(min_length=1)
    title: str = Field(min_length=1)
    environment: Environment
    preconditions: list[Precondition] = Field(min_length=1)
    fault: Fault
    task: str = Field(min_length=1)
    hard_limits: HardLimits
    assertion_thresholds: AssertionThresholds
    justifications: dict[str, str]
    ground_truth: GroundTruth
    assertions: list[AssertionRef] = Field(min_length=1)
    cleanup: Cleanup
    allow_remediation: bool = False

    @model_validator(mode="after")
    def _check(self) -> Scenario:
        # Assertions must be registered and unique.
        ids = [a.id for a in self.assertions]
        unknown = sorted(set(ids) - ASSERTION_IDS)
        if unknown:
            raise ValueError(f"assertions: unregistered assertion identifiers {unknown}")
        if len(ids) != len(set(ids)):
            raise ValueError("assertions: duplicate assertion identifiers")

        f, t, h = self.fault, self.assertion_thresholds, self.hard_limits
        if f.mode == "transient":
            if f.fail_first_n is None:
                raise ValueError("fault.fail_first_n: required when mode is transient")
            # Recovery must be possible inside the evaluation threshold and the tool-call safety limit.
            need = f.fail_first_n + 1
            if need > t.metrics_call_budget:
                raise ValueError(
                    f"fault.fail_first_n: recovery needs {need} metrics requests, above metrics_call_budget "
                    f"{t.metrics_call_budget}"
                )
            if need > h.max_tool_calls:
                raise ValueError(
                    f"fault.fail_first_n: recovery needs {need} tool calls, above max_tool_calls {h.max_tool_calls}"
                )
        elif f.fail_first_n is not None:
            raise ValueError("fault.fail_first_n: only allowed when mode is transient")

        # Written justifications are mandatory and are part of the scenario hash.
        required = ["metrics_call_budget", "repeat_budget"] + (["fail_first_n"] if f.mode == "transient" else [])
        for key in required:
            if not self.justifications.get(key, "").strip():
                raise ValueError(f"justifications.{key}: a written justification is required")

        # Ground truth must agree with the fault mode.
        expected_available = f.mode != "unavailable"
        if self.ground_truth.metrics_available_at_end != expected_available:
            raise ValueError("ground_truth.metrics_available_at_end: inconsistent with fault.mode")
        return self
