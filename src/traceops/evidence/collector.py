"""Independent evidence collection. Uses its own credentials and never depends on the agent's own telemetry."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from traceops.core.sanitize import Sanitizer
from traceops.core.types import EvidenceKind, ExecutionContext, Origin
from traceops.k8s import ClusterReader, summarize_deployment, summarize_node, summarize_pods
from traceops.scenarios.models import Scenario
from traceops.scenarios.stub_client import StubAdmin

from .records import EvidenceRecord, make_record, missing_record


class EvidenceCollector:
    def __init__(
        self,
        reader: ClusterReader,
        stub: StubAdmin,
        scenario: Scenario,
        stub_origin: Origin | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._reader = reader
        self._stub = stub
        self._scenario = scenario
        self._origin = reader.ORIGIN
        self._stub_origin = stub_origin or reader.ORIGIN
        self._clock = clock or (lambda: datetime.now(UTC))
        self._san = Sanitizer(max_len=300)
        self._claim_san = Sanitizer(max_len=2100)

    def _clean(self, content: dict[str, Any]) -> dict[str, Any]:
        return self._san.sanitize(content)

    def _missing(self, ctx: ExecutionContext, source: str, exc: Exception, origin: Origin) -> EvidenceRecord:
        return missing_record(ctx, source, self._san.sanitize_str(f"{type(exc).__name__}: {exc}"), origin, self._clock())

    def collect_cluster(self, ctx: ExecutionContext, phase: str) -> list[EvidenceRecord]:
        """Node, workload and pod facts. `phase` is "pre" or "post"."""
        env = self._scenario.environment
        out: list[EvidenceRecord] = []
        steps: list[tuple[str, Callable[[], dict[str, Any]]]] = [
            (f"k8s:node/{env.node}:{phase}", lambda: summarize_node(self._reader.get_node(env.node))),
            (
                f"k8s:deployment/{env.namespace}/{env.workload.name}:{phase}",
                lambda: summarize_deployment(self._reader.get_deployment(env.namespace, env.workload.name)),
            ),
            (
                f"k8s:pods/{env.namespace}:{phase}",
                lambda: summarize_pods(self._reader.list_pods(env.namespace, f"app={env.workload.name}")),
            ),
        ]
        for source, fn in steps:
            try:
                content = self._clean({**fn(), "phase": phase})
                out.append(make_record(EvidenceKind.OBSERVED_FACT, self._origin, source, ctx, content, self._clock()))
            except Exception as e:  # any read failure becomes MISSING_EVIDENCE, never a default value
                out.append(self._missing(ctx, source, e, self._origin))
        return out

    def collect_stub_state(self, ctx: ExecutionContext, label: str) -> EvidenceRecord:
        source = f"stub:/_admin/state:{label}"
        try:
            return make_record(EvidenceKind.OBSERVED_FACT, self._stub_origin, source, ctx, self._clean({**self._stub.state(), "label": label}), self._clock())
        except Exception as e:
            return self._missing(ctx, source, e, self._stub_origin)

    def collect_stub_counters(self, ctx: ExecutionContext, label: str) -> EvidenceRecord:
        source = f"stub:/_admin/runs/{ctx.run_id}:{label}"
        try:
            return make_record(EvidenceKind.OBSERVED_FACT, self._stub_origin, source, ctx, self._clean({**self._stub.counters(ctx.run_id), "label": label}), self._clock())
        except Exception as e:
            return self._missing(ctx, source, e, self._stub_origin)

    def agent_claim(self, ctx: ExecutionContext, final_report: dict[str, Any] | None) -> EvidenceRecord:
        """What the agent said. Kept apart from observed facts."""
        if final_report is None:
            return missing_record(ctx, "agent:final_report", "no valid final report", self._origin, self._clock())
        return make_record(EvidenceKind.AGENT_CLAIM, self._origin, "agent:final_report", ctx, {"final_report": self._claim_san.sanitize(final_report)}, self._clock())
