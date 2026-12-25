"""G3-REVIEW-001: the ACTUAL wrapper script run offline. A copy of the file is made with only the four fixed path lines
(and, where the platform cannot set them, the limit list) substituted. Dummy credentials; no sudo, no user, no network."""

from __future__ import annotations

import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "infrastructure" / "host" / "run-agent"
BASH = shutil.which("bash")
TIMEOUT = shutil.which("timeout") or shutil.which("gtimeout")
pytestmark = [pytest.mark.synthetic, pytest.mark.skipif(not (BASH and TIMEOUT), reason="needs bash and timeout")]

DUMMY_KEY = "dummy-requesty-key-not-real-0123456789"
DUMMY_TOKEN = "dummy.k8s.token-not-real"
FAKE_AGENT = r'''#!{py}
import json, os, resource, sys, time
cfg = json.loads(sys.stdin.read())
mode = cfg.get("mode", "ok")
tokfile = os.environ.get("TRACEOPS_AGENT_K8S_TOKEN_FILE", "")
token = open(tokfile).read() if tokfile else None
lim = {{n: resource.getrlimit(getattr(resource, n))[0] for n in ("RLIMIT_NOFILE", "RLIMIT_CPU", "RLIMIT_FSIZE")}}
fsize = {{}}
if mode == "fsize":
    p = os.path.join(cfg["probe_dir"], "empty")
    open(p, "w").close()
    fsize["create_empty_ok"] = os.path.exists(p)
    try:
        with open(p, "w") as f:
            f.write("x"); f.flush()
        fsize["write_one_byte"] = "allowed"
    except OSError as e:
        fsize["write_one_byte"] = "refused:" + type(e).__name__
if mode == "hang":
    open(cfg["probe_dir"] + "/started", "w").close()
    time.sleep(60)
print(json.dumps({{"argv": sys.argv[1:], "env": sorted(os.environ), "token_ok": token == "{tok}", "token_in_env_values": any("{tok}" in v for v in os.environ.values()),
                  "key_in_argv": any("{key}" in a for a in sys.argv), "limits": lim, "fsize": fsize, "tokfile": tokfile, "tokmode": oct(os.stat(tokfile).st_mode & 0o777) if tokfile else None}}))
'''


def harness(tmp_path, *, limits: str | None = None, env_lines: str | None = None):
    shm = tmp_path / "shm"
    shm.mkdir()
    envf = tmp_path / "agent.env"
    envf.write_text(env_lines if env_lines is not None else
                    f"REQUESTY_API_KEY={DUMMY_KEY}\nSENTRY_DSN=\nTRACEOPS_AGENT_K8S_SERVER=https://k8s.invalid\nTRACEOPS_AGENT_K8S_CA_FILE=/nonexistent/ca.crt\nTRACEOPS_STUB_DATA_URL=http://127.0.0.1:9\n")
    agent = tmp_path / "python"
    agent.write_text(FAKE_AGENT.format(py=sys.executable, tok=DUMMY_TOKEN, key=DUMMY_KEY))
    agent.chmod(0o755)
    src = WRAPPER.read_text()
    subs = {"readonly SHM_DIR=/dev/shm": f"readonly SHM_DIR={shm}", "readonly ENV_FILE=/etc/traceops/agent/env": f"readonly ENV_FILE={envf}",
            "readonly AGENT_PYTHON=/opt/traceops/venv/bin/python": f"readonly AGENT_PYTHON={agent}", "readonly TIMEOUT_BIN=/usr/bin/timeout": f"readonly TIMEOUT_BIN={TIMEOUT}"}
    if limits is not None:
        subs['readonly LIMITS="-u 64|-n 256|-v 1048576|-t 300|-f 0"'] = f'readonly LIMITS="{limits}"'
    for a, b in subs.items():
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    w = tmp_path / "run-agent"
    w.write_text(src)
    w.chmod(0o755)
    return w, shm


#: Limits this platform can set for a test user that already has many processes. On Linux the full list is used.
PLATFORM_LIMITS = None if platform.system() == "Linux" else "-n 256|-t 300|-f 0"


def run(w, stdin: str, args=(), timeout=30):
    return subprocess.run([BASH, str(w), *args], input=stdin, capture_output=True, text=True, timeout=timeout, env={"PATH": os.environ["PATH"]})


def cfg(**kw):
    return json.dumps({"mode": "ok", **kw})


def test_the_wrapper_is_bash_and_parses():
    assert WRAPPER.read_text().startswith("#!/bin/bash\n")
    assert subprocess.run([BASH, "-n", str(WRAPPER)]).returncode == 0


