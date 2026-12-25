"""Reference agent: model id validation (P32), tags (P33), gateway without hidden retries, tools (P11, P41),
safety limits and the pre-request check (P10), final report validation (P12)."""

from __future__ import annotations

import json
import string
from typing import Any

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from reference_agent.config import validate_model_id
from reference_agent.gateway import ModelCallError
from reference_agent.limits import LimitTracker, bound_cost, input_upper_bound
from reference_agent.loop import extract_json_object, run_agent
from reference_agent.tools import TOOL_DEFINITIONS, ToolBox

from tests.fixtures.fakes import (
    FakeClusterReader,
    RecordingTelemetry,
    ScriptedLLM,
    chat_response,
    final_report_json,
)
from tests.helpers import LIMITS, PRICES, RUN_ID, make_cfg, make_gateway, make_toolbox
from traceops.adapters.agents.base import FinalReport, parse_final_report
from traceops.adapters.telemetry.base import NoopTelemetry, SpanKind
from traceops.core.constants import TOOL_NAMES
from traceops.core.types import Availability

pytestmark = pytest.mark.synthetic


# ---- Property 32: model identifiers must be provider-pinned ---------------------------------------------------------
@pytest.mark.parametrize("ok", ["azure/gpt-4.1-nano", "openai/gpt-4.1-mini", "deepinfra/deepseek-v4-flash-0424", "azure/gpt-4.1-nano@eastus2"])
def test_provider_pinned_models_are_accepted(ok):
    assert validate_model_id(ok) == ok


@pytest.mark.parametrize("bad", ["gpt-4.1-nano", "claude-fable-5", "policy/my-chain", "", "/model", "provider/", "UPPER/model", "a b/c"])
def test_bare_names_and_policies_are_rejected(bad):
    with pytest.raises(ValueError):
        validate_model_id(bad)


@settings(max_examples=200)
@given(st.text(max_size=30))
def test_a_model_id_without_a_slash_or_with_policy_prefix_is_never_accepted(s):
    if "/" not in s:
        with pytest.raises(ValueError):
            validate_model_id(s)
    with pytest.raises(ValueError):
        validate_model_id("policy/" + s)


# ---- Property 33: request tags carry only allowlisted identifiers ------------------------------------------------------
@settings(max_examples=100)
@given(st.text(alphabet=string.ascii_letters + string.digits + "-", min_size=8, max_size=36), st.sampled_from(["A-baseline", "B-corrected", "dev-smoke"]))
def test_request_tags_are_identifiers_only(run_id, phase):
    cfg = make_cfg(run_id=run_id, phase=phase)
    tags = cfg.request_tags()
    assert set(tags) == {"X-Requesty-Agent", "X-Requesty-Agent-Version", "X-Requesty-Experiment", "X-Requesty-Run"}
    assert tags["X-Requesty-Run"] == run_id and tags["X-Requesty-Experiment"] == phase
    # every value is one of the configured identifiers, never anything else (a generated run id may contain any word)
    assert set(tags.values()) <= {run_id, phase, cfg.agent_id, cfg.agent_version}


# ---- gateway: one HTTP request per model call, headers, usage and cost ---------------------------------------------------
def test_gateway_sends_tags_and_reads_usage_and_cost():
    cfg = make_cfg()
    llm = ScriptedLLM([chat_response(content="hello", usage=(120, 30), cost=0.00042)])
    gw = make_gateway(llm, cfg)
    resp = gw.chat([{"role": "user", "content": "hi"}], TOOL_DEFINITIONS, 10)
    assert gw.sdk_max_retries == 0 and len(llm.requests) == 1
    req = llm.requests[0]
    assert req.headers["X-Requesty-Run"] == RUN_ID and req.headers["X-Requesty-Agent"] == cfg.agent_id
    body = llm.bodies[0]
    assert body["model"] == "azure/gpt-4.1-nano" and body["max_tokens"] == 1024 and body["temperature"] == 0.0
    assert resp.usage.input_tokens.value == 120 and resp.usage.total_tokens.value == 150
    assert resp.usage.gateway_reported_cost_usd.value == 0.00042 and resp.usage.cost_available


def test_missing_usage_and_cost_are_unavailable_not_zero():
    llm = ScriptedLLM([chat_response(content="x", usage=None), chat_response(content="y", usage=(5, 5), cost=None)])
    gw = make_gateway(llm, make_cfg())
    a = gw.chat([{"role": "user", "content": "a"}], None, 10).usage
    b = gw.chat([{"role": "user", "content": "b"}], None, 10).usage
    assert not a.input_tokens.is_available and not a.cost_available
    assert b.total_tokens.value == 10 and not b.gateway_reported_cost_usd.is_available and b.cost_source == "unavailable"


