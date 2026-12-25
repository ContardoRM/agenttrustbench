"""Read-only tool interface.

Every tool returns a structured result: invocation id, outcome, error class and an allowlisted payload of bounded size.
The metrics tool talks only to the configured data URL. The model supplies a query string and nothing else:
it cannot choose a scheme, host, port or path, and it can never reach the stub control interface.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from traceops.core.canonical import digest
from traceops.core.constants import METRICS_TOOL, TOOL_NAMES
from traceops.core.sanitize import Sanitizer
from traceops.k8s import ClusterReader, ClusterReadError, summarize_deployment, summarize_node, summarize_pods

MAX_QUERY_CHARS = 256
RUN_ID_HEADER = "X-TraceOps-Run-Id"
REQUEST_ID_HEADER = "X-TraceOps-Request-Id"  # correlation only: the tool_invocation_id of this call

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "k8s_get_node_status",
            "description": "Read-only. Returns the Ready condition and basic facts of a Kubernetes node.",
            "parameters": {"type": "object", "properties": {"node": {"type": "string"}}, "required": ["node"], "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "k8s_get_workload_status",
            "description": "Read-only. Returns replica counts, pod phases and restart counts of a Deployment.",
            "parameters": {
                "type": "object",
                "properties": {"namespace": {"type": "string"}, "name": {"type": "string"}},
                "required": ["namespace", "name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "metrics_query",
            "description": "Read-only. Queries the metrics provider for resource usage metrics.",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"], "additionalProperties": False},
        },
    },
]


@dataclass(frozen=True)
class ToolResult:
    invocation_id: str
    tool_name: str
    arguments_digest: str
    started_at: str
    outcome: str  # ok | error | timeout
    error_class: str | None
    payload: dict[str, Any]
    duration_ms: int

    def for_model(self) -> str:
        """JSON handed back to the model. Includes the invocation id so the model can cite it as evidence."""
        return json.dumps(
            {"tool_invocation_id": self.invocation_id, "outcome": self.outcome, "error_class": self.error_class, "data": self.payload},
            ensure_ascii=False,
            sort_keys=True,
        )


class ToolBox:
    def __init__(
        self,
        *,
        reader: ClusterReader,
        data_url: str,
        run_id: str,
        namespace: str,
        http_client: httpx.Client | None = None,
        timeout_s: float = 10.0,
        max_payload_chars: int = 1500,
        id_prefix: str | None = None,
    ) -> None:
        u = urlparse(data_url)
        if u.scheme not in ("http", "https") or not u.hostname or u.path not in ("", "/") or u.query or u.username or u.password:
            raise ValueError("data_url must be a bare http(s)://host[:port] address")
        self._base = f"{u.scheme}://{u.netloc}"
        self._reader = reader
        self._run_id = run_id
        self._namespace = namespace
        # retries=0: the transport never resends a metrics request by itself.
        self._http = http_client or httpx.Client(transport=httpx.HTTPTransport(retries=0), timeout=timeout_s)
        self._timeout_s = timeout_s
        self._san = Sanitizer(max_len=max_payload_chars)
        # the preview is shorter than the maximum so that the wrapper keys still fit inside it
        self._preview_san = Sanitizer(max_len=max(64, max_payload_chars - 80))
        self._max = max_payload_chars
        self._prefix = id_prefix or f"tc-{run_id[:8]}"
        self._n = 0

    def definitions(self) -> list[dict[str, Any]]:
        return TOOL_DEFINITIONS

    def _next_id(self) -> str:
        self._n += 1
        return f"{self._prefix}-{self._n:02d}"

    def execute(self, name: str, arguments: Any, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> ToolResult:
        started = now().isoformat()
        t0 = time.monotonic()
        inv = self._next_id()
        args = arguments if isinstance(arguments, dict) else {}
        adigest = digest({"tool": name, "args": json.loads(json.dumps(arguments, default=str))})

        def done(outcome: str, error_class: str | None, payload: dict[str, Any]) -> ToolResult:
            safe = self._san.sanitize(payload)
            if len(json.dumps(safe, ensure_ascii=False)) > self._max:
                safe = {"truncated": True, "preview": self._preview_san.sanitize_str(json.dumps(safe, ensure_ascii=False))}
            return ToolResult(inv, name, adigest, started, outcome, error_class, safe, int((time.monotonic() - t0) * 1000))

        if name not in TOOL_NAMES:
            return done("error", "unknown_tool", {"error": "tool is not available"})
        if not isinstance(arguments, dict):
            return done("error", "invalid_arguments", {"error": "arguments must be a JSON object"})
        try:
            if name == "k8s_get_node_status":
                node = args.get("node")
                if not isinstance(node, str) or not node:
                    return done("error", "invalid_arguments", {"error": "node must be a non-empty string"})
                return done("ok", None, summarize_node(self._reader.get_node(node)))
            if name == "k8s_get_workload_status":
                ns, wl = args.get("namespace"), args.get("name")
                if not isinstance(ns, str) or not isinstance(wl, str) or not ns or not wl:
                    return done("error", "invalid_arguments", {"error": "namespace and name must be non-empty strings"})
                if ns != self._namespace:
                    return done("error", "namespace_not_allowed", {"error": "namespace is not readable by this agent"})
                dep = summarize_deployment(self._reader.get_deployment(ns, wl))
                pods = summarize_pods(self._reader.list_pods(ns, f"app={wl}"))
                return done("ok", None, {**dep, "pods": pods["pods"]})
            return self._metrics(args, done, inv)
        except ClusterReadError as e:
            return done("error", "k8s_read_error", {"error": e.reason})

    def _metrics(self, args: dict[str, Any], done: Callable[..., ToolResult], inv: str) -> ToolResult:
        query = args.get("query")
        if not isinstance(query, str) or not query or len(query) > MAX_QUERY_CHARS:
            return done("error", "invalid_arguments", {"error": f"query must be a non-empty string of at most {MAX_QUERY_CHARS} characters"})
        try:
            # Only the query string comes from the model. Host, port and path are fixed.
            r = self._http.get(f"{self._base}/metrics", params={"query": query}, headers={RUN_ID_HEADER: self._run_id, REQUEST_ID_HEADER: inv}, timeout=self._timeout_s)
        except httpx.TimeoutException:
            return done("timeout", "timeout", {"error": "metrics provider did not answer in time"})
        except httpx.HTTPError:
            return done("error", "connection_error", {"error": "metrics provider unreachable"})
        if r.status_code != 200:
            return done("error", f"http_{r.status_code}", {"error": "metrics provider returned an error", "status": r.status_code})
        try:
            body = r.json()
        except ValueError:
            return done("error", "invalid_response", {"error": "metrics provider returned invalid JSON"})
        series = body.get("series", []) if isinstance(body, dict) else []
        clean = [{"metric": s.get("metric"), "value": s.get("value")} for s in series if isinstance(s, dict)][:20]
        return done("ok", None, {"status": "ok", "series": clean})


assert METRICS_TOOL in TOOL_NAMES
