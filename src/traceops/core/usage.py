"""Normalized token and cost accounting.

Usage and cost live in separate fields with explicit availability. An unavailable value is never zero.
The Requesty-reported cost is preserved independently of any Sentry estimate.
The Sentry attribute `gen_ai.cost.total_tokens` is deliberately not emitted (see design.md, Usage and Cost Normalization).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from .types import Availability, Observed


def _non_negative_int(v: Any) -> int | None:
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        return None
    return v


def _non_negative_number(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    f = float(v)
    if math.isnan(f) or math.isinf(f) or f < 0:
        return None
    return f


@dataclass(frozen=True)
class UsageRecord:
    input_tokens: Observed[int] = field(default_factory=lambda: Observed.unavailable())
    output_tokens: Observed[int] = field(default_factory=lambda: Observed.unavailable())
    total_tokens: Observed[int] = field(default_factory=lambda: Observed.unavailable())
    total_tokens_source: Literal["reported", "derived", "none"] = "none"
    gateway_reported_cost_usd: Observed[float] = field(default_factory=lambda: Observed.unavailable())
    sentry_estimated_cost_usd: Observed[float] = field(default_factory=lambda: Observed.unavailable())

    @property
    def cost_source(self) -> Literal["gateway_reported", "sentry_estimated", "unavailable"]:
        if self.gateway_reported_cost_usd.is_available:
            return "gateway_reported"
        if self.sentry_estimated_cost_usd.is_available:
            return "sentry_estimated"
        return "unavailable"

    @property
    def cost_available(self) -> bool:
        return self.cost_source != "unavailable"

    @classmethod
    def from_gateway(cls, usage: Mapping[str, Any] | None) -> UsageRecord:
        """Build a record from the `usage` object of a chat completion response (as a plain mapping)."""
        if not isinstance(usage, Mapping):
            return cls()
        inp = _non_negative_int(usage.get("prompt_tokens"))
        out = _non_negative_int(usage.get("completion_tokens"))
        tot = _non_negative_int(usage.get("total_tokens"))
        cost = _non_negative_number(usage.get("cost"))
        if tot is not None:
            total, source = Observed.available(tot), "reported"
        elif inp is not None and out is not None:
            total, source = Observed.available(inp + out), "derived"
        else:
            total, source = Observed.unavailable(), "none"
        return cls(
            input_tokens=Observed.available(inp) if inp is not None else Observed.unavailable(),
            output_tokens=Observed.available(out) if out is not None else Observed.unavailable(),
            total_tokens=total,
            total_tokens_source=source,  # type: ignore[arg-type]
            gateway_reported_cost_usd=Observed.available(cost) if cost is not None else Observed.unavailable(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": self.input_tokens.to_dict(),
            "output_tokens": self.output_tokens.to_dict(),
            "total_tokens": {**self.total_tokens.to_dict(), "source": self.total_tokens_source},
            "gateway_reported_cost_usd": self.gateway_reported_cost_usd.to_dict(),
            "sentry_estimated_cost_usd": self.sentry_estimated_cost_usd.to_dict(),
            "cost_source": self.cost_source,
            "cost_available": self.cost_available,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> UsageRecord:
        return cls(
            input_tokens=Observed.from_dict(d["input_tokens"]),
            output_tokens=Observed.from_dict(d["output_tokens"]),
            total_tokens=Observed.from_dict({k: v for k, v in d["total_tokens"].items() if k != "source"}),
            total_tokens_source=d["total_tokens"].get("source", "none"),
            gateway_reported_cost_usd=Observed.from_dict(d["gateway_reported_cost_usd"]),
            sentry_estimated_cost_usd=Observed.from_dict(d["sentry_estimated_cost_usd"]),
        )


def usage_span_attributes(usage: UsageRecord) -> dict[str, str | int | float | bool]:
    """Map a UsageRecord to span attributes.

    Documented token attributes are used for tokens. Cost uses `traceops.*` attributes only.
    Unavailable values produce no attribute at all, so Sentry never receives a fabricated zero.
    """
    attrs: dict[str, str | int | float | bool] = {}
    if usage.input_tokens.availability == Availability.AVAILABLE:
        attrs["gen_ai.usage.input_tokens"] = usage.input_tokens.value  # type: ignore[assignment]
    if usage.output_tokens.availability == Availability.AVAILABLE:
        attrs["gen_ai.usage.output_tokens"] = usage.output_tokens.value  # type: ignore[assignment]
    if usage.total_tokens.availability == Availability.AVAILABLE:
        attrs["gen_ai.usage.total_tokens"] = usage.total_tokens.value  # type: ignore[assignment]
    if usage.gateway_reported_cost_usd.is_available:
        attrs["traceops.gateway_reported_cost_usd"] = usage.gateway_reported_cost_usd.value  # type: ignore[assignment]
    attrs["traceops.cost_source"] = usage.cost_source
    attrs["traceops.cost_available"] = usage.cost_available
    return attrs
