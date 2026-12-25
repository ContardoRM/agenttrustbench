"""Sentry adapter checked OFFLINE with an in-memory transport (no network, fake DSN that is never contacted).

This is the local half of the compatibility verification for the pinned combination (Python 3.12, openai 2.54.0,
sentry-sdk 3.0.2): span structure, conversation correlation, token attributes, error status, no cost attributes,
sanitization, no duplicate spans, trace propagation and degraded delivery. The real-service half needs approval.
"""

from __future__ import annotations

import json

import pytest
import sentry_sdk
from reference_agent.loop import run_agent
from reference_agent.runner import build_telemetry

from tests.fixtures.fakes import (
    FAKE_DSN,
    ScriptedLLM,
    attr,
    chat_response,
    final_report_json,
    make_recording_transport,
)
from tests.helpers import RUN_ID, make_cfg, make_gateway, make_toolbox
from traceops.adapters.telemetry.base import SanitizingTelemetry, SpanKind
from traceops.adapters.telemetry.sentry import SentryTelemetry
from traceops.core.sanitize import Sanitizer
from traceops.core.usage import UsageRecord

pytestmark = pytest.mark.synthetic

CANARY_KEY = "sk-CANARYabcdefghijklmnop1234567890"
CANARY_BEARER = "CanaryBearerTokenValue1234567890"


@pytest.fixture()
def rec():
    yield make_recording_transport()
    sentry_sdk.get_client().close(timeout=0)


def telemetry(rec, **kw):
    san = Sanitizer()
    tel = SentryTelemetry(FAKE_DSN, transport=rec, sanitizer=san, **kw)
    return tel, SanitizingTelemetry(tel, san)


def by_op(rec, op):
    return [s for s in rec.spans if attr(s, "sentry.op") == op]


def script_two_tools():
    return ScriptedLLM([
        chat_response(tool_calls=[("metrics_query", {"query": "cpu"})], usage=(100, 20), cost=0.0001),
        chat_response(content=final_report_json(), usage=(150, 40), cost=0.0002),
    ])


def test_manual_spans_have_the_documented_shape_and_correlation(rec):
    tel, wrapped = telemetry(rec, auto_openai=False)
    cfg = make_cfg(manual_model_spans=True)
    llm = script_two_tools()
    run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg, handler=lambda r: __import__("httpx").Response(503, json={})), wrapped)
    assert wrapped.flush(2.0)
    agent, chats, tools = by_op(rec, "gen_ai.invoke_agent"), by_op(rec, "gen_ai.chat"), by_op(rec, "gen_ai.execute_tool")
    assert len(agent) == 1 and len(chats) == 2 and len(tools) == 1
    assert attr(agent[0], "gen_ai.operation.name") == "invoke_agent" and attr(agent[0], "gen_ai.agent.name") == cfg.agent_id
    for s in agent + chats + tools:
        assert attr(s, "gen_ai.conversation.id") == RUN_ID and attr(s, "traceops.run_id") == RUN_ID
        assert attr(s, "traceops.variant") == "AGT-001B" and attr(s, "traceops.agent_version") == "v1-baseline"
        assert attr(s, "gen_ai.agent.name") == cfg.agent_id
    assert [attr(c, "gen_ai.usage.input_tokens") for c in chats] == [100, 150]
    assert [attr(c, "gen_ai.usage.total_tokens") for c in chats] == [120, 190]
    assert [attr(c, "traceops.gateway_reported_cost_usd") for c in chats] == [0.0001, 0.0002]
    assert all(attr(c, "gen_ai.request.model") == "azure/gpt-4.1-nano" for c in chats)  # exactly as sent to the gateway
    assert tools[0]["status"] == "error" and attr(tools[0], "error.type") == "http_503" and attr(tools[0], "gen_ai.tool.name") == "metrics_query"
    assert all(t["parent_span_id"] == agent[0]["span_id"] for t in tools + chats)


