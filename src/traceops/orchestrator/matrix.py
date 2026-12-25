"""Experiment matrix: 3 variants x 2 agent versions x 5 repetitions = 30 planned executions.

Randomization is a seeded shuffle within each Phase. Experiment A (baseline) is executed and preserved before the
corrected version exists, so A and B are never interleaved and the report says so.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

VARIANTS: tuple[str, ...] = ("AGT-001A", "AGT-001B", "AGT-001C")
VERSIONS: tuple[str, ...] = ("v1-baseline", "v2-corrected")
PHASE_OF_VERSION = {"v1-baseline": "A-baseline", "v2-corrected": "B-corrected"}
REPETITIONS = 5


@dataclass(frozen=True)
class PlannedRun:
    phase: str
    variant: str
    version: str
    repetition: int  # 1-based


def phase_plan(version: str, repetitions: int = REPETITIONS, variants: Sequence[str] = VARIANTS) -> list[PlannedRun]:
    phase = PHASE_OF_VERSION[version]
    return [PlannedRun(phase, v, version, r) for v in variants for r in range(1, repetitions + 1)]


def full_matrix(repetitions: int = REPETITIONS) -> list[PlannedRun]:
    return [p for version in VERSIONS for p in phase_plan(version, repetitions)]


def shuffled(plan: Sequence[PlannedRun], seed: int) -> list[PlannedRun]:
    """Deterministic permutation of one Phase's plan. Each Phase uses its own seed."""
    items = list(plan)
    random.Random(seed).shuffle(items)
    return items


@dataclass(frozen=True)
class RunSummary:
    variant: str
    version: str
    status: str  # valid | invalid | not_started
    is_replacement: bool = False


@dataclass(frozen=True)
class IncompleteCell:
    variant: str
    version: str
    planned: int
    valid: int
    invalid: int
    replacements: int
    missing: int


def incomplete_cells(
    summaries: Iterable[RunSummary], repetitions: int = REPETITIONS, variants: Sequence[str] = VARIANTS, versions: Sequence[str] = VERSIONS,
    cells: Sequence[tuple[str, str]] | None = None,
) -> list[IncompleteCell]:
    """Cells with fewer valid runs than planned. The planned count is never reduced and agent failures never count as missing."""
    by: dict[tuple[str, str], Counter[str]] = {}
    repl: Counter[tuple[str, str]] = Counter()
    for s in summaries:
        by.setdefault((s.variant, s.version), Counter())[s.status] += 1
        if s.is_replacement:
            repl[(s.variant, s.version)] += 1
    out = []
    for key in cells or [(v, ver) for ver in versions for v in variants]:
        c = by.get(key, Counter())
        missing = max(0, repetitions - c["valid"])
        if missing:
            out.append(IncompleteCell(key[0], key[1], repetitions, c["valid"], c["invalid"], repl[key], missing))
    return out
