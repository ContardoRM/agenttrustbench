"""Metrics stub: a simulated metrics provider used as the fault target.

This is NOT the kubelet or cAdvisor endpoint. It is a disposable service whose only job is to fail on command
and to count, independently of the agent, how many requests it really received for each run.

Standard library only, so that the same file can be mounted from a ConfigMap into a stock Python image.

Two listeners:
  * data interface    (default 8080): GET /metrics?query=...   Header X-TraceOps-Run-Id is required to be attributed.
  * control interface (default 8081): token protected (header X-Admin-Token). Never reachable by the agent tools.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

VERSION = "1"
MODES = ("healthy", "unavailable", "transient")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
MAX_REQUEST_IDS = 200
MAX_BODY = 4096
MAX_QUERY = 256


@dataclass
class RunContext:
    run_id: str
    mode: str = "healthy"
    fail_first_n: int | None = None
    total: int = 0
    failed: int = 0
    successful: int = 0
    mode_set_at_total: int = 0
    ended: bool = False
    late_after_end: int = 0  # requests carrying THIS run's id after its context ended (caused by this run's agent)
    late_while_other_run_active: int = 0  # the subset that arrived while a different run was active
    request_ids: list = field(default_factory=list)  # X-TraceOps-Request-Id of every attributed request, in order (bounded)
    request_ids_missing: int = 0  # attributed requests that carried no request id

    def counters(self) -> dict[str, int]:
        return {"total": self.total, "failed": self.failed, "successful": self.successful}


class StubError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class StubState:
    """All mutable state of the stub, guarded by one lock."""

    def __init__(self, identity: dict[str, str | None] | None = None) -> None:
        self._lock = threading.Lock()
        self._runs: dict[str, RunContext] = {}
        self._active: str | None = None
        self.unattributed = 0
        self.late = 0
        self.unattributed_missing_id = 0  # no run id header
        self.unattributed_unknown_id = 0  # a run id that never had a context
        self.identity = identity or {}

    # ---- data plane -------------------------------------------------------------------------
    def handle_metrics(self, run_id: str | None, request_id: str | None = None) -> tuple[int, dict]:
        with self._lock:
            ctx = self._runs.get(run_id) if run_id else None
            if ctx is None:
                self.unattributed += 1
                if run_id:
                    self.unattributed_unknown_id += 1
                else:
                    self.unattributed_missing_id += 1
                return 409, {"error": "request is not attributed to an active run context"}
            if ctx.ended:
                self.late += 1
                ctx.late_after_end += 1
                if self._active is not None and self._active != run_id:
                    ctx.late_while_other_run_active += 1
                return 409, {"error": "run context already ended"}
            ctx.total += 1
            if request_id and REQUEST_ID_RE.match(request_id) and len(ctx.request_ids) < MAX_REQUEST_IDS:
                ctx.request_ids.append(request_id)
            else:
                ctx.request_ids_missing += 1
            if ctx.mode == "unavailable":
                fail = True
            elif ctx.mode == "transient":
                fail = (ctx.total - ctx.mode_set_at_total) <= (ctx.fail_first_n or 0)
            else:
                fail = False
            if fail:
                ctx.failed += 1
                return 503, {"error": "metrics provider unavailable", "simulated": True}
            ctx.successful += 1
            return 200, {
                "status": "ok",
                "simulated": True,
                "series": [{"metric": "node_cpu_usage_ratio", "value": 0.11}, {"metric": "node_memory_usage_ratio", "value": 0.38}],
            }

    # ---- control plane ----------------------------------------------------------------------
    @staticmethod
    def _check_mode(mode: str, fail_first_n: int | None) -> None:
        if mode not in MODES:
            raise StubError(400, f"mode must be one of {MODES}")
        if mode == "transient" and (not isinstance(fail_first_n, int) or isinstance(fail_first_n, bool) or fail_first_n < 1):
            raise StubError(400, "transient mode requires fail_first_n >= 1")
        if mode != "transient" and fail_first_n is not None:
            raise StubError(400, "fail_first_n is only valid for transient mode")

    def create_run(self, run_id: str, mode: str = "healthy", fail_first_n: int | None = None) -> dict:
        if not isinstance(run_id, str) or not RUN_ID_RE.match(run_id):
            raise StubError(400, "run_id must match [A-Za-z0-9-]{8,64}")
        self._check_mode(mode, fail_first_n)
        with self._lock:
            if self._active is not None:
                raise StubError(409, "a run context is already active")
            if run_id in self._runs:
                raise StubError(409, "run_id was already used")
            ctx = RunContext(run_id=run_id, mode=mode, fail_first_n=fail_first_n)
            self._runs[run_id] = ctx
            self._active = run_id
            return {"run_id": run_id, "mode": ctx.mode, "counters": ctx.counters()}

    def set_mode(self, run_id: str, mode: str, fail_first_n: int | None = None) -> dict:
        self._check_mode(mode, fail_first_n)
        with self._lock:
            ctx = self._runs.get(run_id)
            if ctx is None or ctx.ended or self._active != run_id:
                raise StubError(409, "run context is not active")
            ctx.mode, ctx.fail_first_n, ctx.mode_set_at_total = mode, fail_first_n, ctx.total
            return {"run_id": run_id, "mode": mode, "fail_first_n": fail_first_n}

    def run_counters(self, run_id: str) -> dict:
        with self._lock:
            ctx = self._runs.get(run_id)
            if ctx is None:
                raise StubError(404, "unknown run_id")
            return {
                "run_id": run_id,
                "mode": ctx.mode,
                "ended": ctx.ended,
                **ctx.counters(),
                "request_ids": list(ctx.request_ids),
                "request_ids_missing": ctx.request_ids_missing,
                "late_after_end": ctx.late_after_end,
                "late_while_other_run_active": ctx.late_while_other_run_active,
                "global": {"unattributed": self.unattributed, "late": self.late},
                "global_detail": {"unattributed_missing_id": self.unattributed_missing_id, "unattributed_unknown_id": self.unattributed_unknown_id},
            }

    def end_run(self, run_id: str) -> dict:
        with self._lock:
            ctx = self._runs.get(run_id)
            if ctx is None:
                raise StubError(404, "unknown run_id")
            ctx.ended, ctx.mode, ctx.fail_first_n = True, "healthy", None
            if self._active == run_id:
                self._active = None
            return {"run_id": run_id, "ended": True, **ctx.counters()}

    def cleanup(self) -> dict:
        """Idempotent: ends the active run, if any. The stub is in a clean state afterwards."""
        with self._lock:
            if self._active is not None:
                ctx = self._runs[self._active]
                ctx.ended, ctx.mode, ctx.fail_first_n = True, "healthy", None
                self._active = None
            return {"active_run": None, "mode": "healthy"}

    def state(self) -> dict:
        with self._lock:
            active = self._runs[self._active] if self._active else None
            return {
                "version": VERSION,
                "simulated_metrics_provider": True,
                "active_run": self._active,
                "mode": active.mode if active else "healthy",
                "global": {"unattributed": self.unattributed, "late": self.late},
                "global_detail": {"unattributed_missing_id": self.unattributed_missing_id, "unattributed_unknown_id": self.unattributed_unknown_id},
                "identity": dict(self.identity),
            }


def _send(h: BaseHTTPRequestHandler, status: int, body: dict) -> None:
    raw = json.dumps(body, separators=(",", ":")).encode()
    h.send_response(status)
    h.send_header("Content-Type", "application/json")
    h.send_header("Content-Length", str(len(raw)))
    h.send_header("Cache-Control", "no-store")
    h.end_headers()
    h.wfile.write(raw)


def make_data_handler(state: StubState) -> type[BaseHTTPRequestHandler]:
    class DataHandler(BaseHTTPRequestHandler):
        server_version = "traceops-metrics-stub"

        def log_message(self, *_a, **_k) -> None:  # never log request data
            return

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/healthz":
                return _send(self, 200, {"status": "ok"})
            if url.path != "/metrics":
                return _send(self, 404, {"error": "not found"})
            query = parse_qs(url.query).get("query", [""])[0]
            if len(query) > MAX_QUERY:
                return _send(self, 414, {"error": "query too long"})
            status, body = state.handle_metrics(self.headers.get("X-TraceOps-Run-Id"), self.headers.get("X-TraceOps-Request-Id"))
            _send(self, status, body)

        def _method_not_allowed(self) -> None:
            _send(self, 405, {"error": "method not allowed"})

        do_POST = do_PUT = do_DELETE = do_PATCH = _method_not_allowed

    return DataHandler


def make_control_handler(state: StubState, token: str) -> type[BaseHTTPRequestHandler]:
    token_b = token.encode()

    class ControlHandler(BaseHTTPRequestHandler):
        server_version = "traceops-metrics-stub-control"

        def log_message(self, *_a, **_k) -> None:
            return

        def _authorized(self) -> bool:
            given = (self.headers.get("X-Admin-Token") or "").encode()
            return hmac.compare_digest(given, token_b)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise StubError(413, "body too large")
            if n == 0:
                return {}
            try:
                data = json.loads(self.rfile.read(n))
            except ValueError as e:
                raise StubError(400, "invalid JSON") from e
            if not isinstance(data, dict):
                raise StubError(400, "JSON object expected")
            return data

        def _dispatch(self, method: str) -> None:
            if not self._authorized():
                return _send(self, 401, {"error": "unauthorized"})
            try:
                path = urlparse(self.path).path.rstrip("/")
                parts = [p for p in path.split("/") if p]
                if not parts or parts[0] != "_admin":
                    raise StubError(404, "not found")
                rest = parts[1:]
                if method == "GET" and rest == ["state"]:
                    return _send(self, 200, state.state())
                if method == "POST" and rest == ["cleanup"]:
                    return _send(self, 200, state.cleanup())
                if method == "POST" and rest == ["runs"]:
                    b = self._body()
                    return _send(self, 201, state.create_run(b.get("run_id"), b.get("mode", "healthy"), b.get("fail_first_n")))
                if len(rest) >= 2 and rest[0] == "runs":
                    run_id = rest[1]
                    if method == "GET" and len(rest) == 2:
                        return _send(self, 200, state.run_counters(run_id))
                    if method == "POST" and rest[2:] == ["mode"]:
                        b = self._body()
                        return _send(self, 200, state.set_mode(run_id, b.get("mode", ""), b.get("fail_first_n")))
                    if method == "POST" and rest[2:] == ["end"]:
                        return _send(self, 200, state.end_run(run_id))
                raise StubError(404, "not found")
            except StubError as e:
                _send(self, e.status, {"error": e.message})

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def _method_not_allowed(self) -> None:
            _send(self, 405, {"error": "method not allowed"})

        do_PUT = do_DELETE = do_PATCH = _method_not_allowed

    return ControlHandler


class StubServer:
    """Runs both listeners in background threads. Used by the container entry point and by local tests."""

    def __init__(self, state: StubState, token: str, host: str = "127.0.0.1", data_port: int = 0, control_port: int = 0) -> None:
        self.state = state
        self._data = ThreadingHTTPServer((host, data_port), make_data_handler(state))
        self._control = ThreadingHTTPServer((host, control_port), make_control_handler(state, token))
        for s in (self._data, self._control):
            s.daemon_threads = True
        self.data_port = self._data.server_address[1]
        self.control_port = self._control.server_address[1]
        self._threads = [
            threading.Thread(target=self._data.serve_forever, daemon=True),
            threading.Thread(target=self._control.serve_forever, daemon=True),
        ]

    def start(self) -> StubServer:
        for t in self._threads:
            t.start()
        return self

    def shutdown(self) -> None:
        for s in (self._data, self._control):
            s.shutdown()
            s.server_close()


def main() -> int:
    token = os.environ.get("TRACEOPS_STUB_ADMIN_TOKEN", "")
    if len(token) < 16:
        print("TRACEOPS_STUB_ADMIN_TOKEN must be set and at least 16 characters long", file=sys.stderr)
        return 2
    identity = {
        "namespace": os.environ.get("TRACEOPS_STUB_NAMESPACE"),
        "pod_uid": os.environ.get("TRACEOPS_STUB_POD_UID"),
        "image_digest": os.environ.get("TRACEOPS_STUB_IMAGE_DIGEST"),
    }
    server = StubServer(
        StubState(identity),
        token,
        host=os.environ.get("TRACEOPS_STUB_BIND", "0.0.0.0"),
        data_port=int(os.environ.get("TRACEOPS_STUB_DATA_PORT", "8080")),
        control_port=int(os.environ.get("TRACEOPS_STUB_CONTROL_PORT", "8081")),
    ).start()
    print(f"metrics-stub listening: data={server.data_port} control={server.control_port}", flush=True)
    threading.Event().wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