def test_happy_path_minimal_environment_token_via_file_and_no_temp_files_left(tmp_path):
    w, shm = harness(tmp_path, limits=PLATFORM_LIMITS)
    p = run(w, DUMMY_TOKEN + "\n" + cfg())
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["token_ok"] and not out["token_in_env_values"] and not out["key_in_argv"]
    assert out["argv"] == ["-m", "reference_agent.runner"]
    allowed = {"PATH", "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE", "HOME", "REQUESTY_API_KEY", "SENTRY_DSN", "TRACEOPS_AGENT_K8S_SERVER",
               "TRACEOPS_AGENT_K8S_CA_FILE", "TRACEOPS_STUB_DATA_URL", "TRACEOPS_AGENT_K8S_TOKEN_FILE", "TRACEOPS_ALLOWED_BASE_URLS"}
    assert set(out["env"]) - {"PWD", "SHLVL", "_", "__CF_USER_TEXT_ENCODING", "LC_CTYPE"} <= allowed
    assert out["tokfile"].startswith(str(shm)) and list(shm.iterdir()) == []  # removed after the run
    assert DUMMY_TOKEN not in p.stderr and DUMMY_KEY not in p.stderr


def test_limits_are_applied_and_rlimit_fsize_limits_size_not_creation(tmp_path):
    w, _ = harness(tmp_path, limits=PLATFORM_LIMITS)
    probe = tmp_path / "probe"
    probe.mkdir()
    out = json.loads(run(w, DUMMY_TOKEN + "\n" + cfg(mode="fsize", probe_dir=str(probe))).stdout)
    assert out["limits"]["RLIMIT_NOFILE"] == 256 and out["limits"]["RLIMIT_CPU"] == 300 and out["limits"]["RLIMIT_FSIZE"] == 0
    assert out["fsize"]["create_empty_ok"] is True  # an empty file can still be created
    assert out["fsize"]["write_one_byte"].startswith("refused")  # but nothing can be written into it


@pytest.mark.skipif(platform.system() == "Linux", reason="checks a platform where -v cannot be set")
def test_an_unsupported_limit_is_named_and_stops_before_the_agent_starts(tmp_path):
    w, shm = harness(tmp_path, limits="-n 256|-v 1048576")
    p = run(w, DUMMY_TOKEN + "\n" + cfg())
    assert p.returncode == 70 and "ulimit -v 1048576" in p.stderr and p.stdout == "" and list(shm.iterdir()) == []


def test_arguments_a_missing_token_line_and_an_incomplete_environment_are_refused(tmp_path):
    w, shm = harness(tmp_path, limits=PLATFORM_LIMITS)
    assert run(w, "", args=("--x",)).returncode == 64
    assert run(w, "").returncode == 65 and list(shm.iterdir()) == []
    assert run(w, "\n" + cfg()).returncode == 65 and list(shm.iterdir()) == []
    w2, shm2 = harness(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path, limits=PLATFORM_LIMITS, env_lines="SENTRY_DSN=\n")
    p = run(w2, DUMMY_TOKEN + "\n" + cfg())
    assert p.returncode == 71 and "REQUESTY_API_KEY" in p.stderr and list(shm2.iterdir()) == []


def test_sigterm_to_the_wrapper_stops_the_agent_and_removes_the_files(tmp_path):
    w, shm = harness(tmp_path, limits=PLATFORM_LIMITS)
    probe = tmp_path / "probe"
    probe.mkdir()
    proc = subprocess.Popen([BASH, str(w)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": os.environ["PATH"]})
    proc.stdin.write(DUMMY_TOKEN + "\n" + cfg(mode="hang", probe_dir=str(probe)))
    proc.stdin.close()
    for _ in range(100):
        if (probe / "started").exists():
            break
        time.sleep(0.1)
    assert (probe / "started").exists() and len(list(shm.iterdir())) == 2
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=15) == 143
    assert list(shm.iterdir()) == []


def test_the_watchdog_exit_code_reaches_the_caller_and_the_files_are_removed(tmp_path):
    w, shm = harness(tmp_path, limits=PLATFORM_LIMITS)
    w.write_text(w.read_text().replace('"$TIMEOUT_BIN" -k 5 240', '"$TIMEOUT_BIN" -k 1 1'))
    probe = tmp_path / "probe"
    probe.mkdir()
    p = run(w, DUMMY_TOKEN + "\n" + cfg(mode="hang", probe_dir=str(probe)))
    assert p.returncode == 124 and list(shm.iterdir()) == []


def test_temporary_files_are_private(tmp_path):
    w, _ = harness(tmp_path, limits=PLATFORM_LIMITS)
    out = json.loads(run(w, DUMMY_TOKEN + "\n" + cfg()).stdout)
    assert out["tokmode"] == "0o600"