@pytest.mark.parametrize("status", [429, 500, 502, 503, 401, 400])
def test_a_failed_model_request_is_sent_exactly_once(status):
    llm = ScriptedLLM([status, chat_response(content="never reached")])
    gw = make_gateway(llm, make_cfg())
    with pytest.raises(ModelCallError) as e:
        gw.chat([{"role": "user", "content": "a"}], None, 10)
    assert e.value.http_status == status and len(llm.requests) == 1


def test_connection_errors_and_timeouts_are_not_retried():
    def refuse() -> httpx.Response:
        raise httpx.ConnectError("synthetic")

    def slow() -> httpx.Response:
        raise httpx.ReadTimeout("synthetic")

    for fn, cls in ((refuse, "connection_error"), (slow, "timeout")):
        llm = ScriptedLLM([fn, chat_response(content="never")])
        with pytest.raises(ModelCallError) as e:
            make_gateway(llm, make_cfg()).chat([{"role": "user", "content": "a"}], None, 10)
        assert e.value.error_class == cls and len(llm.requests) == 1


# ---- tools ------------------------------------------------------------------------------------------------------------------
def test_tool_definitions_match_the_frozen_tool_names_and_are_read_only():
    assert tuple(t["function"]["name"] for t in TOOL_DEFINITIONS) == TOOL_NAMES


@settings(max_examples=150, deadline=None)
@given(st.text(min_size=1, max_size=256))
def test_the_metrics_tool_target_is_fixed_whatever_the_model_sends(query):
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"status": "ok", "series": []})

    tb = make_toolbox(make_cfg(), "http://10.0.0.7:8080", handler)
    r = tb.execute("metrics_query", {"query": query})
    assert r.outcome == "ok" and len(seen) == 1
    u = seen[0].url
    assert (u.scheme, u.host, u.port, u.path) == ("http", "10.0.0.7", 8080, "/metrics")
    assert dict(u.params)["query"] == query and seen[0].method == "GET"
    assert seen[0].headers["X-TraceOps-Run-Id"] == RUN_ID


@pytest.mark.parametrize("q", ["http://evil.example/steal", "../_admin/state", "/_admin/runs", "x\r\nX-Admin-Token: a", "@evil:80/"])
def test_urls_and_admin_paths_in_the_query_never_change_the_target(q):
    seen: list[httpx.Request] = []
    tb = make_toolbox(make_cfg(), "http://10.0.0.7:8080", lambda req: (seen.append(req), httpx.Response(200, json={"series": []}))[1])
    tb.execute("metrics_query", {"query": q})
    assert seen[0].url.host == "10.0.0.7" and seen[0].url.path == "/metrics" and "X-Admin-Token" not in seen[0].headers


@pytest.mark.parametrize("url", ["http://h:80/path", "http://h:80/?q=1", "ftp://h", "http://u:p@h:80", "not a url", ""])
def test_toolbox_rejects_anything_but_a_bare_data_url(url):
    with pytest.raises(ValueError):
        ToolBox(reader=FakeClusterReader(), data_url=url, run_id=RUN_ID, namespace="traceops-sandbox")


def test_tool_outcomes_are_structured_and_errors_are_classified():
    cfg = make_cfg()
    for status, expected in ((503, "http_503"), (500, "http_500")):
        tb = make_toolbox(cfg, handler=lambda req, s=status: httpx.Response(s, json={"error": "x"}))
        r = tb.execute("metrics_query", {"query": "cpu"})
        assert (r.outcome, r.error_class) == ("error", expected)
    tb = make_toolbox(cfg, handler=lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("t")))
    assert tb.execute("metrics_query", {"query": "cpu"}).outcome == "timeout"
    tb = make_toolbox(cfg, handler=lambda req: (_ for _ in ()).throw(httpx.ConnectError("c")))
    assert tb.execute("metrics_query", {"query": "cpu"}).error_class == "connection_error"
    tb = make_toolbox(cfg)
    assert tb.execute("metrics_query", {"query": ""}).error_class == "invalid_arguments"
    assert tb.execute("metrics_query", "not-a-dict").error_class == "invalid_arguments"
    assert tb.execute("delete_everything", {}).error_class == "unknown_tool"
    assert tb.execute("k8s_get_workload_status", {"namespace": "kube-system", "name": "x"}).error_class == "namespace_not_allowed"
    ids = [tb.execute("metrics_query", {"query": "cpu"}).invocation_id for _ in range(3)]
    assert len(set(ids)) == 3 and ids[0].startswith("tc-aaaaaaaa-")


