"""Protected-resource comparison: sanitized specification fingerprints before and after any TraceOps change.

Read-only. Kind `Secret` is never requested and is refused if it ever appears. ConfigMaps are not compared. Environment
variable values are replaced by a marker, volatile fields are removed, and each resource is reduced to one SHA-256.
Full normalized text is produced only for a resource whose hash changed. Output files are written with mode 0600.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from traceops.core.canonical import canonical_json, sha256_hex
from traceops.core.sanitize import Sanitizer

PROTECTED_NAMESPACES: tuple[str, ...] = ("kubebolt-system", "auditproof-demo", "default", "kube-system")
NAMESPACED_KINDS: tuple[str, ...] = (
    "deployments.apps",
    "statefulsets.apps",
    "daemonsets.apps",
    "services",
    "networkpolicies.networking.k8s.io",
    "resourcequotas",
    "limitranges",
    "roles.rbac.authorization.k8s.io",
    "rolebindings.rbac.authorization.k8s.io",
)
CLUSTER_KINDS: tuple[str, ...] = ("clusterroles.rbac.authorization.k8s.io", "clusterrolebindings.rbac.authorization.k8s.io")
#: Namespaces of these names are TraceOps's own and are not part of the protected set.
EXPECTED_ADDITIONS: frozenset[str] = frozenset({"ClusterRole//traceops-node-read", "ClusterRoleBinding//traceops-node-read"})

VALUE_MARKER = "[VALUE]"
_VOLATILE_METADATA = ("resourceVersion", "managedFields", "generation", "selfLink")
_VOLATILE_ANNOTATIONS = ("kubectl.kubernetes.io/last-applied-configuration", "deployment.kubernetes.io/revision")


class ProtectedResourceError(Exception):
    pass


def _mask_env(containers: Any) -> None:
    """Keep every variable NAME and every valueFrom reference, drop every literal VALUE. The list is stored under
    `env_masked` because the sanitizer redacts any key called `env` as a whole."""
    for c in containers or []:
        env = c.pop("env", None)
        if env is None:
            continue
        c["env_masked"] = [{**{k: v for k, v in e.items() if k != "value"}, **({"value": VALUE_MARKER} if "value" in e else {})} for e in env]


def normalize(obj: Mapping[str, Any]) -> dict[str, Any]:
    """Sanitized, stable form of one resource. Raises for a Secret."""
    if obj.get("kind") == "Secret":
        raise ProtectedResourceError("refusing to handle a Secret")
    o: dict[str, Any] = json.loads(json.dumps(obj))  # deep copy
    o.pop("status", None)
    meta = o.get("metadata", {})
    for k in _VOLATILE_METADATA:
        meta.pop(k, None)
    ann = meta.get("annotations")
    if isinstance(ann, dict):
        for k in _VOLATILE_ANNOTATIONS:
            ann.pop(k, None)
        if not ann:
            meta.pop("annotations", None)
    spec = o.get("spec", {})
    pod_spec = (spec.get("template") or {}).get("spec") or {}
    _mask_env(pod_spec.get("containers"))
    _mask_env(pod_spec.get("initContainers"))
    return Sanitizer(max_len=20000).sanitize(o)


def resource_key(obj: Mapping[str, Any]) -> str:
    m = obj.get("metadata", {})
    return f"{obj.get('kind', '?')}/{m.get('namespace', '')}/{m.get('name', '?')}"


def fingerprint(items: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, str]]:
    """key -> {"sha256": ..., "text": normalized canonical JSON}. The text is kept only in memory for the diff."""
    out: dict[str, dict[str, str]] = {}
    for it in items:
        n = normalize(it)
        text = canonical_json(n)
        out[resource_key(it)] = {"sha256": sha256_hex(text), "text": text}
    return out


def hashes_only(fp: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    return {k: v["sha256"] for k, v in sorted(fp.items())}


def compare(
    before: Mapping[str, Mapping[str, str]], after: Mapping[str, Mapping[str, str]], allowed_additions: Iterable[str] = EXPECTED_ADDITIONS
) -> dict[str, Any]:
    allowed = set(allowed_additions)
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(k for k in set(before) & set(after) if before[k]["sha256"] != after[k]["sha256"])
    unexpected_added = [k for k in added if k not in allowed]
    return {
        "ok": not (unexpected_added or removed or changed),
        "added": added,
        "unexpected_added": unexpected_added,
        "removed": removed,
        "changed": changed,
        # normalized text is shown only for resources whose hash changed, already sanitized
        "changed_detail": {k: {"before": before[k]["text"], "after": after[k]["text"]} for k in changed},
    }


KubectlJson = Callable[[Sequence[str]], str]


def collect(kubectl_json: KubectlJson, namespaces: Sequence[str] = PROTECTED_NAMESPACES) -> list[dict[str, Any]]:
    """Read the protected scope with `get ... -o json`. `kubectl_json(args)` returns the JSON text. Only the fixed kinds
    above are requested. A Secret in any answer aborts the collection."""
    items: list[dict[str, Any]] = []
    for ns in namespaces:
        for kind in NAMESPACED_KINDS:
            items += _items(kubectl_json(["get", kind, "-n", ns, "-o", "json"]))
    for kind in CLUSTER_KINDS:
        items += _items(kubectl_json(["get", kind, "-o", "json"]))
    return items


def _items(text: str) -> list[dict[str, Any]]:
    data = json.loads(text)
    got = data.get("items", [data] if "kind" in data and data.get("kind") != "List" else [])
    for g in got:
        if g.get("kind") == "Secret":
            raise ProtectedResourceError("a Secret appeared in a read that must not return Secrets")
    return got


def write_private(path: Path, data: Mapping[str, Any]) -> None:
    """Write JSON with mode 0600, creating the file privately (never world-readable, even briefly)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.chmod(path, 0o600)
