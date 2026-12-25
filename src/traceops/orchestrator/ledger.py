"""Budget ledger kept by the application, independently of any limit configured in the gateway account.

Separate buckets for smoke tests, exploratory runs, the comparative experiment and the reserve.
Costs come from the gateway-reported `usage.cost`. When it is missing, a catalog upper bound is recorded and marked
as a bound: it is used for enforcement only and is never reported as actual cost.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BUCKET_LIMITS_USD: dict[str, float] = {"comparative": 2.00, "smoke": 0.50, "exploratory": 1.00, "reserve": 1.50}
#: Approved overall budget across every bucket. Enforced in addition to the per-bucket limits, so an overshoot in one
#: bucket can never be compensated silently by another.
AGGREGATE_LIMIT_USD: float = 5.00
_EPS = 1e-9


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


class BudgetLedger:
    def __init__(self, path: Path | None = None, limits: dict[str, float] | None = None, reserve_approved: bool = False,
                 aggregate_limit: float = AGGREGATE_LIMIT_USD) -> None:
        self.limits = dict(limits or BUCKET_LIMITS_USD)
        self.aggregate_limit = aggregate_limit
        self.reserve_approved = reserve_approved
        self._path = path
        self.entries: list[dict[str, Any]] = []
        if path is not None and path.exists():
            self.entries = json.loads(path.read_text(encoding="utf-8")).get("entries", [])

    def spent(self, bucket: str) -> float:
        return sum(e["usd"] for e in self.entries if e["bucket"] == bucket)

    def spent_total(self) -> float:
        return sum(e["usd"] for e in self.entries)

    def remaining(self, bucket: str) -> float:
        return self.limits[bucket] - self.spent(bucket)

    def decide(self, bucket: str, run_cost_limit: float, planned_not_started: int = 0, is_replacement: bool = False) -> Decision:
        """May a Run start?

        A planned Run needs `run_cost_limit` of headroom. A replacement Run needs headroom for every planned Run that
        has not started yet plus its own, so planned Runs always take precedence over replacements.
        """
        if bucket not in self.limits:
            return Decision(False, f"unknown bucket {bucket!r}")
        if bucket == "reserve" and not self.reserve_approved:
            return Decision(False, "the reserve bucket needs explicit approval")
        need = run_cost_limit * ((planned_not_started + 1) if is_replacement else 1)
        total_rem = self.aggregate_limit - self.spent_total()
        if total_rem + _EPS < need:
            return Decision(False, f"insufficient aggregate budget: remaining {total_rem:.4f} of {self.aggregate_limit:.2f} USD, needed {need:.4f} USD")
        rem = self.remaining(bucket)
        if rem + _EPS < need:
            kind = "replacement" if is_replacement else "planned"
            return Decision(False, f"insufficient {bucket} budget for a {kind} run: remaining {rem:.4f} USD, needed {need:.4f} USD")
        return Decision(True, "ok")

    def record(self, bucket: str, run_id: str, usd: float, basis: str) -> None:
        """basis: 'gateway_reported' or 'catalog_upper_bound' (enforcement only)."""
        if basis not in ("gateway_reported", "catalog_upper_bound"):
            raise ValueError("unknown basis")
        self.entries.append({"bucket": bucket, "run_id": run_id, "usd": float(usd), "basis": basis})
        self.save()

    def save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"limits": self.limits, "entries": self.entries}, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)