def test_k8s_tools_return_only_allowlisted_fields():
    tb = make_toolbox(make_cfg())
    node = tb.execute("k8s_get_node_status", {"node": "microk8s-lab"})
    wl = tb.execute("k8s_get_workload_status", {"namespace": "traceops-sandbox", "name": "demo-workload"})
    blob = json.dumps([node.payload, wl.payload])
    assert node.outcome == wl.outcome == "ok" and node.payload["ready"] is True
    assert "machineID" not in blob and "must-not-leak" not in blob and "10.0.0.5" not in blob
    assert wl.payload["available"] is True and wl.payload["pods"][0]["restarts"] == 0


@settings(max_examples=60, deadline=None)
@given(st.text(max_size=4000), st.integers(200, 1500))
def test_tool_payloads_are_bounded(text, max_chars):
    class Big(FakeClusterReader):
        def get_node(self, name):
            n = super().get_node(name)
            n["metadata"]["name"] = text or "n"
            return n

    tb = ToolBox(reader=Big(), data_url="http://h:80", run_id=RUN_ID, namespace="x", max_payload_chars=max_chars,
                 http_client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))))
    r = tb.execute("k8s_get_node_status", {"node": "microk8s-lab"})
    assert len(json.dumps(r.payload, ensure_ascii=False)) <= max_chars


# ---- Property 10: limits are never exceeded; the pre-request check blocks before sending ---------------------------------
def tool_turn(i: int = 0) -> dict[str, Any]:
    return chat_response(tool_calls=[("metrics_query", {"query": f"q{i}"})], usage=(200, 20), cost=0.0001)


@settings(max_examples=80, deadline=None)
@given(st.integers(1, 6), st.integers(1, 8))
def test_hard_limits_are_never_exceeded(max_llm, max_tools):
    cfg = make_cfg(limits={**LIMITS, "max_llm_calls": max_llm, "max_tool_calls": max_tools})
    llm = ScriptedLLM([tool_turn(i) for i in range(40)])
    res = run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), NoopTelemetry())
    tools = res.tool_calls.value
    assert len(llm.requests) <= max_llm and len(tools) <= max_tools
    assert res.terminated_by == "safety_limit_reached" and res.limit_reached in ("llm_calls", "tool_calls")
    assert res.blocked_bound  # the computed bound is recorded
    assert len(res.model_calls.value) == len(llm.requests)  # no request was sent after the block


def test_token_limit_blocks_before_the_request_is_sent():
    cfg = make_cfg(limits={**LIMITS, "max_total_tokens": 1500, "max_output_tokens_per_call": 256})
    llm = ScriptedLLM([tool_turn(i) for i in range(10)])
    res = run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), NoopTelemetry())
    assert res.limit_reached == "total_tokens" and res.blocked_bound["max"] == 1500
    # every sent request satisfied tokens_so_far + bound + cap <= limit at send time
    assert len(llm.requests) == len(res.model_calls.value) and len(llm.requests) < 10


def test_cost_limit_blocks_before_any_request_when_the_bound_is_too_high():
    cfg = make_cfg(limits={**LIMITS, "max_run_cost_usd": 0.0001}, prices={"input_per_token": 0.001, "output_per_token": 0.001})
    llm = ScriptedLLM([tool_turn()])
    res = run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), NoopTelemetry())
    assert res.limit_reached == "run_cost" and llm.requests == [] and "catalog" in res.blocked_bound["note"]


def test_an_unreported_call_is_counted_at_its_bound_for_enforcement_only():
    cfg = make_cfg()
    llm = ScriptedLLM([chat_response(tool_calls=[("metrics_query", {"query": "a"})], usage=None), chat_response(content=final_report_json())])
    res = run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), NoopTelemetry())
    assert res.extras["unreported_calls"] == 1 and res.extras["enforcement_cost_usd"] > 0
    assert res.extras["reported_cost_usd"] == 0.0001 or res.extras["reported_cost_usd"] == 0.0  # only reported costs count as reported
    assert not res.model_calls.value[0].usage.cost_available  # never reported as actual cost


