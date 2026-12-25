"""Property 35 (cost reconciliation) and Property 36 (retry layers)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from traceops.adapters.agents.base import ModelCallRecord, ToolCallRecord
from traceops.core.usage import UsageRecord
from traceops.reporting.report import reconcile_costs, retry_layers

pytestmark = pytest.mark.synthetic
money = st.floats(min_value=0, max_value=1, allow_nan=False, allow_infinity=False)


@settings(max_examples=200)
@given(st.lists(money, max_size=40), money)
def test_property_35_difference_is_exactly_dashboard_minus_per_request_sum(costs, dashboard):
    r = reconcile_costs(costs, dashboard)
    assert r["difference_usd"] == pytest.approx(dashboard - sum(costs), abs=1e-12) and r["availability"] == "available"


def test_without_a_dashboard_export_the_difference_is_unavailable_not_zero():
    r = reconcile_costs([0.1, 0.2], None)
    assert r["difference_usd"] is None and r["availability"] == "unavailable" and r["per_request_sum_usd"] == pytest.approx(0.3)


tool = st.builds(
    lambda name, retry, initiator: ToolCallRecord("t", name, "d", "2026-12-23T00:00:00Z", 1, "ok", None, attempt_of="t0" if retry else None, initiator=initiator),
    st.sampled_from(["metrics_query", "k8s_get_node_status"]), st.booleans(), st.sampled_from(["model", "agent_code"]),
)
model = st.builds(lambda retry: ModelCallRecord("m", "p/m", None, UsageRecord(), 1, "ok", attempt_of="m0" if retry else None), st.booleans())


@settings(max_examples=200)
@given(st.one_of(st.none(), st.lists(tool, max_size=12)), st.one_of(st.none(), st.lists(model, max_size=8)), st.one_of(st.none(), st.integers(0, 12)),
       st.integers(0, 3), st.integers(0, 3))
def test_property_36_retry_layers_report_the_correct_availability(tools, models, stub_total, sdk, http):
    r = retry_layers(tools, models, stub_total, {"sdk_max_retries": sdk, "http_transport_retries": http})
    assert set(r) == {"agent_level_llm", "agent_level_tool", "sdk_level", "http_transport", "gateway_level", "stub_received", "unexplained_delta_below_tool_layer"}
    assert r["sdk_level"]["availability"] == "configured" and r["sdk_level"]["value"] == sdk
    assert r["http_transport"]["availability"] == "configured" and r["http_transport"]["value"] == http
    assert r["gateway_level"]["availability"] == "unavailable" and r["gateway_level"]["value"] is None  # never inferred
    if tools is None:
        assert r["agent_level_tool"]["availability"] == "unavailable"
    else:
        retried = [t for t in tools if t.attempt_of]
        assert r["agent_level_tool"]["value"] == len(retried)
        assert r["agent_level_tool"]["model_initiated"] + r["agent_level_tool"]["agent_code_initiated"] == len(retried)
    if models is not None:
        assert r["agent_level_llm"]["value"] == sum(1 for m in models if m.attempt_of)
    if tools is not None and stub_total is not None:
        assert r["unexplained_delta_below_tool_layer"]["value"] == sum(1 for t in tools if t.tool_name == "metrics_query") - stub_total
    else:
        assert r["unexplained_delta_below_tool_layer"]["availability"] == "unavailable"
