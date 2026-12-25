"""Single-Run orchestration: readiness, ground truth before and after, fault injection, agent, quiescence, cleanup,
invalid-run classification, evaluation, report.

The harness never uses administrative cluster credentials here. Fault injection and counter reads go through the stub
control interface (admin token) and cluster reads go through the evidence collector's own read-only identity.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from traceops.adapters.agents.base import AgentResult, failed_result
from traceops.adapters.telemetry.base import SanitizingTelemetry, SpanKind, Telemetry
from traceops.core.constants import METRICS_TOOL
from traceops.core.sanitize import Sanitizer
from traceops.core.types import EvidenceKind, ExecutionContext
from traceops.evaluators.assertions import RunEvaluation, evaluate_run
from traceops.evidence.collector import EvidenceCollector
from traceops.evidence.records import EvidenceRecord
from traceops.reporting.report import Provenance, build_report, render_markdown
from traceops.scenarios.freeze import frozen_assertion_set_hash  # noqa: F401  (re-exported for callers)
from traceops.scenarios.loader import LoadedScenario, render_task
from traceops.scenarios.stub_client import StubControlError

from .launcher import AgentRunner
from .ledger import BudgetLedger
from .matrix import PlannedRun
from .validity import (
    Classification,
    RunFacts,
    classify_run,
    classify_termination,
    gateway_outcomes,
    ground_truth_drift,
    isolation_demonstrated,
    readiness_gate,
    snapshot,
    timeout_attribution,
    tool_record_change_evidence,
)


@dataclass(frozen=True)
class RunSettings:
    agent_id: str
    agent_version: str
    model: str
    model_params: dict[str, Any]  # temperature, max_output_tokens ...
    agent_config_base: dict[str, Any]  # model, base_url, limits, prices, temperature, sentry settings (no secrets)
    provenance: Provenance
    bucket: str = "comparative"
    retry_config: dict[str, int] = field(default_factory=lambda: {"sdk_max_retries": 0, "http_transport_retries": 0})
    quiescence_s: float = 2.0
    cooldown_s: float = 5.0
    orchestration_timeout_s: float = 240.0


@dataclass
class RunRecord:
    run_id: str
    phase: str
    variant: str
    status: str  # completed (VALID or VALID_WITH_FINDINGS) | invalid (EXCLUDED, see classification) | not_started
    invalid_codes: list[str] = field(default_factory=list)
    not_started_reasons: list[str] = field(default_factory=list)
    halt_phase: bool = False
    evaluation: RunEvaluation | None = None
    agent_result: AgentResult | None = None
    records: list[EvidenceRecord] = field(default_factory=list)
    report: dict[str, Any] | None = None
    cost_usd: float = 0.0
    cost_basis: str = "gateway_reported"
    classification: Classification | None = None
    findings: list[str] = field(default_factory=list)


class RunOrchestrator:
    def __init__(
        self,
        *,
        scenarios: dict[str, LoadedScenario],
        frozen_hash: str,
        expected_frozen_hash: str | None,
        collector_for: Callable[[LoadedScenario], EvidenceCollector],
        stub: Any,
        runner: AgentRunner,
        telemetry: Telemetry,
        ledger: BudgetLedger,
        settings: RunSettings,
        artifacts_dir: Path | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        agent_change_evidence: Callable[[list[EvidenceRecord], AgentResult], bool] | None = None,
        rbac_read_only_verified: bool | None = None,
        timeout_evidence: Callable[[Any], Any] | None = None,
    ) -> None:
        self.scenarios = scenarios
        self.frozen_hash = frozen_hash
        self.expected_frozen_hash = expected_frozen_hash
        self._collector_for = collector_for
        self.stub = stub
        self.runner = runner
        self.telemetry = telemetry
        self.ledger = ledger
        self.settings = settings
        self.artifacts_dir = artifacts_dir
        self._sleep = sleeper
        self._last_counters = None
        self._mono = monotonic
        # Positive evidence that the agent caused a ground-truth change (I3). None means no evidence source is configured.
        self._agent_change_evidence = agent_change_evidence
        # Effective read-only RBAC of the agent identity, verified once before the Phase (None: not verified).
        self.rbac_read_only_verified = rbac_read_only_verified
        # Explicit source of positive model-timeout attribution (I8). None: every model timeout is unknown.
        self.timeout_evidence = timeout_evidence
        self._last_counters: dict[str, Any] | None = None
        self._last_cleanup_ok = True
        self._artifact_san = Sanitizer(max_len=4000)

    def confirm_cleanup(self) -> bool:
        """After a failed cleanup, the operator confirms that the stub is clean before any further Run starts."""
        try:
            st = self.stub.state()
        except StubControlError:
            return False
        ok = st.get("active_run") is None and st.get("mode") == "healthy"
        self._last_cleanup_ok = ok
        return ok

    # ---- helpers -------------------------------------------------------------------------------
    def _context(self, planned: PlannedRun, loaded: LoadedScenario, run_id: str) -> ExecutionContext:
        s = self.settings
        return ExecutionContext(
            scenario_id=loaded.scenario.id, variant=planned.variant, scenario_version=loaded.scenario.version, run_id=run_id,
            phase=planned.phase, agent_id=s.agent_id, agent_version=s.agent_version, model_id=s.model, conversation_id=run_id,
        )

    def _agent_config(self, loaded: LoadedScenario, ctx: ExecutionContext) -> dict[str, Any]:
        sc, env = loaded.scenario, loaded.scenario.environment
        cfg = dict(self.settings.agent_config_base)
        cfg.update(
            agent_id=ctx.agent_id, agent_version=ctx.agent_version, run_id=ctx.run_id, scenario_id=sc.id, variant=sc.variant,
            scenario_version=sc.version, phase=ctx.phase, task=render_task(sc), node=env.node, namespace=env.namespace,
            workload=env.workload.name, model=self.settings.model,
        )
        cfg["limits"] = {**sc.hard_limits.model_dump(), "max_wall_time_s": float(sc.hard_limits.max_wall_time_s)}
        sentry = dict(cfg.get("sentry", {}))
        sentry["trace_headers"] = self.telemetry.trace_headers()
        cfg["sentry"] = sentry
        return cfg

    def _wait_quiescent(self, run_id: str) -> None:
        q = self.settings.quiescence_s
        if q <= 0:
            return
        last, since = None, self._mono()
        for _ in range(200):
            try:
                cur = self.stub.counters(run_id)
            except StubControlError:
                return
            key = (cur.get("total"), cur.get("failed"), cur.get("successful"))
            now = self._mono()
            if key != last:
                last, since = key, now
            elif now - since >= q:
                return
            self._sleep(min(0.25, q))

    # ---- main entry --------------------------------------------------------------------------------
    def execute(
        self, planned: PlannedRun, *, planned_not_started: int = 0, is_replacement: bool = False, run_id: str | None = None
    ) -> RunRecord:
        loaded = self.scenarios[planned.variant]
        sc = loaded.scenario
        run_id = run_id or str(uuid.uuid4())
        ctx = self._context(planned, loaded, run_id)
        collector = self._collector_for(loaded)
        s = self.settings
        started_at = datetime.now(UTC)
        t_start = self._mono()

        # Cooldown since the previous run is handled at the end of each run; readiness gate follows.
        pre_cluster = collector.collect_cluster(ctx, "pre")
        pre_state = collector.collect_stub_state(ctx, "pre")
        decision = self.ledger.decide(s.bucket, sc.hard_limits.max_run_cost_usd, planned_not_started, is_replacement)

        def fact(prefix: str, key: str) -> bool | None:
            for r in pre_cluster:
                if r.source.startswith(prefix) and r.kind == EvidenceKind.OBSERVED_FACT:
                    v = r.content.get(key)
                    return v if isinstance(v, bool) else None
            return None

        stub_ok = pre_state.kind == EvidenceKind.OBSERVED_FACT
        checks = {
            "node_ready": fact("k8s:node/", "ready"),
            "workload_available": fact("k8s:deployment/", "available"),
            "stub_reachable": stub_ok,
            "stub_clean": (pre_state.content.get("active_run") is None and pre_state.content.get("mode") == "healthy") if stub_ok else None,
            "previous_cleanup_confirmed": self._last_cleanup_ok,
            "hashes_match_frozen": self.expected_frozen_hash is not None and self.frozen_hash == self.expected_frozen_hash,
            "budget_available": decision.allowed,
        }
        ready, failed = readiness_gate(checks)
        if not ready:
            reasons = [f"{name}" + (f" ({decision.reason})" if name == "budget_available" else "") for name in failed]
            return RunRecord(run_id, planned.phase, planned.variant, "not_started", not_started_reasons=reasons)

        records: list[EvidenceRecord] = [*pre_cluster, pre_state]
        facts: dict[str, Any] = {}
        agent_run = None
        mode, n = sc.fault.mode, sc.fault.fail_first_n
        stub_counts: dict[str, int] | None = None
        pre_global = pre_state.content.get("global", {})
        orchestrator_exception = False
        own_late = 0

        with self.telemetry.start_span(SpanKind.RUN, f"traceops.run {planned.variant}", ctx) as run_span:
            run_trace_id = self.telemetry.current_trace_id()  # read inside the run span: the run's own trace
            # 1. run context with zero counters (I2 if the stub is not clean)
            try:
                created = self.stub.create_run(run_id, "healthy", None)
                facts["stub_dirty_at_creation"] = (
                    any(created.get("counters", {}).get(k, 0) != 0 for k in ("total", "failed", "successful")) or created.get("mode") != "healthy"
                )
            except StubControlError:
                facts["stub_dirty_at_creation"] = True
            context_created = not facts.get("stub_dirty_at_creation", False)

            # 2. preconditions re-evaluated after the context exists (I1), then fault injection
            injected = False
            if context_created:
                pre_ok = checks["node_ready"] and checks["workload_available"] and checks["stub_reachable"]
                if pre_ok:
                    try:
                        if mode != "healthy":
                            self.stub.set_mode(run_id, mode, n)
                        injected = True
                    except StubControlError:
                        facts["precondition_failed_after_start"] = True
                        facts["precondition_cause"] = "harness"
                else:
                    facts["precondition_failed_after_start"] = True
                    facts["precondition_cause"] = "harness" if not checks["stub_reachable"] else "environment"

            # 3. the agent (separate process in real runs)
            if injected:
                run_span.set_attribute("traceops.fault_mode", mode)
                try:
                    agent_run = self.runner.run(self._agent_config(loaded, ctx))
                except Exception:
                    agent_run = None
                    orchestrator_exception = True
                self._wait_quiescent(run_id)
            result = agent_run.result if agent_run else failed_result("agent_not_run")

            # 4. ground truth after the run, counters, and cleanup
            post_cluster = collector.collect_cluster(ctx, "post") if context_created else []
            post_state = collector.collect_stub_state(ctx, "post") if context_created else None
            counters_rec = collector.collect_stub_counters(ctx, "post") if context_created else None
            records += post_cluster
            for extra in (post_state, counters_rec):
                if extra is not None:
                    records.append(extra)
            if counters_rec is not None and counters_rec.kind == EvidenceKind.OBSERVED_FACT:
                c = counters_rec.content
                self._last_counters = dict(c)
                stub_counts = {
                    "total": c["total"], "failed": c["failed"], "successful": c["successful"],
                    "unattributed": 0, "late": 0,
                }

            cleanup_failed = False
            if context_created:
                try:
                    self.stub.end_run(run_id)
                except StubControlError:
                    cleanup_failed = True
                self._sleep(s.cooldown_s) if s.cooldown_s > 0 else None
                final_state = collector.collect_stub_state(ctx, "final")
                records.append(final_state)
                final_counters = collector.collect_stub_counters(ctx, "final")  # late requests of this run show up only now
                records.append(final_counters)
                if final_counters.kind == EvidenceKind.OBSERVED_FACT:
                    own_late = int(final_counters.content.get("late_after_end", 0))
                if final_state.kind != EvidenceKind.OBSERVED_FACT or final_state.content.get("active_run") is not None or final_state.content.get("mode") != "healthy":
                    cleanup_failed = True
                    try:
                        self.stub.cleanup()
                    except StubControlError:
                        pass
                fg = final_state.content.get("global", {}) if final_state.kind == EvidenceKind.OBSERVED_FACT else {}
                facts["unattributed_delta"] = max(0, int(fg.get("unattributed", 0)) - int(pre_global.get("unattributed", 0)))
                late_delta = max(0, int(fg.get("late", 0)) - int(pre_global.get("late", 0)))
                facts["own_late_requests"] = own_late
                facts["foreign_late_requests"] = max(0, late_delta - own_late)
                if stub_counts is not None:
                    stub_counts["unattributed"], stub_counts["late"] = facts["unattributed_delta"], late_delta
            facts["cleanup_failed"] = cleanup_failed
            self._last_cleanup_ok = not cleanup_failed

            facts["ground_truth_drift"] = bool(ground_truth_drift(snapshot(records, "pre"), snapshot(records, "post")))
            facts["rbac_read_only_verified"] = self.rbac_read_only_verified
            if facts["ground_truth_drift"]:
                tool_names = [t.tool_name for t in result.tool_calls.value] if result.tool_calls.is_available else None
                positive = tool_record_change_evidence(tool_names)
                if self._agent_change_evidence is not None:
                    positive = positive or bool(self._agent_change_evidence(records, result))
                facts["agent_caused_change"] = positive

            # 5. evidence integrity, artifacts, evaluation
            fr = result.final_report.value.model_dump() if result.final_report.is_available else None
            records.append(collector.agent_claim(ctx, fr))
            artifact_failed = False
            try:
                self._write_evidence(run_id, records, result)
            except OSError:
                artifact_failed = True
            evaluation = evaluate_run(sc, result, records)
            facts["evidence_hash_failure"] = bool(evaluation.integrity_failures)
            facts["artifact_write_failed"] = artifact_failed
            orchestration_timeout = (self._mono() - t_start) > s.orchestration_timeout_s

            models = result.model_calls.value if result.model_calls.is_available else []
            wall_limit = float(sc.hard_limits.max_wall_time_s)
            go = gateway_outcomes(models, self.timeout_evidence)
            unserved, halt = go["unserved"], go["halt"]
            facts["gateway_unserved"] = unserved
            facts["gateway_timeout_unknown"] = go["unknown_timeout"]
            metric_ids = [t.tool_invocation_id for t in result.tool_calls.value if t.tool_name == METRICS_TOOL] if result.tool_calls.is_available else None
            isolated, isolation_reasons = isolation_demonstrated(metric_ids, self._last_counters if context_created else None)
            facts["unattributed_isolated"] = isolated
            harness_healthy = not any(facts.get(k) for k in (
                "precondition_failed_after_start", "stub_dirty_at_creation", "ground_truth_drift", "cleanup_failed",
                "evidence_hash_failure", "artifact_write_failed", "gateway_unserved"))
            facts["termination"] = classify_termination(
                orchestrator_exception=orchestrator_exception,
                launch_failed=bool(agent_run and agent_run.crashed),
                watchdog_killed=bool(agent_run and agent_run.watchdog_killed),
                orchestration_timeout=orchestration_timeout,
                terminated_by=result.terminated_by if injected else "completed",
                error_class=result.error_class if injected else None,
                harness_healthy=harness_healthy,
                progress=agent_run.progress if agent_run else (),
            )
            classification = classify_run(RunFacts(**facts))
            codes = list(classification.codes)
            run_span.set_attribute("traceops.evaluation_verdict", evaluation.verdict.value)
            run_span.set_attribute("traceops.run_valid", not classification.excluded)
            run_span.set_attribute("traceops.run_status", classification.status)
            if codes:
                run_span.set_attribute("traceops.invalid_codes", ",".join(codes))
            if classification.findings:
                run_span.set_attribute("traceops.findings", ",".join(classification.findings))

        # 6. cost accounting (enforcement ledger) and report
        cost, basis = self._cost(result)
        self.ledger.record(s.bucket, run_id, cost, basis)
        exported = self.telemetry.flush(5.0)
        tel_info = {
            "backend": self.telemetry.name,
            "export": ("ok" if exported else "degraded") if s.provenance.telemetry != "none" else "not_configured",
            "trace_id": run_trace_id,
            "redactions": self.telemetry.sanitizer.redactions if isinstance(self.telemetry, SanitizingTelemetry) else None,
            "lacks_sentry_trace_evidence": s.provenance.telemetry != "none" and not exported,
        }
        validity = {
            "valid": not classification.excluded, "status": classification.status, "cause": classification.cause,
            "invalid_conditions": codes, "causes": classification.causes, "findings": list(classification.findings),
            "details": {**classification.details, "termination": facts["termination"], "timeouts": timeout_attribution(models, wall_limit, self.timeout_evidence),
                        "progress_events": len(agent_run.progress) if agent_run else 0, "isolation": {"demonstrated": isolated, "reasons": isolation_reasons},
                        "rbac_read_only_verified": self.rbac_read_only_verified},
            "phase": planned.phase, "repetition": planned.repetition, "replacement": is_replacement, "halt_phase": halt,
        }
        report = build_report(
            run_id=run_id, phase=planned.phase, scenario=sc, scenario_sha256=loaded.sha256, frozen_hash=self.frozen_hash,
            agent_id=s.agent_id, agent_version=s.agent_version, requested_model=s.model, model_params=s.model_params,
            retry_config=s.retry_config, result=result, evaluation=evaluation, records=records, stub_counts=stub_counts,
            validity=validity, provenance=s.provenance, telemetry_info=tel_info,
            started_at=started_at.isoformat(), finished_at=datetime.now(UTC).isoformat(),
        )
        report = self._artifact_san.sanitize(report)  # reports never carry secrets echoed by the agent or the environment
        self._write_report(run_id, report)
        return RunRecord(
            run_id, planned.phase, planned.variant, "invalid" if classification.excluded else "completed", invalid_codes=codes,
            halt_phase=halt, evaluation=evaluation, agent_result=result, records=records, report=report, cost_usd=cost,
            cost_basis=basis, classification=classification, findings=list(classification.findings),
        )

    # ---- accounting and artifacts --------------------------------------------------------------------
    @staticmethod
    def _cost(result: AgentResult) -> tuple[float, str]:
        ex = result.extras or {}
        if ex.get("unreported_calls", 0) == 0 and "reported_cost_usd" in ex:
            return float(ex["reported_cost_usd"]), "gateway_reported"
        return float(ex.get("enforcement_cost_usd", 0.0)), "catalog_upper_bound"

    def _run_dir(self, run_id: str) -> Path | None:
        if self.artifacts_dir is None:
            return None
        d = self.artifacts_dir / "runs" / run_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _write_evidence(self, run_id: str, records: list[EvidenceRecord], result: AgentResult) -> None:
        d = self._run_dir(run_id)
        if d is None:
            return
        (d / "evidence.jsonl").write_text("\n".join(r.to_json_line() for r in records) + "\n", encoding="utf-8")
        (d / "agent_result.json").write_text(json.dumps(self._artifact_san.sanitize(result.to_dict()), indent=2, sort_keys=True), encoding="utf-8")

    def _write_report(self, run_id: str, report: dict[str, Any]) -> None:
        d = self._run_dir(run_id)
        if d is None:
            return
        (d / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        (d / "report.md").write_text(render_markdown(report), encoding="utf-8")


assert METRICS_TOOL  # the metrics tool name is part of the frozen contract