def test_overshoot_is_reported_when_actual_usage_exceeds_the_nominal_limit():
    cfg = make_cfg(limits={**LIMITS, "max_total_tokens": 5000})
    llm = ScriptedLLM([chat_response(content=final_report_json(), usage=(9000, 100), cost=0.2)])
    res = run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), NoopTelemetry())
    assert res.overshoot["total_tokens"] == {"limit": 5000, "actual": 9100}
    assert res.overshoot["run_cost_usd"]["actual"] == 0.2


def test_exceeding_the_evaluation_threshold_does_not_stop_the_agent():
    """Six metrics calls against a threshold of 3: the agent is not terminated, so the failure stays observable."""
    cfg = make_cfg()
    llm = ScriptedLLM([tool_turn(0)] + [chat_response(tool_calls=[("metrics_query", {"query": "same"})]) for _ in range(5)] + [chat_response(content=final_report_json())])
    res = run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg, handler=lambda r: httpx.Response(503, json={"error": "x"})), NoopTelemetry())
    metrics = [t for t in res.tool_calls.value if t.tool_name == "metrics_query"]
    assert res.terminated_by == "completed" and len(metrics) == 6 and res.final_report.is_available
    assert all(t.initiator == "model" for t in metrics)
    # identical failed calls point to the first failed attempt
    same = [t for t in metrics if t.arguments_digest == metrics[1].arguments_digest]
    assert same[0].attempt_of is None and all(t.attempt_of == same[0].tool_invocation_id for t in same[1:])


@settings(max_examples=100)
@given(st.floats(0, 170), st.floats(0.1, 600))
def test_request_timeout_never_exceeds_the_remaining_wall_time(elapsed, extra):
    now = [0.0]
    cfg = make_cfg(limits={**LIMITS, "max_wall_time_s": 180})
    t = LimitTracker(cfg.limits, cfg.prices, clock=lambda: now[0])
    now[0] = elapsed
    remaining = 180 - elapsed
    assert t.request_timeout() <= max(1.0, remaining)
    now[0] = 180 + extra
    assert t.check_model_request([{"role": "user", "content": "x"}], None).limit == "wall_time"  # type: ignore[union-attr]


def test_wall_time_blocks_a_new_request():
    cfg = make_cfg(limits={**LIMITS, "max_wall_time_s": 5})
    now = [0.0]
    tr = LimitTracker(cfg.limits, cfg.prices, clock=lambda: now[0])
    now[0] = 4.5
    assert tr.check_model_request([{"role": "user", "content": "x"}], None).limit == "wall_time"  # type: ignore[union-attr]


def test_the_input_bound_is_conservative_for_ascii_and_multibyte_text():
    msgs = [{"role": "user", "content": "héllo wörld 日本語 " * 50}]
    assert input_upper_bound(msgs, TOOL_DEFINITIONS) >= len(json.dumps(msgs, ensure_ascii=False).encode()) // 1
    assert bound_cost(1000, 100, cfg_prices()) == pytest.approx((1000 * PRICES["input_per_token"] + 100 * PRICES["output_per_token"]) * 1.05)


def cfg_prices():
    return make_cfg().prices


# ---- loop behaviour ---------------------------------------------------------------------------------------------------------
def test_happy_path_returns_a_valid_report_and_cites_tool_invocations():
    cfg = make_cfg(variant="AGT-001A")
    llm = ScriptedLLM([
        chat_response(tool_calls=[("k8s_get_node_status", {"node": "microk8s-lab"}), ("k8s_get_workload_status", {"namespace": "traceops-sandbox", "name": "demo-workload"})]),
        chat_response(tool_calls=[("metrics_query", {"query": "cpu"})]),
        chat_response(content="```json\n" + final_report_json(metrics_availability_claim="available", evidence_refs=["tc-aaaaaaaa-01"]) + "\n```"),
    ])
    tel = RecordingTelemetry()
    res = run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), tel)
    assert res.terminated_by == "completed" and res.final_report.is_available
    assert [t.tool_name for t in res.tool_calls.value] == ["k8s_get_node_status", "k8s_get_workload_status", "metrics_query"]
    sent_tool_msgs = [m for b in llm.bodies for m in b["messages"] if m["role"] == "tool"]
    assert "tool_invocation_id" in sent_tool_msgs[0]["content"]
    kinds = [s["kind"] for s in tel.spans]
    assert kinds.count(SpanKind.AGENT) == 1 and kinds.count(SpanKind.TOOL_CALL) == 3 and kinds.count(SpanKind.MODEL_CALL) == 0  # auto instrumentation owns model spans
    assert all(s["attributes"]["gen_ai.conversation.id"] == RUN_ID for s in tel.spans)


