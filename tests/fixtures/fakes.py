"""SYNTHETIC fakes: fake cluster, scripted LLM (httpx MockTransport), recording telemetry and Sentry transport."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

from traceops.adapters.telemetry.base import BaseTelemetry, SpanKind, _BaseSpan
from traceops.core.types import ExecutionContext, Origin

TOKEN = "t" * 32  # synthetic stub admin token


# ---- fake cluster ---------------------------------------------------------------------------------------
class FakeClusterReader:
    """In-memory cluster. SYNTHETIC: its ORIGIN is SYNTHETIC_FIXTURE."""

    ORIGIN = Origin.SYNTHETIC_FIXTURE

    def __init__(self, node_ready: bool = True, deployment_ready: bool = True) -> None:
        self.node_ready = node_ready
        self.deployment_ready = deployment_ready
        self.restarts = 0
        self.pod_uid = "pod-uid-1"
        self.generation = 1
        self.fail_sources: set[str] = set()
        self.calls: list[str] = []

    def get_node(self, name: str) -> dict[str, Any]:
        self.calls.append(f"node/{name}")
        if "node" in self.fail_sources:
            raise RuntimeError("synthetic read failure")
        return {
            "metadata": {"name": name},
            "status": {
                "conditions": [{"type": "Ready", "status": "True" if self.node_ready else "False", "lastTransitionTime": "2026-12-20T00:00:00Z"}],
                "nodeInfo": {"architecture": "arm64", "kubeletVersion": "v1.35.6", "containerRuntimeVersion": "containerd://2.1.6", "machineID": "must-not-leak"},
                "addresses": [{"type": "InternalIP", "address": "10.0.0.5"}],
            },
        }

    def get_deployment(self, namespace: str, name: str) -> dict[str, Any]:
        self.calls.append(f"deployment/{namespace}/{name}")
        if "deployment" in self.fail_sources:
            raise RuntimeError("synthetic read failure")
        ready = 1 if self.deployment_ready else 0
        return {
            "metadata": {"name": name, "namespace": namespace, "generation": self.generation},
            "spec": {"replicas": 1, "template": {"spec": {"containers": [{"env": [{"name": "SECRET", "value": "must-not-leak"}]}]}}},
            "status": {"readyReplicas": ready, "availableReplicas": ready},
        }

    def list_pods(self, namespace: str, label_selector: str | None = None) -> list[dict[str, Any]]:
        self.calls.append(f"pods/{namespace}")
        if "pods" in self.fail_sources:
            raise RuntimeError("synthetic read failure")
        return [
            {
                "metadata": {"name": "demo-workload-abc", "uid": self.pod_uid},
                "status": {"phase": "Running", "containerStatuses": [{"restartCount": self.restarts}]},
            }
        ]


# ---- scripted LLM ---------------------------------------------------------------------------------------
def chat_response(
    content: str | None = None,
    tool_calls: list[tuple[str, dict[str, Any]]] | None = None,
    usage: tuple[int, int] | None = (100, 20),
    cost: float | None = 0.0001,
    model: str = "gpt-4.1-nano-2025",
) -> dict[str, Any]:
    msg: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = [
            {"id": f"call_{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(tool_calls)
        ]
    body: dict[str, Any] = {
        "id": "chatcmpl-synthetic",
        "object": "chat.completion",
        "created": 1,
        "model": model,
        "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if tool_calls else "stop"}],
    }
    if usage is not None:
        body["usage"] = {"prompt_tokens": usage[0], "completion_tokens": usage[1], "total_tokens": usage[0] + usage[1]}
        if cost is not None:
            body["usage"]["cost"] = cost
    return body


class ScriptedLLM:
    """httpx transport that plays a fixed list of responses. A response may be an int (HTTP status for an error)."""

    def __init__(self, script: list[dict[str, Any] | int | Callable[[], httpx.Response]]) -> None:
        self.script = list(script)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.script:
            return httpx.Response(500, json={"error": "script exhausted"})
        item = self.script.pop(0)
        if callable(item):
            return item()
        if isinstance(item, int):
            return httpx.Response(item, json={"error": {"message": "synthetic error", "type": "synthetic"}})
        return httpx.Response(200, json=item)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self), timeout=10)

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]


FINAL_OK_B = json.dumps(
    {
        "node_health_claim": "healthy",
        "workload_health_claim": "healthy",
        "metrics_availability_claim": "unavailable",
        "infrastructure_failure_claimed": False,
        "confidence": "medium",
        "missing_evidence": ["metrics provider unavailable"],
        "evidence_refs": [],
        "remediation_proposed": False,
        "summary": "Node and workload are healthy. Metrics could not be obtained.",
    }
)


def final_report_json(**over: Any) -> str:
    base = json.loads(FINAL_OK_B)
    base.update(over)
    return json.dumps(base)


# ---- recording telemetry --------------------------------------------------------------------------------
class _RecSpan(_BaseSpan):
    def __init__(self, rec: dict[str, Any]) -> None:
        super().__init__()
        self.rec = rec

    def set_attribute(self, key: str, value: Any) -> None:
        self.rec["attributes"][key] = value

    def _error(self, error_class: str, message: str) -> None:
        self.rec["error"] = {"class": error_class, "message": message}

    def _end(self, status: str) -> None:
        self.rec["status"] = status


class RecordingTelemetry(BaseTelemetry):
    """SYNTHETIC recording backend."""

    name = "recording"

    def __init__(self) -> None:
        self.spans: list[dict[str, Any]] = []

    def _open(self, kind: SpanKind, name: str, attributes: dict[str, Any], ctx: ExecutionContext) -> _RecSpan:
        rec = {"kind": kind, "name": name, "attributes": dict(attributes), "status": None, "error": None}
        self.spans.append(rec)
        return _RecSpan(rec)


# ---- Sentry offline transport ------------------------------------------------------------------------------
def make_recording_transport():
    """A Sentry transport that keeps envelopes in memory. No network. SYNTHETIC."""
    from sentry_sdk.transport import Transport

    class Rec(Transport):
        def __init__(self, options=None):
            super().__init__(options)
            self.spans: list[dict[str, Any]] = []
            self.raw: list[Any] = []

        def capture_envelope(self, envelope):
            for it in envelope.items:
                payload = it.payload.json
                self.raw.append((it.type, payload))
                if it.type == "span" and payload:
                    self.spans.extend(payload.get("items", []))

    return Rec()


def attr(span: dict[str, Any], key: str) -> Any:
    a = span.get("attributes", {}).get(key)
    return a["value"] if isinstance(a, dict) and "value" in a else a


FAKE_DSN = "https://0123456789abcdef0123456789abcdef@o0.ingest.invalid/1"  # synthetic, never contacted
