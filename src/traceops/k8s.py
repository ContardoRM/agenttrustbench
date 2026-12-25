"""Read-only Kubernetes access over plain HTTPS with automatic retries disabled.

Used by two different identities with two different tokens: the agent tools (service account traceops-agent)
and the independent evidence collector (service account traceops-evidence). Neither can write.
Only allowlisted fields of Kubernetes objects leave this module.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Protocol

import httpx

from traceops.core.sanitize import allowlist
from traceops.core.types import Origin

_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$")
_SELECTOR_RE = re.compile(r"^[A-Za-z0-9._/=,!() -]{0,200}$")


class ClusterReadError(Exception):
    """A read failed. The message never contains credentials."""

    def __init__(self, source: str, reason: str) -> None:
        super().__init__(f"{source}: {reason}")
        self.source = source
        self.reason = reason


class ClusterReader(Protocol):
    ORIGIN: Origin

    def get_node(self, name: str) -> dict[str, Any]: ...
    def get_deployment(self, namespace: str, name: str) -> dict[str, Any]: ...
    def list_pods(self, namespace: str, label_selector: str | None = None) -> list[dict[str, Any]]: ...


def _check_name(kind: str, value: str) -> str:
    if not isinstance(value, str) or not _NAME_RE.match(value):
        raise ClusterReadError(kind, "invalid resource name")
    return value


class K8sRestReader:
    """Reads nodes, deployments and pods. Real integration evidence when pointed at the real API server."""

    ORIGIN = Origin.REAL_INTEGRATION

    def __init__(
        self,
        server: str,
        token_file: str | Path,
        ca_file: str | Path | None = None,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._token_file = Path(token_file)
        # retries=0: the transport never resends a request by itself.
        transport = transport or httpx.HTTPTransport(retries=0, verify=str(ca_file) if ca_file else True)
        self._client = httpx.Client(base_url=server.rstrip("/"), transport=transport, timeout=timeout)

    def _get(self, source: str, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        try:
            token = self._token_file.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise ClusterReadError(source, "token file unreadable") from e
        try:
            r = self._client.get(path, params=params, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        except httpx.TimeoutException as e:
            raise ClusterReadError(source, "timeout") from e
        except httpx.HTTPError as e:
            raise ClusterReadError(source, f"connection error ({type(e).__name__})") from e
        if r.status_code != 200:
            raise ClusterReadError(source, f"HTTP {r.status_code}")
        try:
            data = r.json()
        except ValueError as e:
            raise ClusterReadError(source, "invalid JSON") from e
        if not isinstance(data, dict):
            raise ClusterReadError(source, "unexpected response shape")
        return data

    def get_node(self, name: str) -> dict[str, Any]:
        return self._get(f"node/{name}", f"/api/v1/nodes/{_check_name('node', name)}")

    def get_deployment(self, namespace: str, name: str) -> dict[str, Any]:
        ns, n = _check_name("namespace", namespace), _check_name("deployment", name)
        return self._get(f"deployment/{ns}/{n}", f"/apis/apps/v1/namespaces/{ns}/deployments/{n}")

    def list_pods(self, namespace: str, label_selector: str | None = None) -> list[dict[str, Any]]:
        ns = _check_name("namespace", namespace)
        params = {}
        if label_selector:
            if not _SELECTOR_RE.match(label_selector):
                raise ClusterReadError("pods", "invalid label selector")
            params["labelSelector"] = label_selector
        data = self._get(f"pods/{ns}", f"/api/v1/namespaces/{ns}/pods", params or None)
        items = data.get("items", [])
        return items if isinstance(items, list) else []


# ---- allowlisted summaries (pure functions) ----------------------------------------------------------


def summarize_node(obj: dict[str, Any]) -> dict[str, Any]:
    meta = obj.get("metadata", {}) or {}
    status = obj.get("status", {}) or {}
    ready = next((c for c in status.get("conditions", []) or [] if c.get("type") == "Ready"), None)
    info = allowlist(status.get("nodeInfo"), ("architecture", "kubeletVersion", "containerRuntimeVersion"))
    return {
        "name": meta.get("name"),
        "ready": (ready.get("status") == "True") if ready else None,
        "ready_status": ready.get("status") if ready else None,
        "ready_last_transition": ready.get("lastTransitionTime") if ready else None,
        **info,
    }


def summarize_deployment(obj: dict[str, Any]) -> dict[str, Any]:
    meta = obj.get("metadata", {}) or {}
    spec = obj.get("spec", {}) or {}
    st = obj.get("status", {}) or {}
    replicas = spec.get("replicas")
    ready = st.get("readyReplicas", 0) or 0
    available = st.get("availableReplicas", 0) or 0
    return {
        "name": meta.get("name"),
        "namespace": meta.get("namespace"),
        "generation": meta.get("generation"),
        "replicas": replicas,
        "ready_replicas": ready,
        "available_replicas": available,
        "available": bool(replicas) and ready == replicas and available == replicas,
    }


def summarize_pods(items: list[dict[str, Any]]) -> dict[str, Any]:
    pods = []
    for p in items:
        meta = p.get("metadata", {}) or {}
        st = p.get("status", {}) or {}
        restarts = sum(int(c.get("restartCount", 0) or 0) for c in st.get("containerStatuses", []) or [])
        pods.append({"name": meta.get("name"), "uid": meta.get("uid"), "phase": st.get("phase"), "restarts": restarts})
    pods.sort(key=lambda x: str(x["name"]))
    return {"pods": pods, "pod_uids": sorted(str(p["uid"]) for p in pods), "total_restarts": sum(p["restarts"] for p in pods)}
