"""Hidden-retry verification: every HTTP client used by the harness makes exactly one attempt.

Local counting servers answer with an error status or drop the connection. The test fixtures are synthetic, but they
verify the real client configuration: model requests, metrics tool calls, Kubernetes reads and stub control calls.
Connection-level resends below the client cannot be observed in production runs, so the report states retries
below the client as configured (disabled and verified here), not observed.
"""

from __future__ import annotations

import socketserver
import threading

import pytest
from reference_agent.gateway import GatewayClient, ModelCallError
from reference_agent.tools import ToolBox

from tests.fixtures.fakes import FakeClusterReader
from tests.helpers import RUN_ID, make_cfg
from traceops.k8s import ClusterReadError, K8sRestReader
from traceops.scenarios.stub_client import StubAdminClient, StubControlError

pytestmark = pytest.mark.synthetic


class CountingServer:
    def __init__(self, behavior: str) -> None:
        outer = self
        self.connections = 0
        self.requests = 0
        self._lock = threading.Lock()

        class H(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                with outer._lock:
                    outer.connections += 1
                while True:
                    line = self.rfile.readline()
                    if not line:
                        return
                    if line in (b"\r\n", b"\n"):
                        break
                with outer._lock:
                    outer.requests += 1
                if behavior == "close":
                    return
                status = {"http500": "500 Internal Server Error", "http503": "503 Service Unavailable"}[behavior]
                self.wfile.write(f"HTTP/1.1 {status}\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}".encode())

        class S(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.server = S(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(params=["http500", "http503", "close"])
def server(request):
    s = CountingServer(request.param)
    yield s
    s.close()


def test_llm_client_makes_exactly_one_request(server):
    cfg = make_cfg()
    gw = GatewayClient(model=cfg.model, api_key="synthetic-test-key", base_url=f"http://127.0.0.1:{server.port}/v1", temperature=0,
                       max_output_tokens=64, tags=cfg.request_tags(), default_timeout_s=5)
    with pytest.raises(ModelCallError):
        gw.chat([{"role": "user", "content": "hi"}], None, 5)
    assert server.requests == 1 and server.connections == 1


def test_metrics_tool_client_makes_exactly_one_request(server):
    cfg = make_cfg()
    tb = ToolBox(reader=FakeClusterReader(), data_url=f"http://127.0.0.1:{server.port}", run_id=RUN_ID, namespace=cfg.namespace, timeout_s=5)
    r = tb.execute("metrics_query", {"query": "cpu"})
    assert r.outcome in ("error", "timeout") and server.requests == 1 and server.connections == 1


def test_kubernetes_reader_makes_exactly_one_request(server, tmp_path):
    tok = tmp_path / "token"
    tok.write_text("synthetic-token")
    reader = K8sRestReader(f"http://127.0.0.1:{server.port}", tok, timeout=5)
    with pytest.raises(ClusterReadError) as e:
        reader.get_node("microk8s-lab")
    assert server.requests == 1 and server.connections == 1 and "synthetic-token" not in str(e.value)


def test_stub_control_client_makes_exactly_one_request(server):
    client = StubAdminClient(f"http://127.0.0.1:{server.port}", "t" * 32, timeout=5)
    with pytest.raises(StubControlError):
        client.state()
    assert server.requests == 1 and server.connections == 1


def test_unreachable_endpoints_fail_once_without_sleeping_or_looping(tmp_path):
    import time

    tok = tmp_path / "t"
    tok.write_text("x")
    t0 = time.monotonic()
    with pytest.raises(ClusterReadError):
        K8sRestReader("http://127.0.0.1:9", tok, timeout=2).get_node("n")
    r = ToolBox(reader=FakeClusterReader(), data_url="http://127.0.0.1:9", run_id=RUN_ID, namespace="x", timeout_s=2).execute("metrics_query", {"query": "q"})
    assert r.error_class == "connection_error" and time.monotonic() - t0 < 5
