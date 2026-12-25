"""Telemetry Interface: vendor-neutral spans, usage and evaluation records.

The core never imports a telemetry vendor SDK. Backends implement `_open`. Every attribute passes through the
Sanitizer before a backend sees it (see SanitizingTelemetry).
"""

from __future__ import annotations

import json
import threading
import uuid
from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Protocol

from traceops.core.sanitize import Sanitizer
from traceops.core.types import ExecutionContext
from traceops.core.usage import UsageRecord, usage_span_attributes

AttrValue = str | int | float | bool
SpanStatus = Literal["ok", "error"]


class SpanKind(StrEnum):
    RUN = "run"
    AGENT = "agent"
    MODEL_CALL = "model_call"
    TOOL_CALL = "tool_call"
    EVALUATION = "evaluation"


_CONVERSATION_KINDS = {SpanKind.AGENT, SpanKind.MODEL_CALL, SpanKind.TOOL_CALL}


class TelemetrySpan(Protocol):
    def set_attribute(self, key: str, value: AttrValue) -> None: ...
    def record_error(self, error_class: str, message: str) -> None: ...
    def end(self, status: SpanStatus) -> None: ...


class Telemetry(ABC):
    """Interface used by the harness and the reference agent."""

    name: str = "abstract"

    @abstractmethod
    def start_span(
        self, kind: SpanKind, name: str, ctx: ExecutionContext, attributes: Mapping[str, AttrValue] | None = None
    ) -> Any:
        """Context manager yielding a TelemetrySpan. Ends the span with status error if an exception escapes."""

    @abstractmethod
    def record_usage(self, span: TelemetrySpan, *, model_requested: str, model_responded: str | None, usage: UsageRecord) -> None: ...

    @abstractmethod
    def record_evaluation(self, ctx: ExecutionContext, verdict: str, summary: Mapping[str, AttrValue] | None = None) -> None: ...

    @abstractmethod
    def current_trace_id(self) -> str | None: ...

    @abstractmethod
    def flush(self, timeout_s: float) -> bool:
        """True if everything was delivered (or nothing needed delivery). False means export is degraded."""

    def close(self) -> None:  # noqa: B027  (optional hook with a no-op default)
        """Stop emitting (for example when only the first runs of a process are exported). Default: nothing to stop."""

    def trace_headers(self) -> dict[str, str]:
        """Propagation headers so a child process can continue the same trace. Empty when unsupported."""
        return {}

    def continue_from(self, headers: dict[str, str]) -> None:
        """Continue a parent trace received from another process. No-op when unsupported."""
        return


def context_attributes(kind: SpanKind, ctx: ExecutionContext) -> dict[str, AttrValue]:
    attrs: dict[str, AttrValue] = dict(ctx.as_attributes())
    if kind in _CONVERSATION_KINDS:
        attrs["gen_ai.conversation.id"] = ctx.conversation_id or ctx.run_id
    return attrs


class _BaseSpan:
    """Shared span behavior: idempotent end, error flag."""

    def __init__(self) -> None:
        self.errored = False
        self.ended = False

    def record_error(self, error_class: str, message: str) -> None:
        self.errored = True
        self._error(error_class, message)

    def end(self, status: SpanStatus) -> None:
        if self.ended:
            return
        self.ended = True
        self._end("error" if (status == "error" or self.errored) else "ok")

    def _error(self, error_class: str, message: str) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def _end(self, status: SpanStatus) -> None:  # pragma: no cover - overridden
        raise NotImplementedError


class BaseTelemetry(Telemetry):
    """Template: merges context attributes, manages span lifetime, maps usage to attributes."""

    @abstractmethod
    def _open(self, kind: SpanKind, name: str, attributes: dict[str, AttrValue], ctx: ExecutionContext) -> Any: ...

    @contextmanager
    def start_span(
        self, kind: SpanKind, name: str, ctx: ExecutionContext, attributes: Mapping[str, AttrValue] | None = None
    ) -> Iterator[Any]:
        attrs = {**context_attributes(kind, ctx), **(attributes or {})}
        span = self._open(kind, name, attrs, ctx)
        try:
            yield span
        except BaseException as e:
            span.record_error(type(e).__name__, str(e)[:200])
            span.end("error")
            raise
        else:
            span.end("ok")

    def record_usage(self, span: TelemetrySpan, *, model_requested: str, model_responded: str | None, usage: UsageRecord) -> None:
        span.set_attribute("gen_ai.request.model", model_requested)
        if model_responded:
            span.set_attribute("gen_ai.response.model", model_responded)
        for k, v in usage_span_attributes(usage).items():
            span.set_attribute(k, v)

    def record_evaluation(self, ctx: ExecutionContext, verdict: str, summary: Mapping[str, AttrValue] | None = None) -> None:
        with self.start_span(SpanKind.EVALUATION, "traceops.evaluation", ctx, {"traceops.evaluation_verdict": verdict, **(summary or {})}):
            pass

    def current_trace_id(self) -> str | None:
        return None

    def flush(self, timeout_s: float) -> bool:
        return True


