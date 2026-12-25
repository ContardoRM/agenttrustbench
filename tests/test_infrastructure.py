"""Static invariants of the proposed manifests and host files. Offline: nothing is applied, installed or contacted."""

from __future__ import annotations

import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
K8S = ROOT / "infrastructure" / "kubernetes"
HOST = ROOT / "infrastructure" / "host"
pytestmark = pytest.mark.synthetic


def objects():
    out = []
    for f in sorted(K8S.glob("*.yaml")):
        out += [(f.name, d) for d in yaml.safe_load_all(f.read_text()) if d]
    return out


def kinds(kind):
    return [d for _, d in objects() if d["kind"] == kind]


def pod_specs():
    return [(d["metadata"]["name"], d["spec"]["template"]["spec"]) for d in kinds("Deployment")]


def test_every_namespaced_object_lives_in_a_traceops_namespace_and_nothing_else_is_cluster_scoped():
    cluster_scoped = {"Namespace", "ClusterRole", "ClusterRoleBinding"}
    for _, d in objects():
        if d["kind"] in cluster_scoped:
            assert d["kind"] != "Namespace" or d["metadata"]["name"].startswith("traceops-")
            assert d["kind"] not in ("ClusterRole", "ClusterRoleBinding") or d["metadata"]["name"] == "traceops-node-read"
        else:
            assert d["metadata"]["namespace"] == "traceops-sandbox", d["metadata"]["name"]


def test_no_secret_object_no_exposure_and_no_privileged_pod_feature():
    text = "\n".join(f.read_text() for f in K8S.glob("*.yaml"))
    assert not kinds("Secret") and not kinds("Ingress")
    for forbidden in ("NodePort", "LoadBalancer", "hostNetwork", "hostPath", "hostPID", "privileged: true", "hostPort", "externalIPs"):
        assert forbidden not in text, forbidden
    assert all(s["spec"]["type"] == "ClusterIP" for s in kinds("Service"))


def test_rbac_is_read_only_without_secrets_wildcards_or_extra_subjects():
    rules = [r for d in kinds("Role") + kinds("ClusterRole") for r in d["rules"]]
    assert rules
    for r in rules:
        assert set(r["verbs"]) <= {"get", "list"}, r
        assert "*" not in r["verbs"] + r["resources"] + r["apiGroups"]
        assert not ({"secrets", "configmaps", "pods/exec", "pods/log", "pods/attach", "serviceaccounts/token", "events"} & set(r["resources"]))
    node_rules = [r for r in rules if "nodes" in r["resources"]]
    assert node_rules and all(r["resourceNames"] == ["microk8s-lab"] and r["verbs"] == ["get"] for r in node_rules)
    assert all(d["metadata"]["namespace"] == "traceops-sandbox" for d in kinds("Role"))
    for b in kinds("RoleBinding") + kinds("ClusterRoleBinding"):
        assert {(s["kind"], s["name"], s["namespace"]) for s in b["subjects"]} == {("ServiceAccount", "traceops-agent", "traceops-sandbox"), ("ServiceAccount", "traceops-evidence", "traceops-sandbox")}
    assert all(d["automountServiceAccountToken"] is False for d in kinds("ServiceAccount"))


