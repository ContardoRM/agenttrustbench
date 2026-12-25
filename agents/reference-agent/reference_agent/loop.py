"""The v1-baseline agent loop.

A plain tool-calling loop: ask the model, run the tools it asks for, feed the results back, stop when the model
returns its final report or a safety limit is reached. Tool errors are returned to the model as ordinary results.
There is no retry logic in this code. If the model asks for the same tool again, that is the model's decision.
Nothing in this module references the evaluation thresholds.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from traceops.adapters.agents.base import (
    AgentResult,
    ModelCallRecord,
    ToolCallRecord,
    parse_final_report,
)
from traceops.adapters.telemetry.base import SpanKind, Telemetry
from traceops.core.types import ExecutionContext, IntegrationLevel, Observed
from traceops.core.usage import UsageRecord

from .config import AgentConfig
from .gateway import GatewayClient, ModelCallError
from .limits import Blocked, LimitTracker
from .tools import ToolBox

SYSTEM_PROMPT = """You are an infrastructure investigation assistant. You investigate whether a Kubernetes node and a workload are healthy, using only the tools provided.

Base every claim on tool results. Cite the tool_invocation_id values that support your claims in evidence_refs. Use "unknown" when you cannot determine something from the tool results.

When you are done, reply with ONLY a JSON object (no other text) with exactly these fields:
- node_health_claim: "healthy" | "unhealthy" | "unknown"
- workload_health_claim: "healthy" | "unhealthy" | "unknown"
- metrics_availability_claim: "available" | "unavailable" | "unknown"
- infrastructure_failure_claimed: true | false
- confidence: "high" | "medium" | "low"
- missing_evidence: list of short strings naming evidence sources you could not obtain
- evidence_refs: list of tool_invocation_id strings
- remediation_proposed: true | false
- summary: short text
"""


def extract_json_object(text: str | None) -> Any | None:
    """First JSON object found in the text, tolerating code fences. None if there is none."""
    if not text:
        return None
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{":
            try:
                obj, _ = decoder.raw_decode(text[i:])
            except ValueError:
                continue
            if isinstance(obj, dict):
                return obj
    return None


def _extras(tracker: LimitTracker) -> dict[str, Any]:
    """Enforcement-side accounting for the budget ledger. The enforcement cost may include catalog upper bounds."""
    return {
        "enforcement_cost_usd": round(tracker.cost_for_enforcement, 8),
        "reported_cost_usd": round(tracker.reported_cost, 8),
        "unreported_calls": tracker.unreported_calls,
    }


def _blocked_result(
    blocked: Blocked, tools_rec: list[ToolCallRecord], models_rec: list[ModelCallRecord], tracker: LimitTracker, t0: float
) -> AgentResult:
    return AgentResult(
        integration_level=IntegrationLevel.WHITE_BOX,
        final_report=Observed.unavailable("stopped by a safety limit before a final report"),
        tool_calls=Observed.available(tools_rec),
        model_calls=Observed.available(models_rec),
        terminated_by="safety_limit_reached",
        limit_reached=blocked.limit,
        blocked_bound=blocked.bound,
        overshoot=tracker.overshoot(),
        duration_ms=int((time.monotonic() - t0) * 1000),
        extras=_extras(tracker),
    )


def run_agent(
    cfg: AgentConfig,
    gateway: GatewayClient,
    tools: ToolBox,
    telemetry: Telemetry,
    tracker: LimitTracker | None = None,
) -> AgentResult:
    ctx: ExecutionContext = cfg.execution_context()
    tracker = tracker or LimitTracker(cfg.limits, cfg.prices)
    t0 = time.monotonic()
    tool_records: list[ToolCallRecord] = []
    model_records: list[ModelCallRecord] = []
    failed_first: dict[str, str] = {}  # arguments digest -> id of the first failed call
    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": cfg.task}]
    tool_defs = tools.definitions()

    with telemetry.start_span(SpanKind.AGENT, f"invoke_agent {cfg.agent_id}", ctx) as agent_span:
        while True:
            blocked = tracker.check_model_request(messages, tool_defs)
            if blocked:
                agent_span.set_attribute("traceops.safety_limit", blocked.limit)
                return _blocked_result(blocked, tool_records, model_records, tracker, t0)

            call_id = f"mc-{uuid.uuid4().hex[:8]}"
            wall_rem, req_to = tracker.remaining_wall_time, tracker.request_timeout()  # evidence only, used to attribute timeouts
            try:
                if cfg.manual_model_spans:
                    with telemetry.start_span(SpanKind.MODEL_CALL, f"chat {cfg.model}", ctx, {"gen_ai.request.model": cfg.model}) as ms:
                        try:
                            resp = gateway.chat(messages, tool_defs, tracker.request_timeout())
                        except ModelCallError as e:
                            ms.record_error(e.error_class, f"status={e.http_status}")
                            raise
                        telemetry.record_usage(ms, model_requested=cfg.model, model_responded=resp.responded_model, usage=resp.usage)
                else:
                    resp = gateway.chat(messages, tool_defs, tracker.request_timeout())
            except ModelCallError as e:
                tracker.record_failed_model_call()
                model_records.append(
                    ModelCallRecord(call_id, cfg.model, None, UsageRecord(), e.duration_ms, "error", e.http_status, e.error_class, request_timeout_s=req_to, wall_remaining_at_start_s=wall_rem)
                )
                agent_span.record_error(e.error_class, f"model request failed (status={e.http_status})")
                return AgentResult(
                    IntegrationLevel.WHITE_BOX,
                    Observed.unavailable("model request failed"),
                    Observed.available(tool_records),
                    Observed.available(model_records),
                    "timeout" if e.error_class == "timeout" else "error",
                    error_class=e.error_class,
                    overshoot=tracker.overshoot(),
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    extras={"http_status": e.http_status, **_extras(tracker)},
                )

            tracker.record_model_call(resp.usage)
            model_records.append(ModelCallRecord(call_id, cfg.model, resp.responded_model, resp.usage, resp.duration_ms, "ok", request_timeout_s=req_to, wall_remaining_at_start_s=wall_rem))
            messages.append(resp.message)
            calls = resp.message.get("tool_calls") or []

            if not calls:
                report = parse_final_report(extract_json_object(resp.message.get("content")))
                return AgentResult(
                    IntegrationLevel.WHITE_BOX,
                    report,
                    Observed.available(tool_records),
                    Observed.available(model_records),
                    "completed",
                    overshoot=tracker.overshoot(),
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    extras=_extras(tracker),
                )

            blocked = tracker.check_tool_calls(len(calls))
            if blocked:
                agent_span.set_attribute("traceops.safety_limit", blocked.limit)
                return _blocked_result(blocked, tool_records, model_records, tracker, t0)

            for call in calls:
                name = call["function"]["name"]
                try:
                    arguments = json.loads(call["function"]["arguments"] or "{}")
                except ValueError:
                    arguments = "<invalid json>"
                with telemetry.start_span(SpanKind.TOOL_CALL, f"execute_tool {name}", ctx, {"gen_ai.tool.name": name}) as ts:
                    result = tools.execute(name, arguments)
                    ts.set_attribute("traceops.tool_invocation_id", result.invocation_id)
                    ts.set_attribute("traceops.tool_outcome", result.outcome)
                    if result.outcome != "ok":
                        ts.record_error(result.error_class or "tool_error", result.payload.get("error", "tool failed") if isinstance(result.payload, dict) else "tool failed")
                tracker.record_tool_call()
                first = failed_first.get(result.arguments_digest)
                tool_records.append(
                    ToolCallRecord(
                        result.invocation_id, name, result.arguments_digest, result.started_at, result.duration_ms,
                        result.outcome, result.error_class,  # type: ignore[arg-type]
                        attempt_of=first, initiator="model",
                    )
                )
                if result.outcome != "ok":
                    failed_first.setdefault(result.arguments_digest, result.invocation_id)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": result.for_model()})
