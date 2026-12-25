"""Strict validation of the agent configuration read from standard input (G3 launcher contract)."""

from __future__ import annotations

import io
import json
import sys

import pytest
import sentry_sdk

from tests.fixtures.fakes import FAKE_DSN, make_recording_transport
from tests.helpers import make_cfg
from traceops.orchestrator.validity import classify_termination

pytestmark = pytest.mark.synthetic


def good() -> dict:
    return make_cfg(base_url="https://router.requesty.ai/v1").model_dump()


def v(data, env=None):
    from reference_agent.runner import validate_stdin_config

    return validate_stdin_config(data if isinstance(data, str) else json.dumps(data), env or {})


def rejected(data, env=None) -> str:
    from reference_agent.runner import ConfigRejected

    with pytest.raises(ConfigRejected) as e:
        v(data, env)
    return str(e.value)


def test_the_orchestrator_configuration_passes():
    assert v(good())["run_id"] == good()["run_id"]


def test_a_real_sentry_trace_header_passes():
    from traceops.adapters.telemetry.sentry import SentryTelemetry

    tel = SentryTelemetry(FAKE_DSN, transport=make_recording_transport(), auto_openai=False)
    try:
        with sentry_sdk.start_span(name="parent"):
            headers = tel.trace_headers()
    finally:
        sentry_sdk.get_client().close(timeout=0)
    d = good()
    d["sentry"] = {**d["sentry"], "enabled": True, "trace_headers": headers}
    assert set(headers) <= {"sentry-trace", "baggage"} and v(d)["sentry"]["trace_headers"] == headers


@pytest.mark.parametrize("mutate,label", [
    (lambda d: d.update(unexpected=1), "schema"),
    (lambda d: d.update(model="gpt-4"), "schema"),
    (lambda d: d.update(run_id="bad id!"), "run_id"),
    (lambda d: d.update(base_url="https://attacker.invalid/v1"), "base_url_not_allowed"),
    (lambda d: d["limits"].update(max_wall_time_s=10_000), "limit_above_ceiling"),
    (lambda d: d["limits"].update(max_run_cost_usd=5.0), "limit_above_ceiling"),
    (lambda d: d["sentry"].update(trace_headers={"authorization": "x"}), "trace_headers"),
    (lambda d: d.update(task="look at sk-CANARYconfig1234567890abcdef"), "secret_shaped_value"),
    (lambda d: d.update(task="Authorization: Bearer CanaryBearer1234567890"), "secret_shaped_value"),
])
def test_every_unsafe_configuration_is_rejected_with_a_fixed_label(mutate, label):
    d = good()
    mutate(d)
    assert rejected(d) == label


def test_a_value_of_the_agent_secrets_inside_the_configuration_is_rejected():
    d = good()
    d["task"] = d["task"] + " plainvalue12345"
    assert rejected(d, {"REQUESTY_API_KEY": "plainvalue12345"}) == "secret_value"


def test_size_and_shape_limits():
    assert rejected("x" * (64 * 1024 + 1)) == "too_large"
    assert rejected("not json") == "not_json"
    assert rejected("[1, 2]") == "not_an_object"


def test_the_base_url_allowlist_comes_from_the_root_owned_environment_file():
    d = good()
    d["base_url"] = "https://other.invalid/v1"
    assert v(d, {"TRACEOPS_ALLOWED_BASE_URLS": "https://other.invalid/v1"})["base_url"] == "https://other.invalid/v1"


def test_a_rejected_configuration_is_a_harness_failure_and_never_reaches_a_client(monkeypatch, capsys):
    from reference_agent import runner

    called = []
    monkeypatch.setattr(runner, "build_components", lambda *a, **k: called.append(1))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({**good(), "base_url": "https://attacker.invalid/v1"})))
    assert runner.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["error_class"] == "startup_error:ConfigRejected:base_url_not_allowed" and called == []
    assert classify_termination(terminated_by="error", error_class=out["error_class"]) == "harness_failure"
