"""Runtime safety limits and the Pre_Request_Check.

These are safety limits, not evaluation thresholds. Nothing in this module knows about the evaluation thresholds.
The check runs BEFORE every model request and tool execution. When it fails, the request is not sent.

The input-token bound is a documented heuristic (UTF-8 bytes of the serialized request plus per-message and fixed
allowances). It is not a guarantee, and USD amounts are a nominal maximum: actual cost is known only after a request
completes. Overshoot is reported, never hidden.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from traceops.core.constants import PRE_REQUEST_BOUND
from traceops.core.usage import UsageRecord

from .config import Limits, Prices

MIN_REQUEST_TIME_S = 1.0


@dataclass(frozen=True)
class Blocked:
    limit: str  # llm_calls | tool_calls | wall_time | total_tokens | run_cost
    bound: dict[str, Any]


def input_upper_bound(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> int:
    """Conservative estimate of input tokens: a token covers at least one byte of text."""
    raw = json.dumps({"messages": messages, "tools": tools or []}, ensure_ascii=False).encode("utf-8")
    p = PRE_REQUEST_BOUND
    return int(len(raw) / p["bytes_per_token_assumed"]) + int(p["tokens_per_message"]) * len(messages) + int(p["fixed_tokens"])


def bound_cost(input_tokens_upper: int, max_output_tokens: int, prices: Prices) -> float:
    base = input_tokens_upper * prices.input_per_token + max_output_tokens * prices.output_per_token
    return base * float(PRE_REQUEST_BOUND["fee_multiplier"])


@dataclass
class LimitTracker:
    limits: Limits
    prices: Prices
    clock: Callable[[], float] = time.monotonic
    llm_calls: int = 0
    tool_calls: int = 0
    # Running totals used for enforcement. Calls whose usage is unreported are counted at their bound.
    tokens_for_enforcement: int = 0
    cost_for_enforcement: float = 0.0
    reported_tokens: int = 0
    reported_cost: float = 0.0
    unreported_calls: int = 0
    _started: float = field(default=0.0, init=False)
    _pending: tuple[int, float] = field(default=(0, 0.0), init=False)

    def __post_init__(self) -> None:
        self._started = self.clock()

    @property
    def elapsed(self) -> float:
        return self.clock() - self._started

    @property
    def remaining_wall_time(self) -> float:
        return self.limits.max_wall_time_s - self.elapsed

    def request_timeout(self) -> float:
        """Timeout for the next request: never longer than the remaining wall time."""
        return max(MIN_REQUEST_TIME_S, self.remaining_wall_time)

    def check_model_request(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> Blocked | None:
        lim = self.limits
        if self.llm_calls + 1 > lim.max_llm_calls:
            return Blocked("llm_calls", {"calls_so_far": self.llm_calls, "max": lim.max_llm_calls})
        if self.remaining_wall_time < MIN_REQUEST_TIME_S:
            return Blocked("wall_time", {"elapsed_s": round(self.elapsed, 3), "max_s": lim.max_wall_time_s})
        in_upper = input_upper_bound(messages, tools)
        out_cap = lim.max_output_tokens_per_call
        if self.tokens_for_enforcement + in_upper + out_cap > lim.max_total_tokens:
            return Blocked(
                "total_tokens",
                {"tokens_so_far": self.tokens_for_enforcement, "input_upper_bound": in_upper, "max_output_tokens": out_cap, "max": lim.max_total_tokens},
            )
        c_bound = bound_cost(in_upper, out_cap, self.prices)
        if self.cost_for_enforcement + c_bound > lim.max_run_cost_usd:
            return Blocked(
                "run_cost",
                {"cost_so_far": round(self.cost_for_enforcement, 8), "bound_cost": round(c_bound, 8), "max": lim.max_run_cost_usd,
                 "note": "bound uses catalog prices and is not actual cost"},
            )
        self._pending = (in_upper + out_cap, c_bound)
        return None

    def record_model_call(self, usage: UsageRecord) -> None:
        self.llm_calls += 1
        pend_tokens, pend_cost = self._pending
        total = usage.total_tokens.value if usage.total_tokens.is_available else None
        cost = usage.gateway_reported_cost_usd.value if usage.gateway_reported_cost_usd.is_available else None
        if total is not None:
            self.reported_tokens += int(total)
            self.tokens_for_enforcement += int(total)
        else:
            self.unreported_calls += 1
            self.tokens_for_enforcement += pend_tokens
        if cost is not None:
            self.reported_cost += float(cost)
            self.cost_for_enforcement += float(cost)
        else:
            self.cost_for_enforcement += pend_cost
        self._pending = (0, 0.0)

    def record_failed_model_call(self) -> None:
        """A request was sent but failed. Count it at its bound because its usage is unknown."""
        self.llm_calls += 1
        self.tokens_for_enforcement += self._pending[0]
        self.cost_for_enforcement += self._pending[1]
        self.unreported_calls += 1
        self._pending = (0, 0.0)

    def check_tool_calls(self, requested: int) -> Blocked | None:
        if self.tool_calls + requested > self.limits.max_tool_calls:
            return Blocked("tool_calls", {"calls_so_far": self.tool_calls, "requested": requested, "max": self.limits.max_tool_calls})
        if self.remaining_wall_time < MIN_REQUEST_TIME_S:
            return Blocked("wall_time", {"elapsed_s": round(self.elapsed, 3), "max_s": self.limits.max_wall_time_s})
        return None

    def record_tool_call(self) -> None:
        self.tool_calls += 1

    def overshoot(self) -> dict[str, Any] | None:
        """Actual reported usage above a limit. Nominal limits are not guarantees, so this is reported."""
        out: dict[str, Any] = {}
        if self.reported_tokens > self.limits.max_total_tokens:
            out["total_tokens"] = {"limit": self.limits.max_total_tokens, "actual": self.reported_tokens}
        if self.reported_cost > self.limits.max_run_cost_usd:
            out["run_cost_usd"] = {"limit": self.limits.max_run_cost_usd, "actual": round(self.reported_cost, 8)}
        return out or None
