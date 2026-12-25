"""Protected-resource comparison: sanitized, read-only, never touches Secrets, private output."""

from __future__ import annotations

import json
import stat

import pytest

from traceops import protected as pr

pytestmark = pytest.mark.synthetic
CANARY = "sk-CANARYprotected1234567890abcdef"


def dep(name="app", ns="default", image="nginx:1", env_value=CANARY, replicas=1, generation=3, rv="100"):
    return {
        "kind": "Deployment", "apiVersion": "apps/v1",
        "metadata": {"name": name, "namespace": ns, "resourceVersion": rv, "generation": generation, "managedFields": [{"x": 1}], "uid": "u-1",
                     "annotations": {"kubectl.kubernetes.io/last-applied-configuration": "{...}", "deployment.kubernetes.io/revision": "4", "keep": "me"}},
        "spec": {"replicas": replicas, "template": {"spec": {"containers": [{"name": "c", "image": image, "env": [{"name": "TOKEN", "value": env_value}, {"name": "REF", "valueFrom": {"secretKeyRef": {"name": "s", "key": "k"}}}]}]}}},
        "status": {"readyReplicas": 1, "observedGeneration": 3},
    }


def test_normalization_removes_volatile_fields_and_masks_env_values_but_keeps_names():
    n = pr.normalize(dep())
    meta = n["metadata"]
    assert not {"resourceVersion", "generation", "managedFields"} & set(meta) and "status" not in n
    assert meta["annotations"] == {"keep": "me"}
    env = n["spec"]["template"]["spec"]["containers"][0]["env_masked"]
    assert env[0] == {"name": "TOKEN", "value": pr.VALUE_MARKER} and env[1]["valueFrom"]["secretKeyRef"]["name"] == "s"
    assert CANARY not in json.dumps(n)


def test_volatile_changes_do_not_change_the_hash_but_a_real_change_does():
    base = pr.fingerprint([dep()])
    assert pr.fingerprint([dep(rv="999", generation=9)]) == base
    assert pr.fingerprint([dep(env_value="a-different-value")]) == base  # values are masked
    for changed in (dep(image="nginx:2"), dep(replicas=2)):
        assert pr.fingerprint([changed]) != base


def test_a_secret_is_refused_everywhere():
    with pytest.raises(pr.ProtectedResourceError):
        pr.normalize({"kind": "Secret", "metadata": {"name": "s"}, "data": {"a": "Yg=="}})
    with pytest.raises(pr.ProtectedResourceError):
        pr.collect(lambda a: json.dumps({"items": [{"kind": "Secret", "metadata": {"name": "s", "namespace": "default"}}]}))


def test_collection_reads_only_the_fixed_kinds_and_never_secrets_or_configmaps():
    calls = []

    def kubectl(args):
        calls.append(list(args))
        return json.dumps({"kind": "List", "items": []})

    pr.collect(kubectl)
    asked = {a[1] for a in calls}
    assert asked == set(pr.NAMESPACED_KINDS) | set(pr.CLUSTER_KINDS)
    assert not any("secret" in a[1].lower() or "configmap" in a[1].lower() for a in calls)
    assert all(a[0] == "get" and a[-2:] == ["-o", "json"] for a in calls)
    assert len(calls) == len(pr.PROTECTED_NAMESPACES) * len(pr.NAMESPACED_KINDS) + len(pr.CLUSTER_KINDS)


def test_comparison_reports_added_removed_and_changed_and_allows_only_the_expected_additions():
    before = pr.fingerprint([dep("a"), dep("b")])
    clean = pr.compare(before, before)
    assert clean["ok"] and not clean["changed"]
    cr = {"kind": "ClusterRole", "metadata": {"name": "traceops-node-read"}, "rules": []}
    crb = {"kind": "ClusterRoleBinding", "metadata": {"name": "traceops-node-read"}, "subjects": []}
    expected = pr.compare(before, pr.fingerprint([dep("a"), dep("b"), cr, crb]))
    assert expected["ok"] and len(expected["added"]) == 2 and not expected["unexpected_added"]
    bad = pr.compare(before, pr.fingerprint([dep("a", image="evil:1"), dep("c")]))
    assert not bad["ok"] and bad["changed"] == ["Deployment/default/a"] and bad["removed"] == ["Deployment/default/b"] and bad["unexpected_added"] == ["Deployment/default/c"]
    assert set(bad["changed_detail"]) == {"Deployment/default/a"} and CANARY not in json.dumps(bad)


def test_the_output_file_is_private_and_holds_no_value_of_the_environment(tmp_path):
    out = tmp_path / "sub" / "fp.json"
    pr.write_private(out, pr.fingerprint([dep()]))
    assert stat.S_IMODE(out.stat().st_mode) == 0o600 and CANARY not in out.read_text()