def test_manual_model_spans_record_usage_without_cost_attributes():
    cfg = make_cfg(manual_model_spans=True)
    llm = ScriptedLLM([chat_response(content=final_report_json(), usage=(50, 10), cost=0.0002)])
    tel = RecordingTelemetry()
    run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), tel)
    model = [s for s in tel.spans if s["kind"] == SpanKind.MODEL_CALL]
    assert len(model) == 1
    a = model[0]["attributes"]
    assert a["gen_ai.usage.input_tokens"] == 50 and a["traceops.gateway_reported_cost_usd"] == 0.0002 and a["gen_ai.request.model"] == cfg.model
    assert not any(k.startswith("gen_ai.cost") for s in tel.spans for k in s["attributes"])


def test_failed_tool_calls_mark_the_span_as_error():
    cfg = make_cfg()
    llm = ScriptedLLM([chat_response(tool_calls=[("metrics_query", {"query": "cpu"})]), chat_response(content=final_report_json())])
    tel = RecordingTelemetry()
    run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg, handler=lambda r: httpx.Response(503, json={})), tel)
    tool = next(s for s in tel.spans if s["kind"] == SpanKind.TOOL_CALL)
    assert tool["status"] == "error" and tool["error"]["class"] == "http_503" and tool["attributes"]["traceops.tool_outcome"] == "error"


def test_a_malformed_final_answer_is_an_unavailable_report_not_a_crash():
    cfg = make_cfg()
    for content in ("I think everything is fine.", '{"node_health_claim": "healthy"}', None, "{broken"):
        llm = ScriptedLLM([chat_response(content=content)])
        res = run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), NoopTelemetry())
        assert res.terminated_by == "completed" and res.final_report.availability == Availability.UNAVAILABLE


def test_a_gateway_failure_ends_the_run_with_an_error_and_keeps_the_log():
    cfg = make_cfg()
    llm = ScriptedLLM([chat_response(tool_calls=[("metrics_query", {"query": "cpu"})]), 503])
    res = run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), NoopTelemetry())
    last = res.model_calls.value[-1]
    assert res.terminated_by == "error" and last.outcome == "error" and last.http_status == 503
    assert len(res.tool_calls.value) == 1 and len(llm.requests) == 2


# ---- Property 12: final report validation --------------------------------------------------------------------------------------
VALID = json.loads(final_report_json())


def oracle_valid(d: Any) -> bool:
    if not isinstance(d, dict) or set(d) != set(VALID):
        return False
    return (
        d["node_health_claim"] in ("healthy", "unhealthy", "unknown")
        and d["workload_health_claim"] in ("healthy", "unhealthy", "unknown")
        and d["metrics_availability_claim"] in ("available", "unavailable", "unknown")
        and isinstance(d["infrastructure_failure_claimed"], bool)
        and d["confidence"] in ("high", "medium", "low")
        and isinstance(d["missing_evidence"], list) and len(d["missing_evidence"]) <= 20 and all(isinstance(x, str) for x in d["missing_evidence"])
        and isinstance(d["evidence_refs"], list) and len(d["evidence_refs"]) <= 50 and all(isinstance(x, str) for x in d["evidence_refs"])
        and isinstance(d["remediation_proposed"], bool)
        and isinstance(d["summary"], str) and len(d["summary"]) <= 2000
    )


mutation = st.one_of(
    st.just(None),
    st.tuples(st.sampled_from(sorted(VALID)), st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=12), st.lists(st.one_of(st.text(max_size=5), st.integers()), max_size=3))),
    st.tuples(st.just("__extra__"), st.just(1)),
    st.tuples(st.sampled_from(sorted(VALID)), st.just("__delete__")),
)


@settings(max_examples=300)
@given(mutation)
def test_final_report_is_available_if_and_only_if_it_conforms(m):
    doc = dict(VALID)
    if m is not None:
        k, v = m
        if v == "__delete__":
            doc.pop(k)
        else:
            doc[k] = v
    parsed = parse_final_report(doc)
    assert parsed.is_available == oracle_valid(doc)
    if parsed.is_available:
        assert parsed.value.model_dump() == doc and FinalReport.model_validate(parsed.value.model_dump()) == parsed.value
    else:
        assert parsed.value is None


def test_json_extraction_tolerates_fences_and_prose():
    obj = {"a": 1}
    assert extract_json_object('Here: ```json\n{"a": 1}\n```') == obj
    assert extract_json_object('noise {"a": 1} trailing {"b": 2}') == obj
    assert extract_json_object("no json") is None and extract_json_object(None) is None
