"""Sentry telemetry adapter (Sentry Python SDK 3.x). The only module in TraceOps that imports `sentry_sdk`.

Attribute policy: documented `gen_ai.*` attributes where Sentry defines them, `traceops.*` for everything else.
No `gen_ai.cost.*` attribute is ever set. Prompt and response content capture is off unless explicitly enabled.
Every span, including spans created by the SDK's own OpenAI integration, passes through the Sanitizer in
`before_send_span` before it can leave the process.
"""

from __future__ import annotations

from typing import Any

import sentry_sdk
from sentry_sdk.integrations.openai import OpenAIIntegration

from traceops.core.sanitize import Sanitizer
from traceops.core.types import ExecutionContext

from .base import AttrValue, BaseTelemetry, SpanKind, SpanStatus, _BaseSpan

_KIND_OP = {
    SpanKind.RUN: "traceops.run",
    SpanKind.AGENT: "gen_ai.invoke_agent",
    SpanKind.MODEL_CALL: "gen_ai.chat",
    SpanKind.TOOL_CALL: "gen_ai.execute_tool",
    SpanKind.EVALUATION: "traceops.evaluation",
}
_KIND_OPERATION = {
    SpanKind.AGENT: "invoke_agent",
    SpanKind.MODEL_CALL: "chat",
    SpanKind.TOOL_CALL: "execute_tool",
}


class _SentrySpan(_BaseSpan):
    def __init__(self, span: Any, span_cm: Any, scope_cm: Any | None) -> None:
        super().__init__()
        self._span, self._span_cm, self._scope_cm = span, span_cm, scope_cm

    def set_attribute(self, key: str, value: AttrValue) -> None:
        self._span.set_attribute(key, value)

    def _error(self, error_class: str, message: str) -> None:
        self._span.status = "error"
        self._span.set_attribute("error.type", error_class)
        self._span.set_attribute("sentry.status.message", message[:200])

    def _end(self, status: SpanStatus) -> None:
        if status == "error":
            self._span.status = "error"
        self._span_cm.__exit__(None, None, None)
        if self._scope_cm is not None:
            self._scope_cm.__exit__(None, None, None)


# Attributes the SDK adds on its own that could carry credentials passed on a command line.
_DROP_ATTRIBUTES = frozenset({"process.command_args", "process.command", "process.command_line"})


def make_before_send_span(sanitizer: Sanitizer, observer: Any | None = None):
    """Sanitize the span name and every attribute value of every span before it is sent.

    `observer(op, name, attributes)` is an optional local hook called with the SANITIZED span (used by the smoke test to
    count spans and detect duplicates). It never changes what is sent and its failures are ignored.
    """

    def before_send_span(span: dict[str, Any], _hint: Any) -> dict[str, Any]:
        try:
            if isinstance(span.get("name"), str):
                span["name"] = sanitizer.sanitize_str(span["name"])
            attrs = span.get("attributes") or {}
            span["attributes"] = {k: sanitizer.sanitize(v) for k, v in attrs.items() if k not in _DROP_ATTRIBUTES}
        except Exception:  # never let sanitizer problems leak the original: drop attributes instead
            span["attributes"] = {}
        if observer is not None:
            try:
                a = span.get("attributes") or {}
                observer(a.get("sentry.op") or span.get("op"), span.get("name"), dict(a))
            except Exception:
                pass
        return span

    return before_send_span


class SentryTelemetry(BaseTelemetry):
    name = "sentry"

    def __init__(
        self,
        dsn: str,
        *,
        traces_sample_rate: float = 1.0,
        capture_content: bool = False,
        auto_openai: bool = True,
        transport: Any | None = None,
        sanitizer: Sanitizer | None = None,
        server_name: str = "traceops-host",
        environment: str = "traceops-lab",
        shutdown_timeout: float = 5.0,
        span_observer: Any | None = None,
    ) -> None:
        self.sanitizer = sanitizer or Sanitizer()
        self.auto_openai = auto_openai
        sentry_sdk.init(
            dsn=dsn,
            traces_sample_rate=traces_sample_rate,
            server_name=server_name,  # replaces the real host name in server.address
            environment=environment,
            default_integrations=False,  # no argv, modules or HTTP-client integrations that add extra attributes
            auto_enabling_integrations=False,
            integrations=[OpenAIIntegration()] if auto_openai else [],
            data_collection={"gen_ai": {"inputs": capture_content, "outputs": capture_content}},
            before_send_span=make_before_send_span(self.sanitizer, span_observer),
            transport=transport,
            shutdown_timeout=shutdown_timeout,
        )

    def _open(self, kind: SpanKind, name: str, attributes: dict[str, AttrValue], ctx: ExecutionContext) -> _SentrySpan:
        attrs: dict[str, Any] = dict(attributes)
        attrs["sentry.op"] = _KIND_OP[kind]
        if kind in _KIND_OPERATION:
            attrs["gen_ai.operation.name"] = _KIND_OPERATION[kind]
            attrs["gen_ai.agent.name"] = ctx.agent_id
        scope_cm = None
        if kind == SpanKind.RUN:
            # TELEMETRY-FINDING-001: with sentry-sdk 3.0.2 every root span of a process inherits the trace id of the
            # scope's propagation context, so sequential runs shared one trace. Each run now gets its own isolation
            # scope with a fresh propagation context: one trace per run, nothing carried over to the next run, and
            # the previous context restored when the run span ends.
            scope_cm = sentry_sdk.isolation_scope()
            scope_cm.__enter__()
            sentry_sdk.new_trace()
        elif kind == SpanKind.AGENT:
            # Scope attributes also reach spans created by SDK integrations (for example automatic OpenAI spans).
            scope_cm = sentry_sdk.new_scope()
            scope = scope_cm.__enter__()
            for k in ("gen_ai.conversation.id", "gen_ai.agent.name", "traceops.run_id", "traceops.variant", "traceops.agent_version", "traceops.experiment_id"):
                if k in attrs:
                    scope.set_attribute(k, attrs[k])
        span_cm = sentry_sdk.start_span(name=name, attributes=attrs)
        span = span_cm.__enter__()
        return _SentrySpan(span, span_cm, scope_cm)

    def current_trace_id(self) -> str | None:
        tp = sentry_sdk.get_traceparent()
        return tp.split("-")[0] if tp else None

    def trace_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        tp, bg = sentry_sdk.get_traceparent(), sentry_sdk.get_baggage()
        if tp:
            headers["sentry-trace"] = tp
        if bg:
            headers["baggage"] = bg
        return headers

    def continue_from(self, headers: dict[str, str]) -> None:
        """Make later spans in this process children of the parent trace (agent subprocess)."""
        if headers:
            sentry_sdk.continue_trace(headers)

    def close(self) -> None:
        """Stop exporting from this process. The OpenAI integration patches the SDK globally and creates spans even
        without an open parent, so later model calls would still be exported. Closing the client is not enough with
        sentry-sdk 3.0.2 (verified offline): the client is replaced by one without a DSN, which sends nothing."""
        sentry_sdk.get_client().close(timeout=5.0)
        sentry_sdk.init(dsn=None, default_integrations=False, auto_enabling_integrations=False, integrations=[])

    def flush(self, timeout_s: float) -> bool:
        sentry_sdk.flush(timeout=timeout_s)
        transport = sentry_sdk.get_client().transport
        return bool(transport.is_healthy()) if transport is not None else True
