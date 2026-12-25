"""The G3-A discovery script must be read-only and must not expose credentials. Static checks; the script is not run."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "infrastructure" / "host" / "g3a-readonly-discovery.sh"
pytestmark = pytest.mark.synthetic


def code_lines():
    return [ln for ln in SCRIPT.read_text().splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


@pytest.mark.skipif(shutil.which("bash") is None, reason="no bash")
def test_the_script_parses_with_bash():
    assert subprocess.run(["bash", "-n", str(SCRIPT)]).returncode == 0


def test_no_mutating_kubernetes_or_host_command():
    code = "\n".join(code_lines())
    for verb in ("apply", "create", "delete", "patch", "edit", "replace", "label", "annotate", "scale", "rollout", "cordon", "drain", "taint",
                 "exec", "port-forward", "proxy", "auth can-i --as"):
        assert not re.search(rf"\$K\s+{re.escape(verb)}\b", code), verb
    for cmd in ("useradd", "usermod", "groupadd", "mkdir", "install ", "chmod", "chown", "rm ", "tee ", "visudo", "systemctl", "helm3 install",
                "helm3 upgrade", "ctr ", "crictl pull", "docker pull"):
        assert cmd not in code, cmd
    for ln in code_lines():  # sudo never in command position (it may appear as a word in a label or a package name)
        assert not re.search(r"(^|[;&|(]|\$\()\s*sudo\b", ln.strip()), ln
    assert not re.search(r"[^2&]>\s*[^&/]", code.replace("2>&1", "").replace("2>/dev/null", "").replace(">/dev/null", ""))  # no file writes


def test_no_secret_and_no_credential_is_requested_or_printed():
    code = "\n".join(code_lines())
    assert not re.search(r"\bsecrets?\b", code, re.I)
    raw = [ln for ln in code_lines() if "--raw" in ln]
    assert len(raw) == 1 and raw[0].rstrip().endswith("| wc -c")  # only the length of the CA data
    printing = [ln for ln in code_lines() if re.search(r"\b(echo|printf)\b", ln) and "$anon" in ln]
    assert all("@<(printf 'Authorization: Bearer %s\\n' \"$anon\")" in ln for ln in printing)  # only into the header descriptor
    assert "-H @<(printf 'Authorization: Bearer" in code  # the anonymous pull token never appears in an argument
    assert "unset anon" in code and "clientConfig" not in code and "caBundle" not in code


def test_every_requested_item_is_covered():
    text = SCRIPT.read_text()
    for needle in ("top nodes", "restartCount", "sideEffects", "failurePolicy", "namespaceSelector", "service-account-(max-token-expiration",
                   "cluster.server", "certificate-authority-data", "getent passwd traceops-agent", "traceops-node-read",
                   "networkpolicies,resourcequotas,limitranges", "helm3 list -A", "linux/arm64", "ulimit $spec", "bash --version"):
        assert needle in text, needle
