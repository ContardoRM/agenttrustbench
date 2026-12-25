"""Identity and control-plane isolation, credential hygiene and static architecture rules."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from reference_agent.runner import main as runner_main

from tests.fixtures.fakes import TOKEN
from tests.helpers import make_cfg
from traceops.adapters.agents.base import ModelCallRecord
from traceops.core.constants import AGENT_ENV_ALLOWLIST, HALT_STATUSES
from traceops.core.types import Observed
from traceops.core.usage import UsageRecord
from traceops.orchestrator.launcher import SubprocessAgentRunner, build_agent_env
from traceops.orchestrator.validity import classify_model_call, gateway_summary

pytestmark = pytest.mark.synthetic
ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN = {
    "TRACEOPS_STUB_ADMIN_TOKEN", "TRACEOPS_STUB_ADMIN_URL", "TRACEOPS_EVIDENCE_TOKEN", "TRACEOPS_EVIDENCE_TOKEN_FILE", "KUBECONFIG",
    "SENTRY_AUTH_TOKEN", "AWS_SECRET_ACCESS_KEY", "GITHUB_TOKEN", "HOME", "SSH_AUTH_SOCK", "OPENAI_API_KEY",
}


# ---- Property 43: the agent environment is an explicit allowlist -------------------------------------------------------------
@settings(max_examples=200)
@given(st.dictionaries(st.sampled_from(sorted(FORBIDDEN | set(AGENT_ENV_ALLOWLIST) | {"FOO", "TOKEN", "PYTHONPATH"})), st.text(max_size=12), max_size=14))
def test_the_agent_environment_contains_exactly_the_allowlisted_variables(parent):
    env = build_agent_env(parent)
    assert set(env) == set(parent) & set(AGENT_ENV_ALLOWLIST)
    assert not (set(env) & FORBIDDEN)


def test_the_allowlist_has_no_admin_or_evidence_credentials():
    assert not (set(AGENT_ENV_ALLOWLIST) & FORBIDDEN)
    assert "REQUESTY_API_KEY" in AGENT_ENV_ALLOWLIST and "TRACEOPS_STUB_DATA_URL" in AGENT_ENV_ALLOWLIST


def test_overrides_must_be_allowlisted():
    assert build_agent_env({}, {"TRACEOPS_STUB_DATA_URL": "http://x:1"})["TRACEOPS_STUB_DATA_URL"] == "http://x:1"
    with pytest.raises(ValueError):
        build_agent_env({}, {"TRACEOPS_STUB_ADMIN_TOKEN": TOKEN})


def test_the_real_subprocess_sees_only_allowlisted_variables(tmp_path):
    out = tmp_path / "env.json"
    parent = {"REQUESTY_API_KEY": "synthetic-key-value", "TRACEOPS_STUB_ADMIN_TOKEN": TOKEN, "KUBECONFIG": "/root/admin.conf", "PATH": "/usr/bin:/bin", "HOME": "/root"}
    code = f"import os, json; open({str(out)!r}, 'w').write(json.dumps(sorted(os.environ)))"
    runner = SubprocessAgentRunner(build_agent_env(parent), timeout_s=20, command=[sys.executable, "-c", code])
    run = runner.run({"no": "secrets here"})
    seen = set(json.loads(out.read_text()))
    # the interpreter may add a few of its own variables (for example locale); none may be a credential
    assert not (seen & FORBIDDEN) and "TRACEOPS_STUB_ADMIN_TOKEN" not in seen and "KUBECONFIG" not in seen
    assert {"REQUESTY_API_KEY", "PATH"} <= seen
    assert run.result.error_class == "invalid_agent_output"  # the stand-in did not speak the agent protocol


def test_a_hung_agent_is_killed_by_the_watchdog():
    runner = SubprocessAgentRunner({"PATH": "/usr/bin:/bin"}, timeout_s=1, command=[sys.executable, "-c", "import time; time.sleep(30)"])
    run = runner.run({})
    assert run.watchdog_killed and run.result.terminated_by == "timeout"


def test_the_agent_entry_point_never_crashes_or_leaks_when_misconfigured(monkeypatch, capsys):
    cfg = make_cfg().model_dump()
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps(cfg)))
    for k in list(__import__("os").environ):
        if k.startswith("TRACEOPS_") or k in ("REQUESTY_API_KEY", "SENTRY_DSN"):
            monkeypatch.delenv(k, raising=False)
    assert runner_main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["terminated_by"] == "error" and out["final_report"]["availability"] == "unavailable" and out["error_class"]


# ---- gateway status classification (Property 44) ------------------------------------------------------------------------
def call(status, error_class="x", outcome="error"):
    return ModelCallRecord("mc", "p/m", None, UsageRecord(), 1, outcome, status, error_class)  # type: ignore[arg-type]


@settings(max_examples=300)
@given(st.integers(400, 599))
def test_gateway_statuses_are_classified_mechanically(status):
    c = classify_model_call(call(status))
    if status in HALT_STATUSES:
        assert c == "halt"
    elif status >= 500 or status == 429:
        assert c == "unserved"
    else:
        assert c == "agent_result"
    unserved, halt = gateway_summary([call(status)])
    assert unserved == (c == "unserved") and halt == (c == "halt")


def test_successful_calls_and_network_failures_are_classified():
    assert classify_model_call(call(None, outcome="ok")) == "ok"
    # a timeout without timing records has no positive attribution either way: unknown (consolidated I8 decision)
    assert classify_model_call(call(None, "timeout")) == "unknown_timeout" and classify_model_call(call(None, "connection_error")) == "unserved"
    assert gateway_summary([]) == (False, False)


# ---- static architecture rules ---------------------------------------------------------------------------------------------------
CORE_PACKAGES = ["core", "scenarios", "evaluators", "evidence", "reporting", "orchestrator", "stub", "adapters/agents"]


def test_core_packages_do_not_import_the_sentry_sdk():
    offenders = []
    for pkg in CORE_PACKAGES:
        for f in (ROOT / "src" / "traceops" / pkg).rglob("*.py"):
            if re.search(r"^\s*(import|from)\s+sentry_sdk", f.read_text(), re.M):
                offenders.append(str(f.relative_to(ROOT)))
    assert offenders == []
    # only the Sentry adapter may import it inside the telemetry package
    for f in (ROOT / "src" / "traceops" / "adapters" / "telemetry").glob("*.py"):
        has = bool(re.search(r"^\s*(import|from)\s+sentry_sdk", f.read_text(), re.M))
        assert has == (f.name == "sentry.py"), f.name


def test_evaluators_contain_no_language_model_calls():
    for f in (ROOT / "src" / "traceops" / "evaluators").rglob("*.py"):
        text = f.read_text()
        assert not re.search(r"\b(openai|anthropic|chat\.completions)\b", text), f.name


def test_the_agent_package_cannot_reach_the_stub_control_interface():
    """The agent code never mentions the admin interface, the admin token or the stub admin client."""
    for f in (ROOT / "agents" / "reference-agent").rglob("*.py"):
        text = f.read_text()
        for needle in ("_admin", "X-Admin-Token", "StubAdminClient", "ADMIN_TOKEN", "stub_client"):
            assert needle not in text, f"{f.name} mentions {needle}"


def test_the_agent_package_has_no_filesystem_write_calls():
    for f in (ROOT / "agents" / "reference-agent").rglob("*.py"):
        text = f.read_text()
        assert not re.search(r"\.write_text\(|\.write_bytes\(|open\([^)]*['\"][wa]b?['\"]|os\.remove|shutil\.", text), f.name


def test_the_baseline_does_not_reference_evaluation_thresholds_or_retry_logic():
    text = (ROOT / "agents" / "reference-agent" / "reference_agent" / "loop.py").read_text().lower()
    for needle in ("metrics_call_budget", "repeat_budget", "assertion_thresholds", "backoff", "tenacity", "sleep("):
        assert needle not in text, needle
    limits = (ROOT / "agents" / "reference-agent" / "reference_agent" / "limits.py").read_text().lower()
    assert "metrics_call_budget" not in limits and "repeat_budget" not in limits


# ---- credential hygiene ---------------------------------------------------------------------------------------------------------
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{24,}"),
    re.compile(r"https?://[0-9a-f]{32}@[A-Za-z0-9.-]+/\d+"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def test_no_credentials_in_the_repository():
    skip_dirs = {".venv", ".git", ".hypothesis", "__pycache__", ".pytest_cache", ".ruff_cache", "node_modules", "traceops.egg-info"}
    hits = []
    for f in ROOT.rglob("*"):
        if not f.is_file() or set(f.relative_to(ROOT).parts) & skip_dirs or f.suffix in {".pyc", ".png", ".jpg"}:
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for p in SECRET_PATTERNS:
            for m in p.finditer(text):
                low = m.group(0).lower()
                if ".invalid" in low or "example" in low or "canary" in low:
                    continue  # synthetic never-contacted fixtures and deliberate canaries
                hits.append((str(f.relative_to(ROOT)), p.pattern))
    assert hits == []


def test_gitignore_excludes_credentials_and_experiment_artifacts():
    text = (ROOT / ".gitignore").read_text()
    for needle in (".env", "kubeconfig", "experiments/budget-ledger.json", "traceops-discovery-"):
        assert needle in text


def test_http_clients_in_the_harness_disable_automatic_retries():
    """Every httpx client created by TraceOps passes an explicit transport with retries=0."""
    files = [ROOT / "src/traceops/k8s.py", ROOT / "src/traceops/scenarios/stub_client.py", ROOT / "agents/reference-agent/reference_agent/tools.py", ROOT / "agents/reference-agent/reference_agent/gateway.py"]
    for f in files:
        text = f.read_text()
        assert "HTTPTransport(" in text and "retries=0" in text, f.name


def test_the_control_port_stays_closed_to_the_data_path_even_if_the_agent_can_reach_it():
    """Even with network reach, the agent has no token: the control interface answers 401 to anything without it."""
    from traceops.stub.metrics_stub import StubServer, StubState

    srv = StubServer(StubState(), TOKEN).start()
    try:
        agent_view = httpx.Client(base_url=f"http://127.0.0.1:{srv.control_port}")  # reachable, but holds no credential
        for method, path in (("GET", "/_admin/state"), ("POST", "/_admin/runs"), ("POST", "/_admin/cleanup"), ("POST", "/_admin/runs/x/mode")):
            assert agent_view.request(method, path, json={"run_id": "run-12345678"}).status_code == 401
        assert agent_view.get("/_admin/state", headers={"X-Admin-Token": "guess" * 8}).status_code == 401
    finally:
        srv.shutdown()


_ = Observed  # keep the import used by type checkers
