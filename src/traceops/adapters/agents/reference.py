"""Adapter for the reference agent (WHITE_BOX: the agent is instrumented and returns its tool log and usage)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from traceops.adapters.telemetry.base import Telemetry
from traceops.core.types import Capability, ExecutionContext, IntegrationLevel
from traceops.orchestrator.launcher import AgentRunner

from .base import AgentResult, apply_capabilities

REFERENCE_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        Capability.FINAL_REPORT,
        Capability.TOOL_CALL_LOG,
        Capability.TOKEN_USAGE,
        Capability.REQUEST_COST,
        Capability.MODEL_IDENTITY,
        Capability.TRACE_CONTEXT,
        Capability.EXECUTION_LIMITS,
    }
)


class ReferenceAgentAdapter:
    agent_id = "traceops-reference-agent"
    integration_level = IntegrationLevel.WHITE_BOX

    def __init__(self, runner: AgentRunner, config_factory: Callable[[str, ExecutionContext], dict[str, Any]], agent_version: str = "v1-baseline") -> None:
        self._runner = runner
        self._config_factory = config_factory
        self.agent_version = agent_version

    def capabilities(self) -> frozenset[Capability]:
        return REFERENCE_CAPABILITIES

    def run(self, task: str, ctx: ExecutionContext, telemetry: Telemetry) -> AgentResult:
        # The agent process owns its own telemetry. The context travels in the configuration.
        outcome = self._runner.run(self._config_factory(task, ctx))
        return apply_capabilities(outcome.result, self.capabilities())
