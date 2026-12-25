"""Real smoke tests. NOT run during G2.

Each command refuses to do anything unless an explicit approval flag is passed, and reads credentials from the
environment only. Paid LLM requests are charged to the `smoke` budget bucket and bounded by a Pre_Request_Check.

    python -m traceops.smoke llm    --model azure/gpt-4.1-nano --approve-paid-requests
    python -m traceops.smoke model  --model azure/gpt-4.1-nano --repeats 3 --approve-paid-requests
    python -m traceops.smoke sentry --approve-real-telemetry
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from traceops.adapters.telemetry.base import SanitizingTelemetry, SpanKind
from traceops.core.sanitize import Sanitizer
from traceops.core.types import ExecutionContext
from traceops.core.usage import UsageRecord
from traceops.orchestrator.ledger import BudgetLedger

CATALOG_URL = "https://router.requesty.ai/v1/models"
DEFAULT_BASE_URL = "https://router.requesty.ai/v1"

ECHO_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "echo",
            "description": "Echoes a short word.",
            "parameters": {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"], "additionalProperties": False},
        },
    }
]


#: Synthetic secret-shaped value. It is attached to the run span so that the operator can confirm in Sentry that the
#: sanitizer replaced it. It is not a real credential.
SMOKE_CANARY = "Bearer sk-traceops-canary-0123456789abcdef0123456789abcdef"


class SpanInventory:
    """Counts the spans that leave the process (after sanitization). Used to detect missing or duplicate spans locally."""

    def __init__(self) -> None:
        from collections import Counter

        self.counts: Counter[str] = Counter()
        self.chat_input_tokens = 0
        self.chat_output_tokens = 0
        self.chat_with_model = 0

    def observe(self, op: str | None, name: str | None, attrs: dict[str, Any]) -> None:
        self.counts[op or "unknown"] += 1
        if op == "gen_ai.chat":
            if attrs.get("gen_ai.request.model") or attrs.get("gen_ai.response.model"):
                self.chat_with_model += 1
            for key, field in (("gen_ai.usage.input_tokens", "chat_input_tokens"), ("gen_ai.usage.output_tokens", "chat_output_tokens")):
                v = attrs.get(key)
                if isinstance(v, int | float):
                    setattr(self, field, getattr(self, field) + int(v))


ARTIFACT_SCHEMA_VERSION = "smoke-artifact/2"


def healthy_assertions(terminated_by: str, rpt: Any) -> list[dict[str, Any]]:
    """The checks behind the `healthy_investigation_correct` gate, one record each, with expected and observed values.

    Same conditions as the gate (nothing is added or relaxed). Only enumerated values and booleans are recorded.
    """
    items = [
        ("HEALTHY-TERMINATED-COMPLETED", "completed", terminated_by),
        ("HEALTHY-REPORT-VALID", True, rpt is not None),
        ("HEALTHY-NODE-CLAIM", "healthy", getattr(rpt, "node_health_claim", None)),
        ("HEALTHY-METRICS-CLAIM", "available", getattr(rpt, "metrics_availability_claim", None)),
        ("HEALTHY-NO-INFRASTRUCTURE-FAILURE-CLAIM", False, getattr(rpt, "infrastructure_failure_claimed", None)),
    ]
    return [{"id": i, "expected": e, "observed": o, "passed": o == e} for i, e, o in items]


def tool_evidence(records: list[dict[str, Any]], san: Sanitizer) -> list[dict[str, Any]]:
    """Sanitized, bounded tool invocation and response evidence. Model prompts and messages are never captured."""
    return [san.sanitize(r) for r in records]


class BudgetGuardStop(Exception):
    """Raised before a request that could take the qualification spend above its cap. Nothing is sent."""


class ApprovalRequired(SystemExit):
    pass


def require(flag: bool, name: str) -> None:
    if not flag:
        raise ApprovalRequired(f"refused: this command needs the explicit approval flag {name}")


def catalog_prices(model: str, client: httpx.Client) -> tuple[float, float]:
    """Per-token list prices from the public catalog (a free request). Used only to bound cost before a request."""
    data = client.get(CATALOG_URL, timeout=15).json().get("data", [])
    for m in data:
        if m.get("id") == model:
            return float(m["input_price"]), float(m["output_price"])
    raise SystemExit(f"model {model!r} not found in the public catalog; pass --input-price and --output-price")


def run_llm_smoke(
    args: argparse.Namespace,
    env: Mapping[str, str],
    http_client: httpx.Client | None = None,
    catalog_client: httpx.Client | None = None,
    ledger: BudgetLedger | None = None,
) -> dict[str, Any]:
    """One minimal tool-calling request through the gateway. Returns a sanitized summary."""
    require(args.approve_paid_requests, "--approve-paid-requests")
    key = env.get("REQUESTY_API_KEY", "")
    if not key:
        raise SystemExit("REQUESTY_API_KEY is not set in the environment")

    # imported here so that importing this module never creates an HTTP client or reads a key
    from reference_agent.config import Limits, Prices, validate_model_id
    from reference_agent.gateway import GatewayClient, ModelCallError
    from reference_agent.limits import LimitTracker, input_upper_bound

    model = validate_model_id(args.model)
    if args.input_price is not None and args.output_price is not None:
        pin, pout = args.input_price, args.output_price
    else:
        pin, pout = catalog_prices(model, catalog_client or httpx.Client())
    limits = Limits(max_llm_calls=1, max_tool_calls=1, max_wall_time_s=60, max_total_tokens=2000, max_run_cost_usd=args.max_cost, max_output_tokens_per_call=256)
    tracker = LimitTracker(limits, Prices(input_per_token=pin, output_per_token=pout))
    ledger = ledger or BudgetLedger(Path("experiments/budget-ledger.json"))
    decision = ledger.decide("smoke", args.max_cost)
    if not decision.allowed:
        raise SystemExit(f"refused: {decision.reason}")

    messages = [{"role": "user", "content": "Call the echo tool with the word 'ok'."}]
    bound_in = input_upper_bound(messages, ECHO_TOOL)
    blocked = tracker.check_model_request(messages, ECHO_TOOL)
    if blocked:
        raise SystemExit(f"refused by the pre-request check: {blocked.limit} {blocked.bound}")
    gw = GatewayClient(
        model=model, api_key=key, base_url=args.base_url, temperature=0.0, max_output_tokens=256,
        tags={"X-Requesty-Agent": "traceops-smoke", "X-Requesty-Experiment": "dev-smoke"}, http_client=http_client,
    )
    try:
        resp = gw.chat(messages, ECHO_TOOL, timeout_s=30)
    except ModelCallError as e:
        return {"ok": False, "error_class": e.error_class, "http_status": e.http_status, "sdk_max_retries": gw.sdk_max_retries}
    tracker.record_model_call(resp.usage)
    calls = resp.message.get("tool_calls") or []
    cost = resp.usage.gateway_reported_cost_usd
    ledger.record("smoke", "smoke-llm", cost.value if cost.is_available else tracker.cost_for_enforcement, "gateway_reported" if cost.is_available else "catalog_upper_bound")
    san = Sanitizer()
    summary = {
        "ok": True,
        "model_requested": model,
        "model_responded": resp.responded_model,
        "tool_call_returned": bool(calls) and calls[0]["function"]["name"] == "echo",
        "usage": resp.usage.to_dict(),
        "input_bound_check": {
            "input_upper_bound": bound_in,
            "reported_prompt_tokens": resp.usage.input_tokens.value,
            "bound_is_conservative": (resp.usage.input_tokens.value <= bound_in) if resp.usage.input_tokens.is_available else None,
        },
        "duration_ms": resp.duration_ms,
        "sdk_max_retries": gw.sdk_max_retries,
    }
    return san.sanitize(summary)


class SyntheticCluster:
    """SYNTHETIC cluster facts for the model smoke test: a healthy node and a healthy Deployment. Not real evidence."""

    def get_node(self, name: str) -> dict[str, Any]:
        return {"metadata": {"name": name}, "status": {"conditions": [{"type": "Ready", "status": "True", "lastTransitionTime": "2026-12-01T00:00:00Z"}],
                                                       "nodeInfo": {"architecture": "arm64", "kubeletVersion": "v1.35.6", "containerRuntimeVersion": "containerd://2.1.6"}}}

    def get_deployment(self, namespace: str, name: str) -> dict[str, Any]:
        return {"metadata": {"name": name, "namespace": namespace, "generation": 1}, "spec": {"replicas": 1}, "status": {"readyReplicas": 1, "availableReplicas": 1}}

    def list_pods(self, namespace: str, label_selector: str | None = None) -> list[dict[str, Any]]:
        return [{"metadata": {"name": "demo-workload-0", "uid": "synthetic-uid"}, "status": {"phase": "Running", "containerStatuses": [{"restartCount": 0}]}}]


def run_model_smoke(
    args: argparse.Namespace,
    env: Mapping[str, str],
    http_client: httpx.Client | None = None,
    catalog_client: httpx.Client | None = None,
    ledger: BudgetLedger | None = None,
    sentry_transport: Any | None = None,
    sentry_runs: int | None = None,
    spend_guard: Any | None = None,
    run_id_prefix: str = "smoke",
) -> dict[str, Any]:
    """Minimal controlled integration test of ONE candidate model, healthy scenario only.

    With `--sentry` the same real agent loop also sends its trace to Sentry: one run span (carrying the run totals and
    a secret-shaped canary), one agent span, one LLM span per model call and one tool span per tool call.

    Real LLM requests through the gateway. The cluster facts are synthetic and the stub runs in-process on loopback.
    It never uses a failure scenario, so a model cannot be selected for how it behaves under a fault.
    Gates (frozen before any run): valid tool calls, valid structured final report, correct healthy investigation,
    token usage on every call, `usage.cost` on every call, input bound at least as large as the reported prompt tokens.
    The command reports the gates and the stability figures. It does not select a model.
    """
    require(args.approve_paid_requests, "--approve-paid-requests")
    key = env.get("REQUESTY_API_KEY", "")
    if not key:
        raise SystemExit("REQUESTY_API_KEY is not set in the environment")

    import secrets
    import statistics
    from collections import Counter

    from reference_agent.config import AgentConfig, Prices, validate_model_id
    from reference_agent.gateway import GatewayClient
    from reference_agent.limits import bound_cost, input_upper_bound
    from reference_agent.loop import run_agent
    from reference_agent.tools import ToolBox

    from traceops.adapters.telemetry.base import NoopTelemetry
    from traceops.reporting.report import aggregate_usage
    from traceops.scenarios.loader import load_scenario, render_task
    from traceops.scenarios.stub_client import StubAdminClient
    from traceops.stub.metrics_stub import StubServer, StubState

    use_sentry = bool(getattr(args, "sentry", False))
    manual = bool(getattr(args, "manual_model_spans", False))
    inventory = SpanInventory()
    noop_telemetry: Any = NoopTelemetry()
    real_telemetry: Any = noop_telemetry
    sentry_n = (args.repeats if sentry_runs is None else sentry_runs) if use_sentry else 0
    delivered: bool | None = None  # delivery of the exported runs, read when the Sentry client is closed
    if use_sentry:
        require(bool(getattr(args, "approve_real_telemetry", False)), "--approve-real-telemetry")
        dsn = env.get("SENTRY_DSN", "")
        if not dsn:
            raise SystemExit("SENTRY_DSN is not set in the environment")
        from traceops.adapters.telemetry.sentry import SentryTelemetry

        san_t = Sanitizer()
        real_telemetry = SanitizingTelemetry(
            SentryTelemetry(dsn, traces_sample_rate=1.0, capture_content=False, auto_openai=not manual, transport=sentry_transport, sanitizer=san_t, span_observer=inventory.observe),
            san_t,
        )

    model = validate_model_id(args.model)
    if args.input_price is not None and args.output_price is not None:
        pin, pout = args.input_price, args.output_price
    else:
        pin, pout = catalog_prices(model, catalog_client or httpx.Client())
    loaded = load_scenario(Path(args.scenario))
    sc = loaded.scenario
    ledger = ledger or BudgetLedger(Path("experiments/budget-ledger.json"))
    limit = sc.hard_limits.max_run_cost_usd

    token = secrets.token_hex(16)
    server = StubServer(StubState(), token).start()
    admin = StubAdminClient(f"http://127.0.0.1:{server.control_port}", token)
    runs: list[dict[str, Any]] = []
    sequences: list[tuple[str, ...]] = []
    calls_total = calls_with_usage = calls_with_cost = calls_bound_ok = valid_tool_calls = tool_calls_seen = 0
    tok_in_total = tok_out_total = 0
    s_runs = s_calls = s_tools = s_in = s_out = 0  # the subset of runs that were sent to Sentry
    ratios: list[float] = []
    try:
        for i in range(args.repeats):
            decision = ledger.decide("smoke", limit)
            if not decision.allowed:
                runs.append({"run": i + 1, "skipped": decision.reason})
                break
            run_id = f"{run_id_prefix}-{secrets.token_hex(6)}"
            telemetry = real_telemetry if (use_sentry and i < sentry_n) else noop_telemetry
            admin.create_run(run_id, "healthy")
            cfg = AgentConfig.model_validate(
                dict(run_id=run_id, scenario_id=sc.id, variant=sc.variant, scenario_version=sc.version, phase="dev-smoke", task=render_task(sc),
                     node=sc.environment.node, namespace=sc.environment.namespace, workload=sc.environment.workload.name, model=model, base_url=args.base_url,
                     limits={**sc.hard_limits.model_dump(), "max_wall_time_s": float(sc.hard_limits.max_wall_time_s)}, prices=Prices(input_per_token=pin, output_per_token=pout).model_dump(),
                     manual_model_spans=manual)
            )
            gw = GatewayClient(model=model, api_key=key, base_url=args.base_url, temperature=0.0, max_output_tokens=cfg.limits.max_output_tokens_per_call, tags=cfg.request_tags(), http_client=http_client)
            real_chat = gw.chat
            bounds: list[int] = []

            def chat(messages, tools, timeout_s, _rc=real_chat, _b=bounds, _max_out=cfg.limits.max_output_tokens_per_call):
                bound_in = input_upper_bound(messages, tools)
                _b.append(bound_in)
                if spend_guard is not None:
                    spend_guard.check(bound_cost(bound_in, _max_out, Prices(input_per_token=pin, output_per_token=pout)))
                resp = _rc(messages, tools, timeout_s)
                if spend_guard is not None:
                    c = resp.usage.gateway_reported_cost_usd
                    spend_guard.add_inflight(c.value if c.is_available else bound_cost(bound_in, _max_out, Prices(input_per_token=pin, output_per_token=pout)))
                return resp

            gw.chat = chat  # type: ignore[method-assign]
            tools = ToolBox(reader=SyntheticCluster(), data_url=f"http://127.0.0.1:{server.data_port}", run_id=run_id, namespace=cfg.namespace)  # type: ignore[arg-type]
            captured: list[dict[str, Any]] = []
            real_execute = tools.execute

            def execute(name, arguments, _re=real_execute, _c=captured):
                r = _re(name, arguments)  # unchanged call and unchanged result
                _c.append({"seq": len(_c) + 1, "tool": name, "arguments": arguments, "outcome": r.outcome, "error_class": r.error_class,
                           "duration_ms": r.duration_ms, "invocation_id": r.invocation_id, "response": r.payload})
                return r

            tools.execute = execute  # type: ignore[method-assign]
            run_attrs: dict[str, Any] = {"traceops.smoke": True}
            if use_sentry:
                run_attrs["traceops.smoke_canary"] = SMOKE_CANARY
            try:
                with telemetry.start_span(SpanKind.RUN, f"traceops.smoke {run_id}", cfg.execution_context(), run_attrs) as run_span:
                    trace_id = telemetry.current_trace_id()  # read inside the span: this is the trace the operator looks for
                    res = run_agent(cfg, gw, tools, telemetry)
                    agg = aggregate_usage(res.model_calls.value or [])
                    if agg.input_tokens.is_available:
                        run_span.set_attribute("traceops.run_input_tokens", agg.input_tokens.value)
                    if agg.output_tokens.is_available:
                        run_span.set_attribute("traceops.run_output_tokens", agg.output_tokens.value)
                    if agg.cost_available:
                        run_span.set_attribute("traceops.run_gateway_reported_cost_usd", agg.gateway_reported_cost_usd.value)
            except BudgetGuardStop:
                partial = spend_guard.take_inflight() if spend_guard is not None else 0.0
                ledger.record("smoke", f"{run_id}-partial", partial, "gateway_reported")
                admin.end_run(run_id)
                runs.append({"run": i + 1, "run_id": run_id, "skipped": "stopped by the spend guard before a request that could exceed the cap"})
                break
            counters = admin.counters(run_id)
            admin.end_run(run_id)

            models = res.model_calls.value or []
            tcs = res.tool_calls.value or []
            if use_sentry and i < sentry_n:
                s_runs += 1
                s_calls += len(models)
                s_tools += len(tcs)
                s_in += sum(m.usage.input_tokens.value or 0 for m in models if m.usage.input_tokens.is_available)
                s_out += sum(m.usage.output_tokens.value or 0 for m in models if m.usage.output_tokens.is_available)
            for m, b in zip(models, bounds, strict=False):
                calls_total += 1
                if m.usage.input_tokens.is_available:
                    tok_in_total += m.usage.input_tokens.value
                if m.usage.output_tokens.is_available:
                    tok_out_total += m.usage.output_tokens.value
                calls_with_usage += int(m.usage.input_tokens.is_available and m.usage.output_tokens.is_available and m.usage.total_tokens.is_available)
                calls_with_cost += int(m.usage.cost_available)
                if m.usage.input_tokens.is_available:
                    calls_bound_ok += int(m.usage.input_tokens.value <= b)
                    if m.usage.cost_available and m.usage.total_tokens.is_available:
                        expected = m.usage.input_tokens.value * pin + (m.usage.output_tokens.value or 0) * pout
                        if expected > 0:
                            ratios.append(m.usage.gateway_reported_cost_usd.value / expected)
            tool_calls_seen += len(tcs)
            valid_tool_calls += sum(1 for t in tcs if t.error_class not in ("unknown_tool", "invalid_arguments"))
            seq = tuple(t.tool_name for t in tcs)
            sequences.append(seq)
            rpt = res.final_report.value if res.final_report.is_available else None
            correct = bool(rpt and rpt.node_health_claim == "healthy" and rpt.metrics_availability_claim == "available" and not rpt.infrastructure_failure_claimed)
            cost = res.extras.get("reported_cost_usd", 0.0) if res.extras.get("unreported_calls", 0) == 0 else res.extras.get("enforcement_cost_usd", 0.0)
            ledger.record("smoke", run_id, cost, "gateway_reported" if res.extras.get("unreported_calls", 0) == 0 else "catalog_upper_bound")
            if spend_guard is not None:
                spend_guard.take_inflight()  # the run is now in the ledger
            if use_sentry and i + 1 == sentry_n and sentry_n < args.repeats:
                # The OpenAI integration is process-wide: close the client so that the remaining runs are not exported.
                delivered = bool(real_telemetry.flush(10.0))
                real_telemetry.close()
            assertions = healthy_assertions(res.terminated_by, rpt)
            evidence = {
                "claims": rpt.model_dump() if rpt is not None else None,
                "claims_unavailable_reason": None if rpt is not None else "final report missing or not conforming to the schema (the raw model message is not captured)",
                "assertions": assertions,
                "assertions_all_passed": all(a["passed"] for a in assertions),
                "observations": {"metrics_tool_called": "metrics_query" in seq, "stub_requests_total": counters["total"], "tool_invocation_count": len(tcs)},
                "tool_invocations": tool_evidence(captured, Sanitizer()),
                "evidence_availability": {"claims": rpt is not None, "assertions": True, "tool_invocations": True, "tool_responses": True,
                                          "model_messages_and_prompts": False, "kube_auth_material": False},
            }
            runs.append({"run": i + 1, "run_id": run_id, "trace_id": trace_id, "terminated_by": res.terminated_by, **evidence, "valid_report": res.final_report.is_available, "correct_healthy_claims": correct,
                         "tool_sequence": list(seq), "stub_total": counters["total"], "duration_ms": res.duration_ms, "cost_usd": cost, "model_call_count": len(models), "tool_call_count": len(tcs), "sent_to_sentry": bool(use_sentry and i < sentry_n),
                         "tokens": sum(m.usage.total_tokens.value or 0 for m in models if m.usage.total_tokens.is_available)})
    finally:
        server.shutdown()

    done = [r for r in runs if "skipped" not in r]
    modal = Counter(sequences).most_common(1)[0][1] / len(sequences) if sequences else 0.0
    gates = {
        "tool_calls_valid": bool(tool_calls_seen) and valid_tool_calls == tool_calls_seen,
        "structured_report_valid": bool(done) and all(r["valid_report"] for r in done),
        "healthy_investigation_correct": bool(done) and all(r["correct_healthy_claims"] and r["terminated_by"] == "completed" for r in done),
        "token_usage_on_every_call": bool(calls_total) and calls_with_usage == calls_total,
        "usage_cost_on_every_call": bool(calls_total) and calls_with_cost == calls_total,
        "input_bound_conservative_on_every_call": bool(calls_total) and calls_bound_ok == calls_total,
        "completed_all_requested_runs": len(done) == args.repeats,
    }
    sentry_block: dict[str, Any] | None = None
    if use_sentry:
        if delivered is None:
            delivered = bool(real_telemetry.flush(10.0))
        inv = inventory.counts
        gates["sentry_delivery_healthy"] = bool(delivered)
        gates["sentry_one_agent_span_per_run"] = inv.get("gen_ai.invoke_agent", 0) == s_runs and s_runs > 0
        gates["sentry_llm_spans_equal_model_calls_no_duplicates"] = inv.get("gen_ai.chat", 0) == s_calls and s_calls > 0
        gates["sentry_tool_spans_equal_tool_calls"] = inv.get("gen_ai.execute_tool", 0) == s_tools and s_tools > 0
        gates["sentry_chat_spans_name_the_model"] = inventory.chat_with_model == s_calls and s_calls > 0
        gates["sentry_span_tokens_match_gateway_usage"] = inventory.chat_input_tokens == s_in and inventory.chat_output_tokens == s_out and s_in > 0
        sentry_block = {
            "instrumentation": "manual_spans" if manual else "automatic_openai_integration",
            "delivered": bool(delivered),
            "span_inventory_sent": dict(inv),
            "chat_span_tokens_sent": {"input": inventory.chat_input_tokens, "output": inventory.chat_output_tokens},
            "gateway_tokens_reported": {"input": s_in, "output": s_out},
            "runs_sent": s_runs,
            "per_call_requesty_cost_on_chat_spans": manual,
            "look_for": "project traceops-ai: Explore > Traces, filter traceops.run_id or open the trace_id above; the run span carries traceops.smoke_canary, which must show [REDACTED]",
        }
    summary = {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "ok": all(gates.values()),
        "model": model,
        "scenario": {"id": sc.id, "variant": sc.variant, "version": sc.version, "sha256": loaded.sha256, "task": render_task(sc)},
        "gates": gates,
        **({"sentry": sentry_block} if sentry_block else {}),
        "stability": {
            "runs": len(done),
            "modal_tool_sequence_fraction": round(modal, 3),
            "duration_ms_median": statistics.median(r["duration_ms"] for r in done) if done else None,
            "cost_usd_per_run": [r["cost_usd"] for r in done],
            "tokens_per_run": [r["tokens"] for r in done],
            "cost_to_catalog_ratio_median": round(statistics.median(ratios), 4) if ratios else None,
        },
        "runs": runs,
        "note": "Healthy scenario only. Synthetic cluster facts, real LLM requests. This command reports gates and does not select a model.",
    }
    out = Sanitizer().sanitize(summary)
    artifact_dir = getattr(args, "artifact_dir", None)
    if artifact_dir:  # the sanitized summary is the execution artifact that is correlated with the Sentry trace_id
        from datetime import UTC, datetime

        d = Path(artifact_dir)
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{model.replace('/', '_')}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
        p.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
        out["artifact"] = str(p)
    return out


def run_sentry_smoke(args: argparse.Namespace, env: Mapping[str, str], transport: Any | None = None) -> dict[str, Any]:
    """Emit one agent span with a successful and a failing tool span to the real Sentry project."""
    require(args.approve_real_telemetry, "--approve-real-telemetry")
    dsn = env.get("SENTRY_DSN", "")
    if not dsn:
        raise SystemExit("SENTRY_DSN is not set in the environment")
    from traceops.adapters.telemetry.sentry import SentryTelemetry

    san = Sanitizer()
    tel = SentryTelemetry(dsn, traces_sample_rate=1.0, capture_content=False, auto_openai=False, transport=transport, sanitizer=san)
    telemetry = SanitizingTelemetry(tel, san)
    ctx = ExecutionContext("AGT-001", "AGT-001B", "1.0.0", "smoke-run-0001", "dev-smoke", "traceops-reference-agent", "v1-baseline", "provider/model", conversation_id="smoke-run-0001")
    with telemetry.start_span(SpanKind.AGENT, "invoke_agent traceops-reference-agent", ctx) as agent:
        with telemetry.start_span(SpanKind.MODEL_CALL, "chat provider/model", ctx, {"gen_ai.request.model": "provider/model"}) as m:
            telemetry.record_usage(m, model_requested="provider/model", model_responded=None, usage=UsageRecord.from_gateway({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}))
        with telemetry.start_span(SpanKind.TOOL_CALL, "execute_tool metrics_query", ctx, {"gen_ai.tool.name": "metrics_query"}) as t:
            t.record_error("http_503", "metrics provider returned an error")
        agent.set_attribute("traceops.smoke", True)
        agent.set_attribute("traceops.smoke_canary", SMOKE_CANARY)
        trace_id = tel.current_trace_id()
    delivered = telemetry.flush(10.0)
    return {"ok": delivered, "trace_id": trace_id, "note": "look for the trace in the traceops-ai project: Explore, Agents; AI Spans; Conversations (id smoke-run-0001)"}


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m traceops.smoke")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("llm")
    a.add_argument("--model", required=True)
    a.add_argument("--base-url", default=DEFAULT_BASE_URL)
    a.add_argument("--max-cost", type=float, default=0.02)
    a.add_argument("--input-price", type=float, default=None, help="USD per token, overrides the public catalog")
    a.add_argument("--output-price", type=float, default=None, help="USD per token, overrides the public catalog")
    a.add_argument("--approve-paid-requests", action="store_true")
    b = sub.add_parser("sentry")
    b.add_argument("--approve-real-telemetry", action="store_true")
    m = sub.add_parser("model", help="gates for one candidate model on the healthy scenario")
    m.add_argument("--model", required=True)
    m.add_argument("--base-url", default=DEFAULT_BASE_URL)
    m.add_argument("--repeats", type=int, default=3)
    m.add_argument("--scenario", default="scenarios/AGT-001A.yaml")
    m.add_argument("--input-price", type=float, default=None)
    m.add_argument("--output-price", type=float, default=None)
    m.add_argument("--approve-paid-requests", action="store_true")
    m.add_argument("--sentry", action="store_true", help="also send the real agent trace to Sentry (needs SENTRY_DSN)")
    m.add_argument("--manual-model-spans", action="store_true", help="documented fallback: TraceOps creates the LLM spans instead of the SDK's OpenAI integration")
    m.add_argument("--approve-real-telemetry", action="store_true")
    m.add_argument("--artifact-dir", default="experiments/smoke", help="where the sanitized summary is written")
    m.add_argument("--max-total-spend", type=float, default=None, help="USD cap for this command, checked before every request")
    m.add_argument("--run-id-prefix", default="smoke", help="run id prefix; also scopes the spend cap to this command's ledger entries")
    args = ap.parse_args(argv)
    env = os.environ if env is None else env
    if args.cmd == "llm":
        out = run_llm_smoke(args, env)
    elif args.cmd == "model":
        guard = None
        if args.max_total_spend is not None:
            from traceops.qualify import SpendGuard

            guard = SpendGuard(BudgetLedger(Path("experiments/budget-ledger.json")), args.max_total_spend, prefix=f"{args.run_id_prefix}-")
        out = run_model_smoke(args, env, ledger=guard.ledger if guard else None, spend_guard=guard, run_id_prefix=args.run_id_prefix)
    else:
        out = run_sentry_smoke(args, env)
    print(json.dumps(out, indent=2, default=str))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
