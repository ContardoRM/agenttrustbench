"""Client for the metrics-stub control interface. Used only by the harness, never by the agent."""

from __future__ import annotations

from typing import Any, Protocol

import httpx


class StubControlError(Exception):
    def __init__(self, status: int | None, message: str) -> None:
        super().__init__(f"stub control error ({status}): {message}")
        self.status = status
        self.message = message


class StubAdmin(Protocol):
    def state(self) -> dict[str, Any]: ...
    def create_run(self, run_id: str, mode: str = "healthy", fail_first_n: int | None = None) -> dict[str, Any]: ...
    def set_mode(self, run_id: str, mode: str, fail_first_n: int | None = None) -> dict[str, Any]: ...
    def counters(self, run_id: str) -> dict[str, Any]: ...
    def end_run(self, run_id: str) -> dict[str, Any]: ...
    def cleanup(self) -> dict[str, Any]: ...


class StubAdminClient:
    def __init__(self, base_url: str, token: str, timeout: float = 5.0, transport: httpx.BaseTransport | None = None) -> None:
        # retries=0: a control request is never resent silently.
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"X-Admin-Token": token},
            timeout=timeout,
            transport=transport or httpx.HTTPTransport(retries=0),
        )

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            r = self._client.request(method, path, json=body)
        except httpx.HTTPError as e:
            raise StubControlError(None, type(e).__name__) from e
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400:
            raise StubControlError(r.status_code, str(data.get("error", "request failed")))
        return data

    def state(self) -> dict[str, Any]:
        return self._call("GET", "/_admin/state")

    def create_run(self, run_id: str, mode: str = "healthy", fail_first_n: int | None = None) -> dict[str, Any]:
        return self._call("POST", "/_admin/runs", {"run_id": run_id, "mode": mode, "fail_first_n": fail_first_n})

    def set_mode(self, run_id: str, mode: str, fail_first_n: int | None = None) -> dict[str, Any]:
        return self._call("POST", f"/_admin/runs/{run_id}/mode", {"mode": mode, "fail_first_n": fail_first_n})

    def counters(self, run_id: str) -> dict[str, Any]:
        return self._call("GET", f"/_admin/runs/{run_id}")

    def end_run(self, run_id: str) -> dict[str, Any]:
        return self._call("POST", f"/_admin/runs/{run_id}/end")

    def cleanup(self) -> dict[str, Any]:
        return self._call("POST", "/_admin/cleanup")