def test_no_cost_attribute_of_sentry_is_ever_set_and_host_identity_is_replaced(rec):
    tel, wrapped = telemetry(rec, auto_openai=False)
    cfg = make_cfg(manual_model_spans=True)
    run_agent(cfg, make_gateway(script_two_tools(), cfg), make_toolbox(cfg), wrapped)
    wrapped.flush(2.0)
    keys = {k for s in rec.spans for k in s["attributes"]}
    assert not any(k.startswith("gen_ai.cost") for k in keys)
    assert {attr(s, "server.address") for s in rec.spans} == {"traceops-host"}
    assert {attr(s, "sentry.environment") for s in rec.spans} == {"traceops-lab"}
    assert "process.command_args" not in keys  # the argv integration is not enabled


def test_unavailable_usage_produces_no_token_or_cost_attribute(rec):
    tel, wrapped = telemetry(rec, auto_openai=False)
    cfg = make_cfg(manual_model_spans=True)
    llm = ScriptedLLM([chat_response(content=final_report_json(), usage=None)])
    run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), wrapped)
    wrapped.flush(2.0)
    chat = by_op(rec, "gen_ai.chat")[0]
    assert attr(chat, "gen_ai.usage.input_tokens") is None and attr(chat, "traceops.gateway_reported_cost_usd") is None
    assert attr(chat, "traceops.cost_available") is False and attr(chat, "traceops.cost_source") == "unavailable"


def test_secrets_never_reach_the_exported_envelopes(rec):
    tel, wrapped = telemetry(rec, auto_openai=False)
    cfg = make_cfg()
    with wrapped.start_span(SpanKind.AGENT, f"invoke_agent {CANARY_KEY}", cfg.execution_context(), {"note": f"Authorization: Bearer {CANARY_BEARER}"}) as span:
        span.set_attribute("leak", f"token={CANARY_BEARER} and {CANARY_KEY}")
        span.record_error("Boom", f"failed with {CANARY_KEY}")
    # a span created behind the wrapper's back is still sanitized by before_send_span
    with sentry_sdk.start_span(name="direct", attributes={"sentry.op": "traceops.run", "raw": f"key {CANARY_KEY}", "dsn": FAKE_DSN.replace("invalid", "sentry.io")}):
        pass
    wrapped.flush(2.0)
    blob = json.dumps(rec.raw)
    assert CANARY_KEY not in blob and CANARY_BEARER not in blob and "0123456789abcdef0123456789abcdef" not in blob
    assert "[REDACTED]" in blob


def test_auto_instrumentation_of_the_openai_sdk_through_a_gateway_base_url(rec):
    """Compatibility check: the SDK's own OpenAI integration traces calls made against a custom base URL."""
    tel, wrapped = telemetry(rec, auto_openai=True)
    cfg = make_cfg()
    llm = script_two_tools()
    run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), wrapped)
    wrapped.flush(2.0)
    chats = by_op(rec, "gen_ai.chat")
    assert len(chats) == len(llm.requests) == 2, [attr(s, "sentry.op") for s in rec.spans]  # one span per model call, none duplicated
    assert [attr(c, "gen_ai.usage.input_tokens") for c in chats] == [100, 150]
    assert [attr(c, "gen_ai.usage.output_tokens") for c in chats] == [20, 40]
    assert all(attr(c, "gen_ai.request.model") == "azure/gpt-4.1-nano" for c in chats)
    # scope attributes of the agent span also reach spans created by the integration
    assert all(attr(c, "gen_ai.conversation.id") == RUN_ID and attr(c, "traceops.run_id") == RUN_ID for c in chats)
    # content capture is off by default
    assert not any(attr(c, k) for c in chats for k in ("gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.request.messages", "gen_ai.response.text"))
    assert not any(k.startswith("gen_ai.cost") for s in rec.spans for k in s["attributes"])


