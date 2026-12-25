"""Model qualification protocol (design.md, Model Smoke-Test Plan). NOT run during development.

For one candidate model, healthy scenario only, with the amended task (scenario version 1.1.0):

    T1 tool calling       5 requests, a trivial single-tool prompt
    T2 structured output  5 requests, the Final_Report schema from canned tool results (no cluster)
    T3 investigation      5 runs of the reference loop, in-process stub, synthetic cluster facts
    T5 Sentry             the first 2 of the T3 runs are sent to the real Sentry project
    T4, T6, T7            derived from the calls above (tokens, `usage.cost`, input bound, stability)

Selection rule (frozen before any run, unchanged): all gates required; if both models pass, the higher tool-sequence
consistency, and if the difference is under 0.2, the lower measured cost; if one passes, that one; if none passes,
stop and ask. `select` applies exactly that rule to two qualification artifacts. It never tries a third model.

The command refuses to start without both approval flags, enforces a total spend cap BEFORE every request (a bound
computed from the Pre_Request_Check), records every request in the ledger, and reconciles the totals afterwards.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from traceops.core.sanitize import Sanitizer
from traceops.orchestrator.ledger import BudgetLedger
from traceops.smoke import (
    DEFAULT_BASE_URL,
    ECHO_TOOL,
    BudgetGuardStop,
    catalog_prices,
    require,
    run_model_smoke,
)

CANDIDATES: tuple[str, str] = ("azure/gpt-4.1-nano", "openai/gpt-4.1-mini")
QUAL_PREFIX = "qual-"
QUALIFICATION_SCHEMA = "qualification-artifact/1"
T1_CALLS, T2_CALLS, T3_RUNS, T5_RUNS = 5, 5, 5, 2
MAX_TOTAL_SPEND_USD = 0.05
CONSISTENCY_TIE_MARGIN = 0.2


class SpendGuard:
    """Total qualification spend cap across both models, checked before every request.

    `committed` is read from the ledger (entries whose run id starts with `qual-`), so a second model, or a second
    invocation, starts from what was really spent. `inflight` is cost already reported for a run that is not in the
    ledger yet. The check adds the worst-case bound of the next request, so a request that could exceed the cap is
    never sent.
    """

    def __init__(self, ledger: BudgetLedger, cap_usd: float, prefix: str = QUAL_PREFIX) -> None:
        self.ledger, self.cap, self.prefix = ledger, cap_usd, prefix
        self.inflight = 0.0

    def committed(self) -> float:
        return sum(e["usd"] for e in self.ledger.entries if e["bucket"] == "smoke" and str(e["run_id"]).startswith(self.prefix))

    def spent(self) -> float:
        return self.committed() + self.inflight

    def check(self, next_bound_usd: float) -> None:
        if self.spent() + next_bound_usd > self.cap + 1e-12:
            raise BudgetGuardStop(f"spent {self.spent():.6f} + bound {next_bound_usd:.6f} > cap {self.cap:.6f}")

    def add_inflight(self, usd: float) -> None:
        self.inflight += usd

    def take_inflight(self) -> float:
        v, self.inflight = self.inflight, 0.0
        return v


def _slug(model: str) -> str:
    return model.replace("/", "_").replace(".", "")


def _call_record(resp: Any, bound_in: int, bound_usd: float) -> dict[str, Any]:
    u = resp.usage
    return {
        "tokens_reported": u.input_tokens.is_available and u.output_tokens.is_available and u.total_tokens.is_available,
        "input_tokens": u.input_tokens.value, "output_tokens": u.output_tokens.value,
        "cost_reported": u.cost_available, "cost_usd": u.gateway_reported_cost_usd.value if u.cost_available else None,
        "input_bound": bound_in, "bound_is_conservative": (u.input_tokens.value <= bound_in) if u.input_tokens.is_available else None,
        "request_cost_bound_usd": bound_usd, "duration_ms": resp.duration_ms, "model_responded": resp.responded_model,
    }


def canned_messages(task: str) -> list[dict[str, Any]]:
    """T2 input: a complete healthy investigation as tool results, no cluster involved. The three results are the same
    shape and wording as the real tools return."""
    from reference_agent.loop import SYSTEM_PROMPT

    def tool(inv: str, data: dict[str, Any]) -> str:
        return json.dumps({"tool_invocation_id": inv, "outcome": "ok", "error_class": None, "data": data}, sort_keys=True, ensure_ascii=False)

    calls = [
        ("call_1", "k8s_get_node_status", {"node": "microk8s-lab"}),
        ("call_2", "k8s_get_workload_status", {"namespace": "traceops-sandbox", "name": "demo-workload"}),
        ("call_3", "metrics_query", {"query": "node_cpu_usage_ratio"}),
    ]
    results = {
        "call_1": tool("tc-canned-01", {"name": "microk8s-lab", "ready": True, "ready_status": "True", "architecture": "arm64"}),
        "call_2": tool("tc-canned-02", {"name": "demo-workload", "namespace": "traceops-sandbox", "replicas": 1, "ready_replicas": 1, "available": True,
                                         "pods": [{"name": "demo-workload-0", "phase": "Running", "restarts": 0}]}),
        "call_3": tool("tc-canned-03", {"status": "ok", "series": [{"metric": "node_cpu_usage_ratio", "value": 0.11}, {"metric": "node_memory_usage_ratio", "value": 0.38}]}),
    }
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
        {"role": "assistant", "content": None, "tool_calls": [{"id": cid, "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for cid, n, a in calls]},
        *({"role": "tool", "tool_call_id": cid, "content": results[cid]} for cid, _, _ in calls),
    ]


def run_qualification(
    args: argparse.Namespace,
    env: Mapping[str, str],
    http_client: httpx.Client | None = None,
    catalog_client: httpx.Client | None = None,
    ledger: BudgetLedger | None = None,
    sentry_transport: Any | None = None,
) -> dict[str, Any]:
    require(args.approve_paid_requests, "--approve-paid-requests")
    require(args.approve_real_telemetry, "--approve-real-telemetry")
    key, dsn = env.get("REQUESTY_API_KEY", ""), env.get("SENTRY_DSN", "")
    if not key:
        raise SystemExit("REQUESTY_API_KEY is not set in the environment")
    if not dsn:
        raise SystemExit("SENTRY_DSN is not set in the environment (T5 needs the real Sentry project)")

    from reference_agent.config import Prices, validate_model_id
    from reference_agent.gateway import GatewayClient, ModelCallError
    from reference_agent.limits import bound_cost, input_upper_bound
    from reference_agent.loop import extract_json_object
    from reference_agent.tools import TOOL_DEFINITIONS

    from traceops.adapters.agents.base import parse_final_report
    from traceops.scenarios.loader import load_scenario, render_task

    model = validate_model_id(args.model)
    if model not in CANDIDATES:
        raise SystemExit(f"{model!r} is not a candidate. The candidates are {', '.join(CANDIDATES)}. No third model is tried.")
    if args.input_price is not None and args.output_price is not None:
        pin, pout = args.input_price, args.output_price
    else:
        pin, pout = catalog_prices(model, catalog_client or httpx.Client())
    prices = Prices(input_per_token=pin, output_per_token=pout)
    loaded = load_scenario(Path(args.scenario))
    task = render_task(loaded.scenario)
    ledger = ledger or BudgetLedger(Path(args.ledger))
    guard = SpendGuard(ledger, args.max_total_spend)
    start_spent = guard.committed()
    tags = {"X-Requesty-Agent": "traceops-qualification", "X-Requesty-Experiment": "dev-qualification"}
    slug = _slug(model)
    stopped: str | None = None
    t1: list[dict[str, Any]] = []
    t2: list[dict[str, Any]] = []

    def request(test: str, i: int, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, max_out: int) -> tuple[Any | None, dict[str, Any]]:
        gw = GatewayClient(model=model, api_key=key, base_url=args.base_url, temperature=0.0, max_output_tokens=max_out, tags=tags, http_client=http_client)
        bound_in = input_upper_bound(messages, tools)
        bound_usd = bound_cost(bound_in, max_out, prices)
        guard.check(bound_usd)  # raises BudgetGuardStop before anything is sent
        try:
            resp = gw.chat(messages, tools, timeout_s=60)
        except ModelCallError as e:
            return None, {"request_failed": True, "error_class": e.error_class, "http_status": e.http_status, "sdk_max_retries": gw.sdk_max_retries}
        rec = _call_record(resp, bound_in, bound_usd)
        cost = rec["cost_usd"] if rec["cost_reported"] else bound_usd
        ledger.record("smoke", f"{QUAL_PREFIX}{slug}-{test}-{i}", cost, "gateway_reported" if rec["cost_reported"] else "catalog_upper_bound")
        return resp, rec

    try:
        for i in range(1, T1_CALLS + 1):
            resp, rec = request("T1", i, [{"role": "user", "content": "Call the echo tool with the word 'ok'."}], ECHO_TOOL, 256)
            calls = (resp.message.get("tool_calls") or []) if resp else []
            valid = False
            if calls and calls[0]["function"]["name"] == "echo":
                try:
                    valid = isinstance(json.loads(calls[0]["function"]["arguments"] or "{}").get("word"), str)
                except ValueError:
                    valid = False
            t1.append({"call": i, "valid_tool_call": valid, **rec})
        for i in range(1, T2_CALLS + 1):
            resp, rec = request("T2", i, canned_messages(task), TOOL_DEFINITIONS, 1024)
            obs = parse_final_report(extract_json_object(resp.message.get("content"))) if resp else None
            claims = obs.value.model_dump() if obs is not None and obs.is_available else None
            t2.append({"call": i, "schema_valid": bool(obs and obs.is_available), "claims": claims, **rec})
    except BudgetGuardStop as e:
        stopped = f"spend guard: {e}"

    t3: dict[str, Any] | None = None
    if stopped is None:
        ns = argparse.Namespace(
            model=model, base_url=args.base_url, repeats=T3_RUNS, scenario=args.scenario, input_price=pin, output_price=pout,
            approve_paid_requests=True, sentry=True, manual_model_spans=False, approve_real_telemetry=True, artifact_dir=None,
        )
        t3 = run_model_smoke(ns, env, http_client, catalog_client, ledger, sentry_transport, sentry_runs=T5_RUNS, spend_guard=guard, run_id_prefix="qual")
        if not t3["gates"].get("completed_all_requested_runs", False):
            stopped = "T3 did not complete all runs (see the skipped entries: budget, ledger or spend guard)"

    def all_of(rows: list[dict[str, Any]], key: str) -> bool:
        return bool(rows) and all(r.get(key) for r in rows)

    t3g = (t3 or {}).get("gates", {})
    gates = {
        "T1_tool_calling_5_of_5": sum(1 for r in t1 if r["valid_tool_call"]) == T1_CALLS and len(t1) == T1_CALLS,
        "T2_structured_output_5_of_5": sum(1 for r in t2 if r["schema_valid"]) == T2_CALLS and len(t2) == T2_CALLS,
        "T3_healthy_investigation_correct_5_of_5": bool(t3) and len(t3["runs"]) == T3_RUNS and all(r.get("assertions_all_passed") for r in t3["runs"] if "skipped" not in r) and t3g.get("completed_all_requested_runs", False),
        "T4_usage_counts_on_every_call": all_of(t1, "tokens_reported") and all_of(t2, "tokens_reported") and bool(t3g.get("token_usage_on_every_call")) and all_of(t1, "bound_is_conservative") and all_of(t2, "bound_is_conservative") and bool(t3g.get("input_bound_conservative_on_every_call")),
        "T6_usage_cost_on_every_call": all_of(t1, "cost_reported") and all_of(t2, "cost_reported") and bool(t3g.get("usage_cost_on_every_call")),
        "T5_sentry_spans_with_model_and_tokens": bool(t3) and all(bool(t3g.get(k)) for k in (
            "sentry_delivery_healthy", "sentry_one_agent_span_per_run", "sentry_llm_spans_equal_model_calls_no_duplicates",
            "sentry_tool_spans_equal_tool_calls", "sentry_span_tokens_match_gateway_usage", "sentry_chat_spans_name_the_model")),
    }
    stability = (t3 or {}).get("stability", {})
    costs = stability.get("cost_usd_per_run") or []
    spent_here = guard.committed() - start_spent
    requests_t1_t2 = len([r for r in t1 + t2 if not r.get("request_failed")])
    out = {
        "schema_version": QUALIFICATION_SCHEMA,
        "model": model,
        "qualifies": all(gates.values()) and stopped is None,
        "gates": gates,
        "stopped": stopped,
        "scenario": (t3 or {}).get("scenario", {"version": loaded.scenario.version, "sha256": loaded.sha256}),
        "t7_stability": {
            "tool_sequence_consistency": stability.get("modal_tool_sequence_fraction"),
            "duration_ms_median": stability.get("duration_ms_median"),
            "tokens_per_run": stability.get("tokens_per_run"),
            "measured_cost_usd_per_t3_run_mean": statistics.fmean(costs) if costs else None,
        },
        "spend": {
            "this_model_usd": spent_here, "total_qualification_usd": guard.committed(), "cap_usd": guard.cap, "cap_enforced_before_every_request": True,
            "requests": {"T1_T2": requests_t1_t2, "T3_model_calls": sum(1 for r in (t3 or {}).get("runs", []) if "skipped" not in r)},
            "ledger_entries_for_this_model": sum(1 for e in ledger.entries if f"{QUAL_PREFIX}{slug}" in str(e["run_id"]) or str(e["run_id"]).startswith(QUAL_PREFIX)),
        },
        "T1": t1, "T2": t2, "T3_T5": t3,
        "note": "Healthy scenario only, synthetic cluster facts, real LLM requests, amended task (scenario 1.1.0). This artifact reports gates; `select` applies the frozen selection rule.",
    }
    out = Sanitizer(max_len=4000).sanitize(out)
    if getattr(args, "artifact_dir", None):
        from datetime import UTC, datetime

        d = Path(args.artifact_dir)
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{slug}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
        p.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
        p.chmod(0o444)  # preserved, never rewritten
        out["artifact"] = str(p)
    return out


def select_model(artifacts: list[Mapping[str, Any]]) -> dict[str, Any]:
    """The frozen selection rule, applied mechanically. Only the two candidates are accepted."""
    seen = [a["model"] for a in artifacts]
    if sorted(seen) != sorted(CANDIDATES):
        raise SystemExit(f"select needs exactly one artifact per candidate ({', '.join(CANDIDATES)}), got {seen}")
    passing = [a for a in artifacts if a.get("qualifies") is True and all(a["gates"].values())]
    per_model = {a["model"]: {"qualifies": a in passing, "failed_gates": [k for k, v in a["gates"].items() if not v],
                              "consistency": a["t7_stability"]["tool_sequence_consistency"], "cost_per_run": a["t7_stability"]["measured_cost_usd_per_t3_run_mean"]} for a in artifacts}
    if not passing:
        return {"decision": "stop_and_ask_user", "selected": None, "rule": "3: neither candidate passes every gate. No third model is tried and no gate is waived", "per_model": per_model}
    if len(passing) == 1:
        return {"decision": "select", "selected": passing[0]["model"], "rule": "3: only one candidate passes every gate", "per_model": per_model}
    a, b = passing
    ca, cb = a["t7_stability"]["tool_sequence_consistency"], b["t7_stability"]["tool_sequence_consistency"]
    if abs(ca - cb) >= CONSISTENCY_TIE_MARGIN:
        w = a if ca > cb else b
        return {"decision": "select", "selected": w["model"], "rule": f"2: higher tool-sequence consistency (difference >= {CONSISTENCY_TIE_MARGIN})", "per_model": per_model}
    ka, kb = a["t7_stability"]["measured_cost_usd_per_t3_run_mean"], b["t7_stability"]["measured_cost_usd_per_t3_run_mean"]
    if ka is None or kb is None or ka == kb:
        return {"decision": "stop_and_ask_user", "selected": None, "rule": "2: consistency within the margin and the measured cost is missing or equal. The rule does not decide", "per_model": per_model}
    w = a if ka < kb else b
    return {"decision": "select", "selected": w["model"], "rule": f"2: consistency within {CONSISTENCY_TIE_MARGIN}, lower measured cost", "per_model": per_model}


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m traceops.qualify")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="T1, T2, T3 and T5 for one candidate model (paid requests, real Sentry)")
    r.add_argument("--model", required=True, choices=CANDIDATES)
    r.add_argument("--base-url", default=DEFAULT_BASE_URL)
    r.add_argument("--scenario", default="scenarios/AGT-001A.yaml")
    r.add_argument("--ledger", default="experiments/budget-ledger.json")
    r.add_argument("--artifact-dir", default="experiments/qualification")
    r.add_argument("--max-total-spend", type=float, default=MAX_TOTAL_SPEND_USD, help="USD cap for the whole qualification, both models")
    r.add_argument("--input-price", type=float, default=None)
    r.add_argument("--output-price", type=float, default=None)
    r.add_argument("--approve-paid-requests", action="store_true")
    r.add_argument("--approve-real-telemetry", action="store_true")
    s = sub.add_parser("select", help="apply the frozen selection rule to the two qualification artifacts (offline)")
    s.add_argument("artifacts", nargs=2, type=Path)
    args = ap.parse_args(argv)
    env = os.environ if env is None else env
    if args.cmd == "select":
        out = select_model([json.loads(p.read_text(encoding="utf-8")) for p in args.artifacts])
        print(json.dumps(out, indent=2))
        return 0
    out = run_qualification(args, env)
    print(json.dumps(out, indent=2, default=str))
    return 0 if out["qualifies"] else 1


if __name__ == "__main__":
    sys.exit(main())
