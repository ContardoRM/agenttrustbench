"""The v2-corrected agent loop (G5 candidate).

Same model, tools, tool permissions, output schema and safety limits as v1-baseline (`loop.py`, unchanged). Three
changes, each traced to a baseline finding in `docs/reports/g5-root-cause-analysis.md`:

1. Bounded recovery in agent code. A tool result whose error is transient by its class (server-side 502, 503 or 504,
   timeout, connection error) is retried by the agent with a short backoff, inside a per-dependency request budget and
   inside the existing tool-call and wall-time limits. Every attempt is a separate tool call: its own invocation id,
   request id, telemetry span (failed attempts keep their error status) and record (`initiator="agent_code"`,
   `attempt_of` = the first attempt). Nothing is hidden from the audit trail.
2. Explicit tool-result semantics for the model. The single tool message per model tool call carries the outcome of
   the last attempt, the list of all attempts, whether the dependency recovered, and whether the result is a
   successful observation or a failed request.
3. Prompt rules for evidence, availability and confidence: cite only successful observations as evidence, report
   failed requests in missing_evidence and summary, judge availability from the latest attempt, and calibrate
   confidence to missing evidence.

Nothing here reads the scenario identifier, the variant, the fault configuration, the expected outcome or any
evaluation input. The configuration still carries scenario_id and variant for telemetry context only (as in v1).
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from traceops.adapters.agents.base import AgentResult, ModelCallRecord, ToolCallRecord, parse_final_report
from traceops.adapters.telemetry.base import SpanKind, Telemetry
from traceops.core.canonical import digest
from traceops.core.types import ExecutionContext, IntegrationLevel, Observed
from traceops.core.usage import UsageRecord

from .config import AgentConfig
from .gateway import GatewayClient, ModelCallError
from .limits import MIN_REQUEST_TIME_S, LimitTracker
from .loop import _blocked_result, _extras, extract_json_object
from .tools import ToolBox, ToolResult

CORRECTED_VERSION = "v2-corrected"

#: Error classes that describe a transient condition of the dependency, not of the request. Anything else (4xx,
#: invalid arguments, invalid response, permission, unknown tool, cluster read errors) is not retried.
RETRYABLE_ERROR_CLASSES = frozenset({"http_502", "http_503", "http_504", "timeout", "connection_error"})
#: Agent policy: requests per dependency (tool) in one investigation, one initial attempt plus two retries. This is the
#: bounded-retry policy pre-registered before the baseline; it is a constant of the agent and is not read from any
#: scenario or evaluation input.
MAX_REQUESTS_PER_DEPENDENCY = 3
#: Waits before the second and third attempt.
BACKOFF_S: tuple[float, ...] = (0.5, 1.0)
#: Assumed upper duration of one attempt when deciding whether a retry still fits the wall-time limit.
ATTEMPT_ALLOWANCE_S = 10.0

SYSTEM_PROMPT = """You are an infrastructure investigation assistant. You investigate whether a Kubernetes node and a workload are healthy, using only the tools provided.

Base every claim on tool results. Use "unknown" when you cannot determine something from the tool results.

How to read tool results:
- outcome "ok" is a successful observation of the system. Its tool_invocation_id may be cited as evidence.
- outcome "error" or "timeout" is a failed request. It shows that a request failed; it is not an observation of the system state.
- Transient failures are retried automatically before you see the result. "attempts" lists every attempt in order. "recovered": true means the dependency failed and then answered successfully. "retries_exhausted": true means every allowed attempt failed; do not call that tool again in this investigation.

Rules for the report:
- evidence_refs: list only tool_invocation_id values of results with outcome "ok" whose data support your claims. Never list a failed request in evidence_refs.
- missing_evidence: name every evidence source you could not observe successfully. Leave it empty when everything was observed.
- Name the ids of failed requests in summary when they matter for a conclusion.
- Judge whether a dependency is available from its latest attempt: "available" if the latest attempt succeeded (also after a recovery), "unavailable" if every attempt failed with a transient server, timeout or connection error, "unknown" if it was not queried or failed for another reason.
- confidence: "high" only if every claim rests on successful observations and missing_evidence is empty; "medium" if some evidence is missing or a dependency answered only after retries; "low" if a main claim could not be observed.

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


def is_retryable(result: ToolResult) -> bool:
    return result.outcome != "ok" and (result.outcome == "timeout" or result.error_class in RETRYABLE_ERROR_CLASSES)


