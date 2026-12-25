"""The dedicated launcher: token and configuration over stdin only, fixed privileged command, watchdog exit codes."""

from __future__ import annotations

import json
import stat
import sys

import pytest

from traceops.adapters.agents.base import failed_result
from traceops.orchestrator.launcher import WRAPPER_COMMAND, PrivilegedWrapperRunner

pytestmark = pytest.mark.synthetic
TOKEN = "synthetic-k8s-token-canary-0123456789"


def fake_wrapper(tmp_path, body: str):
    p = tmp_path / "fake-run-agent"
    p.write_text(f"#!{sys.executable}\nimport json, os, sys\n{body}\n")
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return (str(p),)


OK_BODY = """
first = sys.stdin.readline().rstrip("\\n")
cfg = json.loads(sys.stdin.read())
bad = []
if first != "@@T@@": bad.append("token not on stdin")
if len(sys.argv) != 1: bad.append("arguments passed")
if any("@@T@@" in a for a in sys.argv) or any("@@T@@" in v for v in os.environ.values()): bad.append("token leaked to argv or env")
if set(os.environ) - {"PATH", "PWD", "LC_CTYPE", "__CF_USER_TEXT_ENCODING", "PYTHONHOME", "PYTHONUTF8", "LANG"}: bad.append("unexpected env " + ",".join(sorted(os.environ)))
if bad: sys.exit(3)
from traceops.adapters.agents.base import failed_result
print(json.dumps(failed_result("echo:" + cfg["run_id"]).to_dict()))
""".replace("@@T@@", TOKEN)


def test_token_and_configuration_travel_on_stdin_and_the_child_gets_a_minimal_environment(tmp_path):
    run = PrivilegedWrapperRunner(lambda: TOKEN, command=fake_wrapper(tmp_path, OK_BODY)).run({"run_id": "r-1"})
    assert not run.crashed and not run.watchdog_killed and run.result.error_class == "echo:r-1"


@pytest.mark.parametrize("code", [124, 137])
def test_the_wrappers_watchdog_exit_codes_are_a_watchdog_kill(tmp_path, code):
    run = PrivilegedWrapperRunner(lambda: TOKEN, command=fake_wrapper(tmp_path, f"sys.exit({code})")).run({"run_id": "r"})
    assert run.watchdog_killed and not run.crashed and run.result.terminated_by == "timeout"


def test_any_other_failure_is_a_launch_failure_of_the_harness(tmp_path):
    for body in ("sys.exit(1)", "sys.exit(64)", "print('not json')"):
        run = PrivilegedWrapperRunner(lambda: TOKEN, command=fake_wrapper(tmp_path, body)).run({"run_id": "r"})
        assert run.crashed and not run.watchdog_killed
    assert PrivilegedWrapperRunner(lambda: TOKEN, command=("/nonexistent/wrapper",)).run({}).crashed


def test_the_outer_timeout_is_a_backstop_watchdog(tmp_path):
    run = PrivilegedWrapperRunner(lambda: TOKEN, timeout_s=0.3, command=fake_wrapper(tmp_path, "import time; time.sleep(30)")).run({"run_id": "r"})
    assert run.watchdog_killed


def test_a_missing_or_malformed_token_never_starts_the_agent(tmp_path):
    marker = tmp_path / "started"
    cmd = fake_wrapper(tmp_path, f"open({str(marker)!r}, 'w').write('x')")
    for provider in (lambda: "", lambda: "a\nb", lambda: (_ for _ in ()).throw(RuntimeError("boom"))):
        run = PrivilegedWrapperRunner(provider, command=cmd).run({"run_id": "r"})
        assert run.crashed and run.result.error_class == "token_unavailable"
    assert not marker.exists()


def test_only_the_fixed_wrapper_may_be_run_with_sudo():
    assert WRAPPER_COMMAND == ("sudo", "-n", "-u", "traceops-agent", "/opt/traceops/bin/run-agent")
    PrivilegedWrapperRunner(lambda: TOKEN)  # the default is accepted
    for bad in (("sudo", "-n", "-u", "root", "/opt/traceops/bin/run-agent"), ("sudo", "-n", "-u", "traceops-agent", "/bin/sh"), ("sudo", "bash"),
                ("sudo", "-n", "-u", "traceops-agent", "/opt/traceops/bin/run-agent", "--extra"), ()):
        with pytest.raises(ValueError):
            PrivilegedWrapperRunner(lambda: TOKEN, command=bad)


def test_the_config_json_is_the_only_payload_after_the_token_line(tmp_path):
    body = "sys.stdin.readline()\nsys.stdout.write(json.dumps(__import__('traceops.adapters.agents.base', fromlist=['x']).failed_result(json.loads(sys.stdin.read())['k']).to_dict()))"
    run = PrivilegedWrapperRunner(lambda: TOKEN, command=fake_wrapper(tmp_path, body)).run({"k": "v"})
    assert run.result.error_class == "v" and json.dumps(failed_result("v").to_dict())
