"""Experiment manifest, Phase execution and the baseline-first refusal.

A Phase runs sequentially. The manifest records what was planned and what actually ran, in order, together with the
frozen contract, the scenario hashes, the decision-log hash and the settings, so that two Phases can be checked for
comparability. Nothing is deleted: excluded runs, runs with findings and runs that did not start are all listed.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from .matrix import PHASE_OF_VERSION, VARIANTS, PlannedRun, RunSummary, incomplete_cells
from .run import RunOrchestrator, RunRecord, RunSettings
from .validity import Status, cell_summary

MANIFEST_SCHEMA = "traceops-manifest/1"
#: Approved: at most two replacement Runs per Variant and version combination within a Phase (Requirement 22.10).
MAX_REPLACEMENTS_PER_CELL = 2
#: Approved: pause for review when more than two Runs of a Phase are excluded for the same code.
PAUSE_AFTER_SAME_CODE = 2
BASELINE_PHASE = PHASE_OF_VERSION["v1-baseline"]


class PhaseRefused(Exception):
    pass


def file_sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def check_phase_allowed(version: str, experiments_dir: Path) -> None:
    """Baseline first: the corrected version never runs before the baseline Phase is complete and preserved."""
    if version == "v1-baseline":
        return
    m = experiments_dir / BASELINE_PHASE / "manifest.json"
    if not m.exists():
        raise PhaseRefused("refused: the baseline Phase has no manifest. Run and preserve Experiment A first")
    status = json.loads(m.read_text(encoding="utf-8")).get("status")
    if status != "completed":
        raise PhaseRefused(f"refused: the baseline Phase is {status!r}, not completed")


def _package_versions() -> dict[str, str]:
    out = {"python": sys.version.split()[0], "platform": platform.machine()}
    for name in ("openai", "sentry-sdk", "httpx", "pydantic"):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "not installed"
    return out


def build_manifest(
    *,
    version: str,
    seed: int,
    plan: Sequence[PlannedRun],
    scenario_hashes: Mapping[str, str],
    frozen_hash: str,
    settings: RunSettings,
    decision_log: Path | None,
    identities: Mapping[str, str],
    now: datetime | None = None,
) -> dict[str, Any]:
    return {
        "schema": MANIFEST_SCHEMA,
        "experiment_id": str(uuid.uuid4()),
        "phase": PHASE_OF_VERSION[version],
        "agent_version": version,
        "seed": seed,
        "status": "running",
        "started_at": (now or datetime.now(UTC)).isoformat(),
        "finished_at": None,
        "planned_order": [[p.variant, p.repetition] for p in plan],
        "actual_order": [],
        "frozen_assertion_set_sha256": frozen_hash,
        "scenario_sha256": dict(scenario_hashes),
        "decision_log_sha256": file_sha256(decision_log) if decision_log else None,
        "model": settings.model,
        "model_params": dict(settings.model_params),
        "retry_config": dict(settings.retry_config),
        "agent_config_sha256": hashlib.sha256(json.dumps(settings.agent_config_base, sort_keys=True, default=str).encode()).hexdigest(),
        "identities": dict(identities),
        "provenance": settings.provenance.__dict__,
        "versions": _package_versions(),
        "halt_reason": None,
    }


def check_comparable(baseline: Mapping[str, Any], corrected: Mapping[str, Any]) -> list[str]:
    """Differences that make Experiment A and B not comparable. Empty means comparable (the agent version differs by design)."""
    keys = ("frozen_assertion_set_sha256", "scenario_sha256", "model", "model_params", "retry_config", "provenance", "versions")
    diffs = [f"{k} differs" for k in keys if baseline.get(k) != corrected.get(k)]
    if baseline.get("agent_config_sha256") != corrected.get("agent_config_sha256"):
        diffs.append("agent_config_sha256 differs")
    return diffs


def _entry(rec: RunRecord, planned: PlannedRun, replacement_for: str | None = None) -> dict[str, Any]:
    c = rec.classification
    report = rec.report or {}
    return {
        "run_id": rec.run_id, "cell": f"{planned.variant}/{planned.version}", "repetition": planned.repetition,
        "record_status": rec.status, "status": c.status if c else None, "cause": c.cause if c else None,
        "codes": list(c.codes) if c else [], "causes": dict(c.causes) if c else {}, "findings": list(rec.findings),
        "details": dict(c.details) if c else {}, "verdict": rec.evaluation.verdict.value if rec.evaluation else None,
        "cost_usd": rec.cost_usd, "cost_basis": rec.cost_basis, "trace_id": (report.get("telemetry") or {}).get("trace_id"),
        "not_started_reasons": list(rec.not_started_reasons), "halt_phase": rec.halt_phase,
        "is_replacement": replacement_for is not None, "replacement_for": replacement_for,
        "variant": planned.variant, "version": planned.version,
    }


def summarize(entries: Sequence[Mapping[str, Any]], version: str | None = None, cell_notes: Mapping[str, list[str]] | None = None,
              dashboard_total_usd: float | None = None) -> dict[str, Any]:
    from traceops.reporting.report import reconcile_costs

    started = [e for e in entries if e["record_status"] != "not_started"]
    cells: dict[str, list[dict[str, Any]]] = {}
    for e in started:
        cells.setdefault(e["cell"], []).append({"status": e["status"], "cause": e["cause"], "verdict": e["verdict"]})
    summaries = [
        RunSummary(e["variant"], e["version"], "invalid" if e["status"] == Status.EXCLUDED else "valid", bool(e.get("is_replacement")))
        for e in started if e.get("variant")
    ]
    phase_cells = [(v, version) for v in VARIANTS] if version else sorted({(e["variant"], e["version"]) for e in started if e.get("variant")})
    incomplete = [
        {**ic.__dict__, "reasons": list((cell_notes or {}).get(f"{ic.variant}/{ic.version}", [])) or ["fewer valid runs than planned"]}
        for ic in incomplete_cells(summaries, cells=phase_cells)
    ]
    codes: dict[str, int] = {}
    for e in started:
        for c in e.get("codes") or []:
            codes[c] = codes.get(c, 0) + 1
    return {
        "cells": {k: cell_summary(v) for k, v in sorted(cells.items())},
        "incomplete_cells": incomplete,
        "excluded_runs": [dict(e) for e in started if e["status"] == Status.EXCLUDED],
        "runs_with_findings": [dict(e) for e in started if e["status"] == Status.VALID_WITH_FINDINGS],
        "replacement_runs": [dict(e) for e in started if e.get("is_replacement")],
        "not_started": [dict(e) for e in entries if e["record_status"] == "not_started"],
        "exclusion_codes": dict(sorted(codes.items())),
        "invalid_run_rate": (sum(1 for e in started if e["status"] == Status.EXCLUDED) / len(started)) if started else None,
        "total_cost_usd": sum(e["cost_usd"] for e in started),
        "cost_reconciliation": reconcile_costs([e["cost_usd"] for e in started if e.get("cost_basis") == "gateway_reported"], dashboard_total_usd),
        "costs_with_catalog_upper_bound": [e["run_id"] for e in started if e.get("cost_basis") == "catalog_upper_bound"],
        "note": "No run is deleted or silently replaced. Excluded runs keep their evidence, traces and costs. Runs with findings and agent failures are never replaced. worst_case_* counts every excluded run with cause external or unknown as a potential failure.",
    }


def _write(path: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def run_phase(orchestrator: RunOrchestrator, plan: Sequence[PlannedRun], manifest: dict[str, Any], phase_dir: Path) -> dict[str, Any]:
    """Sequential execution of one Phase.

    - A run that cannot start halts the Phase (budget, readiness), and the reason is recorded.
    - HTTP 401, 402, 403 or 404 halts the Phase.
    - An EXCLUDED run may be followed by a replacement for the same cell, at most MAX_REPLACEMENTS_PER_CELL per cell,
      only if the ledger funds it with planned runs taking precedence. An unfunded replacement is recorded and the
      Phase continues with its planned runs. VALID and VALID_WITH_FINDINGS runs are never replaced.
    - When one exclusion code has occurred more than PAUSE_AFTER_SAME_CODE times in the Phase, the Phase pauses for
      review and starts nothing more.
    """
    entries: list[dict[str, Any]] = []
    manifest_path, summary_path = phase_dir / "manifest.json", phase_dir / "summary.json"
    replacements: dict[str, int] = {}
    code_counts: dict[str, int] = {}
    cell_notes: dict[str, list[str]] = {}
    version = plan[0].version if plan else None
    _write(manifest_path, manifest)

    def record(rec: RunRecord, planned: PlannedRun, replacement_for: str | None) -> dict[str, Any]:
        e = _entry(rec, planned, replacement_for)
        entries.append(e)
        manifest["actual_order"].append({"run_id": rec.run_id, "variant": planned.variant, "repetition": planned.repetition,
                                         "record_status": rec.status, "replacement_for": replacement_for})
        for c in e["codes"]:
            code_counts[c] = code_counts.get(c, 0) + 1
        _write(manifest_path, manifest)
        return e

    def stop(status: str, reason: str) -> None:
        manifest["status"], manifest["halt_reason"] = status, reason
        for p in plan:
            cell_notes.setdefault(f"{p.variant}/{p.version}", []).append(f"phase {status}: {reason}")

    def check_pause() -> bool:
        repeated = sorted(c for c, n in code_counts.items() if n > PAUSE_AFTER_SAME_CODE)
        if repeated:
            stop("paused", f"more than {PAUSE_AFTER_SAME_CODE} runs excluded for the same code ({', '.join(repeated)}); review before continuing")
            return True
        return False

    try:
        for i, planned in enumerate(plan):
            remaining_planned = len(plan) - i - 1
            rec = orchestrator.execute(planned, planned_not_started=remaining_planned)
            e = record(rec, planned, None)
            if rec.status == "not_started":
                stop("halted", f"run {i + 1} did not start: {', '.join(rec.not_started_reasons)}")
                break
            if rec.halt_phase:
                stop("halted", "gateway configuration or billing problem (HTTP 401, 402, 403 or 404)")
                break
            if check_pause():
                break
            cell = f"{planned.variant}/{planned.version}"
            last = e
            halted = False
            while last["status"] == Status.EXCLUDED:
                if replacements.get(cell, 0) >= MAX_REPLACEMENTS_PER_CELL:
                    cell_notes.setdefault(cell, []).append(f"replacement limit of {MAX_REPLACEMENTS_PER_CELL} reached")
                    break
                decision = orchestrator.ledger.decide(orchestrator.settings.bucket, orchestrator.scenarios[planned.variant].scenario.hard_limits.max_run_cost_usd,
                                                      planned_not_started=remaining_planned, is_replacement=True)
                if not decision.allowed:
                    cell_notes.setdefault(cell, []).append(f"replacement not funded: {decision.reason}")
                    break
                replacements[cell] = replacements.get(cell, 0) + 1
                r2 = orchestrator.execute(planned, planned_not_started=remaining_planned, is_replacement=True)
                last = record(r2, planned, last["run_id"])
                if r2.status == "not_started":
                    cell_notes.setdefault(cell, []).append("replacement did not start: " + ", ".join(r2.not_started_reasons))
                    break
                if r2.halt_phase:
                    stop("halted", "gateway configuration or billing problem (HTTP 401, 402, 403 or 404)")
                    halted = True
                    break
                if check_pause():
                    halted = True
                    break
            if halted:
                break
        else:
            manifest["status"] = "completed"
    except KeyboardInterrupt:
        manifest["status"], manifest["halt_reason"] = "interrupted", "operator interrupt (external termination)"
        try:
            orchestrator.stub.cleanup()
        except Exception:
            manifest["halt_reason"] += "; stub cleanup failed, confirm the stub state"
        raise
    finally:
        manifest["finished_at"] = datetime.now(UTC).isoformat()
        manifest["entries"] = entries
        manifest["replacements_per_cell"] = dict(replacements)
        summary = summarize(entries, version, cell_notes)
        manifest["status"] = manifest.get("status") if manifest.get("status") != "running" else "incomplete"
        _write(manifest_path, manifest)
        _write(summary_path, summary)
    return summary
