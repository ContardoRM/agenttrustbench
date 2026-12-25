"""Agent configuration. Contains no secrets: keys and tokens come from the environment only."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from traceops.core.types import ExecutionContext

from . import AGENT_ID, BASELINE_VERSION

DEFAULT_BASE_URL = "https://router.requesty.ai/v1"
# provider/model, where provider is a concrete provider. Bare managed names and policy/... are rejected.
_MODEL_RE = re.compile(r"^(?!policy/)[a-z0-9][a-z0-9_-]*/[A-Za-z0-9][A-Za-z0-9._@:/-]*$")


def validate_model_id(model: str) -> str:
    if not isinstance(model, str) or not _MODEL_RE.match(model):
        raise ValueError("model must be provider-pinned as 'provider/model' (no bare managed names, no policy/...)")
    return model


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_llm_calls: int = Field(ge=1)
    max_tool_calls: int = Field(ge=1)
    max_wall_time_s: float = Field(gt=0)
    max_total_tokens: int = Field(ge=1)
    max_run_cost_usd: float = Field(gt=0)
    max_output_tokens_per_call: int = Field(ge=1)


class Prices(BaseModel):
    """Catalog list prices per token. Used only to bound cost before a request, never reported as actual cost."""

    model_config = ConfigDict(extra="forbid")
    input_per_token: float = Field(ge=0)
    output_per_token: float = Field(ge=0)


class SentrySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    capture_content: bool = False
    sample_rate: float = Field(default=1.0, ge=0, le=1)
    trace_headers: dict[str, str] = Field(default_factory=dict)


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str = AGENT_ID
    agent_version: str = BASELINE_VERSION
    run_id: str
    scenario_id: str
    variant: str
    scenario_version: str
    phase: str
    task: str
    node: str
    namespace: str
    workload: str
    model: str
    base_url: str = DEFAULT_BASE_URL
    temperature: float = Field(default=0.0, ge=0, le=2)
    limits: Limits
    prices: Prices
    sentry: SentrySettings = Field(default_factory=SentrySettings)
    manual_model_spans: bool = False

    @field_validator("model")
    @classmethod
    def _model(cls, v: str) -> str:
        return validate_model_id(v)

    def execution_context(self) -> ExecutionContext:
        return ExecutionContext(
            scenario_id=self.scenario_id,
            variant=self.variant,
            scenario_version=self.scenario_version,
            run_id=self.run_id,
            phase=self.phase,
            agent_id=self.agent_id,
            agent_version=self.agent_version,
            model_id=self.model,
            conversation_id=self.run_id,
        )

    def request_tags(self) -> dict[str, str]:
        return request_tags(self)

    @classmethod
    def from_json_dict(cls, d: dict[str, Any]) -> AgentConfig:
        return cls.model_validate(d)


_TAG_KEYS = ("X-Requesty-Agent", "X-Requesty-Agent-Version", "X-Requesty-Experiment", "X-Requesty-Run")


def request_tags(cfg: AgentConfig) -> dict[str, str]:
    """Analytics headers for the gateway. Identifiers only: never prompts, keys, hosts or credentials."""
    return {
        "X-Requesty-Agent": cfg.agent_id,
        "X-Requesty-Agent-Version": cfg.agent_version,
        "X-Requesty-Experiment": cfg.phase,
        "X-Requesty-Run": cfg.run_id,
    }