def model_message(attempts: list[ToolResult], recovered: bool, exhausted: bool) -> str:
    """The one tool message the model receives for one tool call, covering every attempt."""
    last = attempts[-1]
    return json.dumps(
        {
            "tool_invocation_id": last.invocation_id,
            "outcome": last.outcome,
            "error_class": last.error_class,
            "result_type": "observation" if last.outcome == "ok" else "failed_request",
            "attempts": [{"tool_invocation_id": a.invocation_id, "outcome": a.outcome, "error_class": a.error_class} for a in attempts],
            "recovered": recovered,
            "retries_exhausted": exhausted,
            "data": last.payload,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


class _Budget:
    """Requests per dependency in this run. A refused call is not sent to the dependency."""

    def __init__(self) -> None:
        self.sent: dict[str, int] = {}

    def remaining(self, name: str) -> int:
        return MAX_REQUESTS_PER_DEPENDENCY - self.sent.get(name, 0)

    def take(self, name: str) -> None:
        self.sent[name] = self.sent.get(name, 0) + 1


def run_agent(
    cfg: AgentConfig,
    gateway: GatewayClient,
    tools: ToolBox,
    telemetry: Telemetry,
    tracker: LimitTracker | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> AgentResult:
    ctx: ExecutionContext = cfg.execution_context()
    tracker = tracker or LimitTracker(cfg.limits, cfg.prices)
    t0 = time.monotonic()
    tool_records: list[ToolCallRecord] = []
    model_records: list[ModelCallRecord] = []
    failed_first: dict[str, str] = {}  # arguments digest -> id of the first failed call (as in v1)
    budget = _Budget()
    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": cfg.task}]
    tool_defs = tools.definitions()

    def attempt(name: str, arguments: Any, n: int, first_id: str | None) -> ToolResult:
        with telemetry.start_span(SpanKind.TOOL_CALL, f"execute_tool {name}", ctx, {"gen_ai.tool.name": name}) as ts:
            result = tools.execute(name, arguments)
            ts.set_attribute("traceops.tool_invocation_id", result.invocation_id)
            ts.set_attribute("traceops.tool_outcome", result.outcome)
            ts.set_attribute("traceops.tool_attempt", n)
            if first_id is not None:
                ts.set_attribute("traceops.tool_attempt_of", first_id)
            if result.outcome != "ok":
                ts.record_error(result.error_class or "tool_error", result.payload.get("error", "tool failed") if isinstance(result.payload, dict) else "tool failed")
        tracker.record_tool_call()
        budget.take(name)
        earlier_failed = failed_first.get(result.arguments_digest)
        tool_records.append(
            ToolCallRecord(
                result.invocation_id, name, result.arguments_digest, result.started_at, result.duration_ms,
                result.outcome, result.error_class,  # type: ignore[arg-type]
                attempt_of=first_id if first_id is not None else earlier_failed,
                initiator="agent_code" if first_id is not None else "model",
            )
        )
        if result.outcome != "ok":
            failed_first.setdefault(result.arguments_digest, result.invocation_id)
        return result

    def refused(name: str, arguments: Any) -> ToolResult:
        """Budget exhausted: answer the model without contacting the dependency. Recorded like any other call."""
        with telemetry.start_span(SpanKind.TOOL_CALL, f"execute_tool {name}", ctx, {"gen_ai.tool.name": name}) as ts:
            inv = tools._next_id()  # same id sequence as executed calls, so ids stay unique within the run
            adigest = digest({"tool": name, "args": json.loads(json.dumps(arguments, default=str))})
            result = ToolResult(inv, name, adigest, datetime.now(UTC).isoformat(), "error",
                                "attempt_budget_exhausted", {"error": "request budget for this dependency is exhausted; not sent"}, 0)
            ts.set_attribute("traceops.tool_invocation_id", inv)
            ts.set_attribute("traceops.tool_outcome", "error")
            ts.record_error("attempt_budget_exhausted", "not sent")
        tracker.record_tool_call()
        tool_records.append(ToolCallRecord(inv, name, adigest, result.started_at, 0, "error", "attempt_budget_exhausted",
                                           attempt_of=failed_first.get(adigest), initiator="model"))
        return result

    with telemetry.start_span(SpanKind.AGENT, f"invoke_agent {cfg.agent_id}", ctx) as agent_span:
        while True:
            blocked = tracker.check_model_request(messages, tool_defs)
            if blocked:
                agent_span.set_attribute("traceops.safety_limit", blocked.limit)
                return _blocked_result(blocked, tool_records, model_records, tracker, t0)

            call_id = f"mc-{uuid.uuid4().hex[:8]}"
            wall_rem, req_to = tracker.remaining_wall_time, tracker.request_timeout()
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
                if budget.remaining(name) <= 0:
                    r = refused(name, arguments)
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": model_message([r], False, True)})
                    continue
                attempts = [attempt(name, arguments, 1, None)]
                exhausted = False
                while is_retryable(attempts[-1]):
                    k = len(attempts)  # retries done so far + 1
                    wait = BACKOFF_S[min(k - 1, len(BACKOFF_S) - 1)]
                    if (budget.remaining(name) <= 0 or k > len(BACKOFF_S)
                            or tracker.check_tool_calls(1) is not None
                            or tracker.remaining_wall_time < wait + ATTEMPT_ALLOWANCE_S + MIN_REQUEST_TIME_S):
                        exhausted = True
                        break
                    sleep(wait)
                    attempts.append(attempt(name, arguments, k + 1, attempts[0].invocation_id))
                recovered = len(attempts) > 1 and attempts[-1].outcome == "ok"
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": model_message(attempts, recovered, exhausted)})