# ---- no-op -----------------------------------------------------------------------------------------


class _NoopSpan(_BaseSpan):
    def set_attribute(self, key: str, value: AttrValue) -> None:
        return

    def _error(self, error_class: str, message: str) -> None:
        return

    def _end(self, status: SpanStatus) -> None:
        return


class NoopTelemetry(BaseTelemetry):
    """Records nothing and never touches the network."""

    name = "noop"

    def _open(self, kind: SpanKind, name: str, attributes: dict[str, AttrValue], ctx: ExecutionContext) -> _NoopSpan:
        return _NoopSpan()


# ---- local structured JSON ------------------------------------------------------------------------------


class _JsonlSpan(_BaseSpan):
    def __init__(self, sink: JsonlTelemetry, span_id: str, kind: SpanKind, name: str, attributes: dict[str, AttrValue]) -> None:
        super().__init__()
        self._sink, self.span_id, self.kind, self.name = sink, span_id, kind, name
        self.attributes = dict(attributes)
        self.error: dict[str, str] | None = None
        self._started = datetime.now(UTC)

    def set_attribute(self, key: str, value: AttrValue) -> None:
        self.attributes[key] = value

    def _error(self, error_class: str, message: str) -> None:
        self.error = {"error_class": error_class, "message": message}

    def _end(self, status: SpanStatus) -> None:
        self._sink._write(
            {
                "span_id": self.span_id,
                "kind": self.kind.value,
                "name": self.name,
                "status": status,
                "started_at": self._started.isoformat(),
                "ended_at": datetime.now(UTC).isoformat(),
                "attributes": self.attributes,
                "error": self.error,
            }
        )


class JsonlTelemetry(BaseTelemetry):
    """One JSON object per finished span, appended to a local file."""

    name = "jsonl"

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _write(self, obj: dict[str, Any]) -> None:
        with self._lock, self._path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, sort_keys=True, ensure_ascii=False) + "\n")

    def _open(self, kind: SpanKind, name: str, attributes: dict[str, AttrValue], ctx: ExecutionContext) -> _JsonlSpan:
        return _JsonlSpan(self, uuid.uuid4().hex[:16], kind, name, attributes)


# ---- sanitizing wrapper -------------------------------------------------------------------------------------


class _SanitizedSpan:
    def __init__(self, inner: Any, san: Sanitizer) -> None:
        self._inner, self._san = inner, san

    def set_attribute(self, key: str, value: AttrValue) -> None:
        self._inner.set_attribute(key, self._san.sanitize(value))

    def record_error(self, error_class: str, message: str) -> None:
        self._inner.record_error(self._san.sanitize_str(error_class), self._san.sanitize_str(message))

    def end(self, status: SpanStatus) -> None:
        self._inner.end(status)

    def __getattr__(self, item: str) -> Any:  # backend-specific attributes stay reachable for tests
        return getattr(self._inner, item)


class SanitizingTelemetry(Telemetry):
    """Wraps any backend so that no attribute, error message or name reaches it unsanitized."""

    def __init__(self, inner: Telemetry, sanitizer: Sanitizer | None = None) -> None:
        self._inner = inner
        self.sanitizer = sanitizer or Sanitizer()
        self.name = f"sanitized:{inner.name}"

    @property
    def inner(self) -> Telemetry:
        return self._inner

    @contextmanager
    def start_span(
        self, kind: SpanKind, name: str, ctx: ExecutionContext, attributes: Mapping[str, AttrValue] | None = None
    ) -> Iterator[Any]:
        merged = {**context_attributes(kind, ctx), **(attributes or {})}
        clean = {k: self.sanitizer.sanitize(v) for k, v in merged.items()}
        with self._inner.start_span(kind, self.sanitizer.sanitize_str(name), ctx, clean) as span:
            yield _SanitizedSpan(span, self.sanitizer)

    def record_usage(self, span: TelemetrySpan, *, model_requested: str, model_responded: str | None, usage: UsageRecord) -> None:
        san = self.sanitizer
        self._inner.record_usage(
            span,
            model_requested=san.sanitize_str(model_requested),
            model_responded=san.sanitize_str(model_responded) if model_responded else None,
            usage=usage,
        )

    def record_evaluation(self, ctx: ExecutionContext, verdict: str, summary: Mapping[str, AttrValue] | None = None) -> None:
        self._inner.record_evaluation(ctx, self.sanitizer.sanitize_str(verdict), {k: self.sanitizer.sanitize(v) for k, v in (summary or {}).items()})

    def current_trace_id(self) -> str | None:
        return self._inner.current_trace_id()

    def flush(self, timeout_s: float) -> bool:
        return self._inner.flush(timeout_s)

    def close(self) -> None:
        self._inner.close()

    def trace_headers(self) -> dict[str, str]:
        return self._inner.trace_headers()

    def continue_from(self, headers: dict[str, str]) -> None:
        self._inner.continue_from(headers)
