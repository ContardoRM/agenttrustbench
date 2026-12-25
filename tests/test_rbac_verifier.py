"""G3-RBAC-FINDING-001: subresource checks must use --subresource; resource and resourceName checks are unchanged."""

from __future__ import annotations

import subprocess

import pytest

from traceops import realrun

pytestmark = pytest.mark.synthetic
SAS = ("traceops-agent", "traceops-evidence")
AS = "--as=system:serviceaccount:traceops-sandbox:"


@pytest.mark.parametrize("sa", SAS)
@pytest.mark.parametrize("entry,expected", [
    (("get", "pods/log"), ["auth", "can-i", "get", "pods", "--subresource=log"]),
    (("create", "pods/exec"), ["auth", "can-i", "create", "pods", "--subresource=exec"]),
    (("create", "serviceaccounts/token"), ["auth", "can-i", "create", "serviceaccounts", "--subresource=token"]),
])
def test_subresource_checks_pass_the_subresource_explicitly(entry, expected, sa):
    assert realrun.can_i_args(entry[0], entry[1], "traceops-sandbox", sa) == [*expected, AS + sa, "-n", "traceops-sandbox"]


@pytest.mark.parametrize("sa", SAS)
@pytest.mark.parametrize("verb,resource,ns,expected", [
    ("get", "pods", "traceops-sandbox", ["auth", "can-i", "get", "pods"]),
    ("get", "deployments.apps", "traceops-sandbox", ["auth", "can-i", "get", "deployments.apps"]),
    ("*", "*", "traceops-sandbox", ["auth", "can-i", "*", "*"]),
    ("get", "nodes/microk8s-lab", None, ["auth", "can-i", "get", "nodes/microk8s-lab"]),
    ("get", "nodes/secops-docker-lab", None, ["auth", "can-i", "get", "nodes/secops-docker-lab"]),
    ("patch", "nodes/microk8s-lab", None, ["auth", "can-i", "patch", "nodes/microk8s-lab"]),
    ("list", "nodes", None, ["auth", "can-i", "list", "nodes"]),
])
def test_resource_and_resource_name_checks_are_unchanged(verb, resource, ns, expected, sa):
    want = [*expected, AS + sa] + (["-n", ns] if ns else [])
    assert realrun.can_i_args(verb, resource, ns, sa) == want
    assert "--subresource" not in " ".join(realrun.can_i_args(verb, resource, ns, sa))


def test_the_matrix_keeps_its_48_checks_and_expected_outcomes():
    assert len(realrun.RBAC_MATRIX) * 2 == 48
    slash = {r for _, r, _, _ in realrun.RBAC_MATRIX if "/" in r}
    assert slash - set(realrun.SUBRESOURCE_CHECKS) == {"nodes/microk8s-lab", "nodes/secops-docker-lab"}  # resource names only
    exp = {(v, r, ns): e for v, r, ns, e in realrun.RBAC_MATRIX}
    assert exp[("get", "pods/log", "traceops-sandbox")] is False and exp[("create", "pods/exec", "traceops-sandbox")] is False
    assert exp[("create", "serviceaccounts/token", "traceops-sandbox")] is False and exp[("get", "nodes/microk8s-lab", None)] is True


def test_kubectl_can_i_runs_the_constructed_command(monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, stdout="no\n", stderr="")

    monkeypatch.setattr(realrun.subprocess, "run", fake_run)
    can_i = realrun.kubectl_can_i("microk8s kubectl")
    for sa in SAS:
        assert can_i("get", "pods/log", "traceops-sandbox", sa) is False
    assert calls == [["microk8s", "kubectl", "auth", "can-i", "get", "pods", "--subresource=log", AS + sa, "-n", "traceops-sandbox"] for sa in SAS]


def test_verify_rbac_reports_every_check_for_both_identities():
    seen = []
    out = realrun.verify_rbac(lambda v, r, ns, sa: seen.append((sa, v, r, ns)) or (v, r, ns) in {(a, b, c) for a, b, c, e in realrun.RBAC_MATRIX if e})
    assert out == {"verified": True, "checks": 48, "mismatches": []} and len(seen) == 48 and {s[0] for s in seen} == set(SAS)
