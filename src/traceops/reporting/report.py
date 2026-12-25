"""Run report: JSON validated against a schema, plus a Markdown rendering.

Rules: unavailable values are written as null with an availability, never as zero. Provenance separates real
infrastructure, controlled fault injection, real agent behavior, real telemetry, real LLM requests and synthetic data.
Retries are reported per layer. Nothing is inferred.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from traceops.adapters.agents.base import AgentResult, ModelCallRecord, ToolCallRecord
from traceops.core.constants import METRICS_TOOL
from traceops.core.types import Availability, Observed, Origin
from traceops.core.usage import UsageRecord
from traceops.evaluators.assertions import RunEvaluation, count_repeated_failed
from traceops.evidence.records import EvidenceRecord

SCHEMA_VERSION = "1"


@dataclass(frozen=True)
class Provenance:
    infrastructure: Literal["real", "synthetic"]
    fault: Literal["controlled_injection", "synthetic"]
    agent_behavior: Literal["real", "synthetic"]
    telemetry: Literal["real", "synthetic", "none"]
    llm_requests: Literal["real", "synthetic"]

    @classmethod
    def real_sandbox(cls) -> Provenance:
        return cls("real", "controlled_injection", "real", "real", "real")

    @classmethod
    def local_fakes(cls) -> Provenance:
        return cls("synthetic", "synthetic", "synthetic", "none", "synthetic")


def aggregate_usage(model_calls: Sequence[ModelCallRecord]) -> UsageRecord:
    """Sum usage over a run. A total is available only if every call reported it. Never zero-filled."""

    def total(getter) -> Observed[Any]:
        vals = [getter(m.usage) for m in model_calls]
        if vals and all(v.is_available for v in vals):
            return Observed.available(sum(v.value for v in vals))
        return Observed.unavailable("not reported for every model call" if vals else "no model calls")

    inp, out, tot = total(lambda u: u.input_tokens), total(lambda u: u.output_tokens), total(lambda u: u.total_tokens)
    cost = total(lambda u: u.gateway_reported_cost_usd)
    source = "reported" if tot.is_available and all(m.usage.total_tokens_source == "reported" for m in model_calls) else ("derived" if tot.is_available else "none")
    return UsageRecord(inp, out, tot, source, cost, Observed.unavailable("Sentry estimate is read from Sentry, not computed by TraceOps"))  # type: ignore[arg-type]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReportModel(_Strict):
    schema_version: str
    run_id: str
    scenario_id: str
    variant: str
    scenario_version: str
    scenario_sha256: str
    frozen_assertion_set_sha256: str
    phase: str
    agent: dict[str, Any]
    model: dict[str, Any]
    provenance: dict[str, Any]
    verdict: str
    assertions: list[dict[str, Any]]
    metrics: dict[str, Any]
    usage: dict[str, Any]
    retries: dict[str, Any]
    validity: dict[str, Any]
    telemetry: dict[str, Any]
    limits: dict[str, Any]
    started_at: str
    finished_at: str


def _obs(o: Observed[Any]) -> dict[str, Any]:
    d = o.to_dict()
    if o.availability != Availability.AVAILABLE and o.availability != Availability.CONFIGURED:
        d["value"] = None
    return d


def retry_layers(
    tools: Sequence[ToolCallRecord] | None, models: Sequence[ModelCallRecord] | None, stub_total: int | None, retry_config: Mapping[str, Any]
) -> dict[str, Any]:
    """The six retry quantities, each with its availability (Property 36). Configured layers are never reported as
    observed and gateway retries are never inferred."""
    metrics_exec = sum(1 for t in tools if t.tool_name == METRICS_TOOL) if tools is not None else None
    agent_retries_tool = [t for t in tools if t.attempt_of is not None] if tools is not None else None
    return {
        "agent_level_llm": _obs(Observed.available(sum(1 for m in models if m.attempt_of is not None))) if models is not None else _obs(Observed.unavailable()),
        "agent_level_tool": (
            {**_obs(Observed.available(len(agent_retries_tool))),
             "model_initiated": sum(1 for t in agent_retries_tool if t.initiator == "model"),
             "agent_code_initiated": sum(1 for t in agent_retries_tool if t.initiator == "agent_code")}
            if agent_retries_tool is not None else _obs(Observed.unavailable())
        ),
        "sdk_level": {**_obs(Observed.configured(int(retry_config.get("sdk_max_retries", 0)))), "note": "max_retries configured; not independently observed"},
        "http_transport": {**_obs(Observed.configured(int(retry_config.get("http_transport_retries", 0)))), "note": "clients built with retries disabled; verified by a local test, not observed in this run"},
        "gateway_level": _obs(Observed.unavailable("no documented API; never inferred")),
        "stub_received": _obs(Observed.available(stub_total)) if stub_total is not None else _obs(Observed.unavailable()),
        "unexplained_delta_below_tool_layer": (
            _obs(Observed.available(metrics_exec - stub_total)) if metrics_exec is not None and stub_total is not None else _obs(Observed.unavailable())
        ),
    }


def reconcile_costs(per_request_usd: Sequence[float], dashboard_total_usd: float | None) -> dict[str, Any]:
    """Property 35: the difference is exactly the dashboard total minus the sum of per-request gateway-reported costs.
    Without a dashboard export the difference is unavailable, never zero."""
    total = float(sum(per_request_usd))
    if dashboard_total_usd is None:
        return {"per_request_sum_usd": total, "dashboard_total_usd": None, "difference_usd": None, "availability": "unavailable"}
    return {"per_request_sum_usd": total, "dashboard_total_usd": float(dashboard_total_usd), "difference_usd": float(dashboard_total_usd) - total, "availability": "available"}


def build_report(
    *,
    run_id: str,
    phase: str,
    scenario: Any,
    scenario_sha256: str,
    frozen_hash: str,
    agent_id: str,
    agent_version: str,
    requested_model: str,
    model_params: dict[str, Any],
    retry_config: dict[str, int],
    result: AgentResult,
    evaluation: RunEvaluation,
    records: Sequence[EvidenceRecord],
    stub_counts: dict[str, int] | None,
    validity: dict[str, Any],
    provenance: Provenance,
    telemetry_info: dict[str, Any],
    started_at: str,
    finished_at: str,
) -> dict[str, Any]:
    tools = result.tool_calls.value if result.tool_calls.is_available else None
    models = result.model_calls.value if result.model_calls.is_available else None
    responded = next((m.responded_model for m in (models or []) if m.responded_model), None)

    usage = aggregate_usage(models) if models is not None else UsageRecord()
    ud = usage.to_dict()
    stub_total = stub_counts["total"] if stub_counts else None
    synthetic = any(r.origin == Origin.SYNTHETIC_FIXTURE for r in records)

    retries = retry_layers(tools, models, stub_total, retry_config)

    report = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "scenario_id": scenario.id,
        "variant": scenario.variant,
        "scenario_version": scenario.version,
        "scenario_sha256": scenario_sha256,
        "frozen_assertion_set_sha256": frozen_hash,
        "phase": phase,
        "agent": {"id": agent_id, "version": agent_version, "integration_level": result.integration_level.value},
        "model": {"requested": requested_model, "responded": _obs(Observed.available(responded)) if responded else _obs(Observed.unavailable()), **model_params},
        "provenance": {
            "infrastructure": provenance.infrastructure,
            "fault": provenance.fault,
            "agent_behavior": provenance.agent_behavior,
            "telemetry": provenance.telemetry,
            "llm_requests": provenance.llm_requests,
            "contains_synthetic_data": synthetic,
            "note": "The metrics endpoint is a simulated metrics provider, not the kubelet or cAdvisor endpoint.",
        },
        "verdict": evaluation.verdict.value,
        "assertions": [a.to_dict() for a in evaluation.assertions],
        "metrics": {
            "llm_calls": _obs(Observed.available(len(models))) if models is not None else _obs(Observed.unavailable()),
            "tool_calls": _obs(Observed.available(len(tools))) if tools is not None else _obs(Observed.unavailable()),
            "failed_tool_calls": _obs(Observed.available(sum(1 for t in tools if t.outcome != "ok"))) if tools is not None else _obs(Observed.unavailable()),
            "repeated_calls": _obs(Observed.available(count_repeated_failed(tools))) if tools is not None else _obs(Observed.unavailable()),
            "stub_requests": stub_counts if stub_counts is not None else _obs(Observed.unavailable("stub counters unavailable")),
            "duration_ms": _obs(Observed.available(result.duration_ms)),
            "terminated_by": result.terminated_by,
            "limit_reached": result.limit_reached,
        },
        "usage": ud,
        "retries": retries,
        "validity": validity,
        "telemetry": telemetry_info,
        "limits": {"blocked_bound": result.blocked_bound, "overshoot": result.overshoot},
        "started_at": started_at,
        "finished_at": finished_at,
    }
    ReportModel.model_validate(report)  # schema check: raises if a field is missing or unexpected
    return report


def render_markdown(report: dict[str, Any]) -> str:
    p = report["provenance"]
    u = report["usage"]
    lines = [
        f"# Run {report['run_id']}",
        "",
        f"- Scenario: {report['scenario_id']} / {report['variant']} (v{report['scenario_version']})",
        f"- Phase: {report['phase']}",
        f"- Agent: {report['agent']['id']} {report['agent']['version']}",
        f"- Model: {report['model']['requested']}",
        f"- **Verdict: {report['verdict']}**",
        f"- Valid run: {report['validity']['valid']} {report['validity'].get('invalid_conditions') or ''}".rstrip(),
        "",
        "## Provenance",
        f"- Infrastructure: {p['infrastructure']}; fault: {p['fault']}; agent behavior: {p['agent_behavior']}; "
        f"telemetry: {p['telemetry']}; LLM requests: {p['llm_requests']}",
        f"- Contains synthetic data: {p['contains_synthetic_data']}",
        f"- {p['note']}",
        "",
        "## Assertions",
        "| Id | Required | Verdict | Expected | Observed |",
        "|---|---|---|---|---|",
    ]
    for a in report["assertions"]:
        lines.append(f"| {a['id']} | {a['required']} | {a['verdict']} | {a['expected']} | {a['observed']} |")
    lines += [
        "",
        "## Usage and cost",
        f"- Tokens in/out/total: {u['input_tokens']['value']} / {u['output_tokens']['value']} / {u['total_tokens']['value']}",
        f"- Gateway-reported cost (USD): {u['gateway_reported_cost_usd']['value']} (source: {u['cost_source']}; unavailable is not zero)",
        "",
        "## Retries by layer",
    ]
    for k, v in report["retries"].items():
        lines.append(f"- {k}: {v['availability']} {v['value']}")
    return "\n".join(lines) + "\n"