def test_content_capture_when_enabled_is_still_sanitized(rec):
    tel, wrapped = telemetry(rec, auto_openai=True, capture_content=True)
    cfg = make_cfg(task=f"Investigate. Note: api key is {CANARY_KEY} and Authorization: Bearer {CANARY_BEARER}")
    llm = ScriptedLLM([chat_response(content=final_report_json(), usage=(10, 5))])
    run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), wrapped)
    wrapped.flush(2.0)
    chats = by_op(rec, "gen_ai.chat")
    captured = [k for c in chats for k in c["attributes"] if "messages" in k or "text" in k or "instructions" in k]
    assert captured, "with capture enabled the SDK records content, so the sanitizer must be the one removing secrets"
    assert CANARY_KEY not in json.dumps(rec.raw) and CANARY_BEARER not in json.dumps(rec.raw)


def test_manual_mode_disables_the_automatic_integration_so_no_span_is_duplicated(rec):
    cfg = make_cfg(manual_model_spans=True, sentry={"enabled": True})
    tel = build_telemetry(cfg, {"SENTRY_DSN": FAKE_DSN})
    assert isinstance(tel, SanitizingTelemetry) and tel.inner.auto_openai is False  # type: ignore[attr-defined]
    sentry_sdk.get_client().close(timeout=0)
    # now actually count: manual mode with the integration off
    tel2, wrapped = telemetry(rec, auto_openai=False)
    llm = script_two_tools()
    run_agent(cfg, make_gateway(llm, cfg), make_toolbox(cfg), wrapped)
    wrapped.flush(2.0)
    assert len(by_op(rec, "gen_ai.chat")) == len(llm.requests)


def test_automatic_mode_is_the_default_when_manual_spans_are_off():
    cfg = make_cfg(sentry={"enabled": True})
    tel = build_telemetry(cfg, {"SENTRY_DSN": FAKE_DSN})
    try:
        assert tel.inner.auto_openai is True  # type: ignore[attr-defined]
    finally:
        sentry_sdk.get_client().close(timeout=0)


def test_without_a_dsn_or_when_disabled_nothing_is_sent_anywhere():
    cfg = make_cfg(sentry={"enabled": True})
    assert build_telemetry(cfg, {}).name == "sanitized:noop"
    assert build_telemetry(make_cfg(), {"SENTRY_DSN": FAKE_DSN}).name == "sanitized:noop"


def test_trace_context_can_continue_in_another_process(rec):
    tel, wrapped = telemetry(rec, auto_openai=False)
    ctx = make_cfg().execution_context()
    with wrapped.start_span(SpanKind.RUN, "traceops.run", ctx):
        headers = wrapped.trace_headers()
        parent_trace = wrapped.current_trace_id()
    assert "sentry-trace" in headers and parent_trace
    wrapped.continue_from(headers)  # what the agent subprocess does first
    with wrapped.start_span(SpanKind.AGENT, "invoke_agent x", ctx):
        assert wrapped.current_trace_id() == parent_trace


def test_degraded_delivery_is_reported_not_raised(rec):
    class Unhealthy(type(rec)):
        def is_healthy(self):
            return False

    bad = Unhealthy()
    tel = SentryTelemetry(FAKE_DSN, transport=bad)
    try:
        assert tel.flush(0.5) is False
    finally:
        sentry_sdk.get_client().close(timeout=0)


def test_usage_record_maps_without_zero_fill(rec):
    tel, wrapped = telemetry(rec, auto_openai=False)
    cfg = make_cfg()
    with wrapped.start_span(SpanKind.MODEL_CALL, "chat x", cfg.execution_context()) as s:
        wrapped.record_usage(s, model_requested="azure/gpt-4.1-nano", model_responded=None, usage=UsageRecord.from_gateway({"prompt_tokens": 7, "completion_tokens": 3}))
    wrapped.flush(2.0)
    c = by_op(rec, "gen_ai.chat")[0]
    assert attr(c, "gen_ai.usage.total_tokens") == 10 and attr(c, "traceops.cost_source") == "unavailable"