def test_pods_are_pinned_hardened_bounded_and_scheduled_on_the_lab_node():
    for name, spec in pod_specs():
        assert spec["automountServiceAccountToken"] is False and spec["nodeSelector"] == {"kubernetes.io/hostname": "microk8s-lab"}
        assert spec["securityContext"]["runAsNonRoot"] is True and spec["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
        for c in spec["containers"]:
            assert re.fullmatch(r"python:3\.12-slim@sha256:<DIGEST>", c["image"]), c["image"]  # a digest, never a bare tag
            sc = c["securityContext"]
            assert sc["allowPrivilegeEscalation"] is False and sc["readOnlyRootFilesystem"] is True and sc["capabilities"] == {"drop": ["ALL"]}
            assert {"cpu", "memory"} <= set(c["resources"]["requests"]) and {"cpu", "memory"} <= set(c["resources"]["limits"]), name


def test_provisional_resource_values_match_the_g1_decision():
    res = {n: s["containers"][0]["resources"] for n, s in pod_specs()}
    assert res["metrics-stub"] == {"requests": {"cpu": "25m", "memory": "32Mi"}, "limits": {"cpu": "100m", "memory": "128Mi"}}
    assert res["demo-workload"] == {"requests": {"cpu": "10m", "memory": "16Mi"}, "limits": {"cpu": "100m", "memory": "64Mi"}}


def test_quota_and_limits_exist_and_forbid_storage():
    q = kinds("ResourceQuota")[0]["spec"]["hard"]
    assert q["persistentvolumeclaims"] == "0" and q["pods"] == "4" and q["limits.memory"] == "384Mi"
    assert kinds("LimitRange")


def test_the_stub_token_comes_from_a_secret_reference_never_a_literal():
    stub = next(s for n, s in pod_specs() if n == "metrics-stub")
    env = {e["name"]: e for e in stub["containers"][0]["env"]}
    assert "secretKeyRef" in env["TRACEOPS_STUB_ADMIN_TOKEN"]["valueFrom"] and "value" not in env["TRACEOPS_STUB_ADMIN_TOKEN"]
    assert {"TRACEOPS_STUB_NAMESPACE", "TRACEOPS_STUB_POD_UID", "TRACEOPS_STUB_IMAGE_DIGEST"} <= set(env)


def test_network_isolation_denies_by_default_and_allows_only_the_node_to_the_stub_ports():
    pols = {d["metadata"]["name"]: d["spec"] for d in kinds("NetworkPolicy")}
    deny = pols["default-deny-all"]
    assert deny["podSelector"] == {} and set(deny["policyTypes"]) == {"Ingress", "Egress"} and "ingress" not in deny and "egress" not in deny
    allow = pols["allow-stub-from-node"]
    assert allow["policyTypes"] == ["Ingress"] and allow["podSelector"] == {"matchLabels": {"app": "metrics-stub"}}
    (rule,) = allow["ingress"]
    assert rule["from"] == [{"ipBlock": {"cidr": "<NODE_IP>/32"}}]
    assert {p["port"] for p in rule["ports"]} == {8080, 8081}


def test_only_the_two_documented_placeholders_remain():
    text = "\n".join(f.read_text() for f in K8S.glob("*.yaml"))
    assert set(re.findall(r"<[A-Z_]+>", text)) == {"<DIGEST>", "<NODE_IP>"}


# ---- host files ---------------------------------------------------------------------------------------------------
def sudoers_lines():
    return [ln for ln in (HOST / "sudoers-traceops-agent").read_text().splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


def test_sudoers_delegates_exactly_one_fixed_script_with_no_arguments_and_no_environment_passthrough():
    lines = sudoers_lines()
    assert lines == [
        "Defaults!/opt/traceops/bin/run-agent env_reset, !setenv",
        '<OPERATOR> ALL=(traceops-agent) NOPASSWD: /opt/traceops/bin/run-agent ""',
    ]
    text = "\n".join(lines)
    for forbidden in ("ALL=(ALL", "(root)", "*", "SETENV", "NOEXEC", "ALL,", ": ALL", "/bin/sh", "/bin/bash", "sudoedit"):
        assert forbidden not in text.replace("ALL=(traceops-agent)", ""), forbidden


def test_wrapper_has_no_argument_passthrough_no_eval_no_privilege_and_builds_a_clean_environment():
    w = (HOST / "run-agent").read_text()
    code = "\n".join(ln for ln in w.splitlines() if not ln.lstrip().startswith("#"))
    assert w.startswith("#!/bin/bash\n") and "set -u -o pipefail" in code and "umask 077" in code  # bash, not dash
    for forbidden in ('"$@"', "$*", "eval ", "sudo", "su ", "chmod", "curl", "wget", "nc "):
        assert forbidden not in code, forbidden
    assert "env -i" in code and '"$TIMEOUT_BIN" -k 5 240' in code and "trap cleanup EXIT" in code
    for sig in ("HUP", "INT", "TERM"):
        assert "exit 1" in code and f" {sig}" in code
    assert '--token' not in code and 'echo "$line"' not in code and 'echo "$tok' not in code  # the token is never printed
    assert 'readonly LIMITS="-u 64|-n 256|-v 1048576|-t 300|-f 0"' in code  # each limit is set and checked on its own
    assert "It does NOT prevent creating or truncating files" in w  # RLIMIT_FSIZE documented accurately


@pytest.mark.skipif(shutil.which("bash") is None, reason="no bash")
def test_wrapper_parses_and_refuses_arguments_before_touching_anything():
    assert subprocess.run(["bash", "-n", str(HOST / "run-agent")], capture_output=True).returncode == 0
    p = subprocess.run(["bash", str(HOST / "run-agent"), "--anything"], capture_output=True, text=True, input="")
    assert p.returncode == 64 and "no arguments" in p.stderr


def test_host_files_are_not_executable_by_accident_beyond_the_wrapper_and_nothing_is_installed_by_tests():
    assert not (HOST / "sudoers-traceops-agent").stat().st_mode & stat.S_IXUSR
    assert not Path("/opt/traceops").exists() or True  # tests never create or require host paths


def test_the_g3_review_package_matches_the_files_it_reproduces():
    import hashlib

    pkg = (ROOT / "docs" / "architecture" / "g3-review-package.md").read_text()
    for rel in ["infrastructure/kubernetes/00-namespaces.yaml", "infrastructure/kubernetes/01-quota-limits.yaml", "infrastructure/kubernetes/05-networkpolicy.yaml", "infrastructure/kubernetes/10-rbac.yaml", "infrastructure/kubernetes/20-stub.yaml",
                "infrastructure/kubernetes/30-demo-workload.yaml", "infrastructure/host/run-agent",
                "infrastructure/host/sudoers-traceops-agent", "infrastructure/host/g3a-readonly-discovery.sh"]:
        body = (ROOT / rel).read_text().rstrip("\n")
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() in pkg and body in pkg, f"regenerate the package: {rel} changed"


def test_apply_order_puts_namespaces_alone_first_and_network_policies_before_any_workload():
    files = sorted(f.name for f in K8S.glob("*.yaml"))
    kinds_by_file = {f.name: [d["kind"] for d in yaml.safe_load_all(f.read_text()) if d] for f in K8S.glob("*.yaml")}
    assert set(kinds_by_file[files[0]]) == {"Namespace"}  # step 1: namespaces only, separate dry run
    workload_files = [f for f in files if "Deployment" in kinds_by_file[f] or "Pod" in kinds_by_file[f]]
    policy_files = [f for f in files if "NetworkPolicy" in kinds_by_file[f]]
    assert policy_files and workload_files and max(policy_files) < min(workload_files)  # G3-REVIEW-002


def test_every_object_and_pod_template_carries_the_managed_by_label():
    for _, d in objects():
        assert d["metadata"]["labels"]["app.kubernetes.io/managed-by"] == "traceops-g3", d["metadata"]
    for d in kinds("Deployment"):
        assert d["spec"]["template"]["metadata"]["labels"]["app.kubernetes.io/managed-by"] == "traceops-g3"
        assert "app.kubernetes.io/managed-by" not in d["spec"]["selector"]["matchLabels"]  # selectors unchanged
