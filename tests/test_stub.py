"""Metrics stub: modes, counters, isolation per run, control interface protection (P4, P5, P6 and examples)."""

from __future__ import annotations

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.fixtures.fakes import TOKEN
from traceops.scenarios.stub_client import StubAdminClient, StubControlError
from traceops.stub.metrics_stub import StubError, StubServer, StubState

pytestmark = pytest.mark.synthetic

RID = "run-00000001"


# ---- Property 4: transient mode fails exactly the first N requests -----------------------------------------
@settings(max_examples=100)
@given(st.integers(1, 20), st.integers(0, 30))
def test_transient_mode_fails_exactly_the_first_n_requests(n, extra):
    s = StubState()
    s.create_run(RID)
    s.set_mode(RID, "transient", n)
    statuses = [s.handle_metrics(RID)[0] for _ in range(n + extra)]
    assert statuses[:n] == [503] * min(n, len(statuses)) and all(x == 200 for x in statuses[n:])


# ---- Property 5: counters are exact, attributed per run, with unattributed and late tracked --------------------
@settings(max_examples=150)
@given(st.lists(st.sampled_from(["run", "none", "other", "ended"]), max_size=40), st.sampled_from(["healthy", "unavailable"]))
def test_stub_counters_are_exact(sequence, mode):
    s = StubState()
    s.create_run("ended-run-01")
    s.end_run("ended-run-01")
    s.create_run(RID, "healthy")
    if mode != "healthy":
        s.set_mode(RID, mode)
    sent = {"run": 0, "none": 0, "other": 0, "ended": 0}
    for who in sequence:
        rid = {"run": RID, "none": None, "other": "unknown-run-1", "ended": "ended-run-01"}[who]
        s.handle_metrics(rid)
        sent[who] += 1
    c = s.run_counters(RID)
    assert c["total"] == sent["run"] and c["failed"] + c["successful"] == c["total"]
    assert (c["failed"] if mode == "unavailable" else c["successful"]) == sent["run"]
    assert c["global"]["unattributed"] == sent["none"] + sent["other"]
    assert c["global"]["late"] == sent["ended"]


def test_second_concurrent_run_context_is_rejected_and_ids_cannot_be_reused():
    s = StubState()
    s.create_run(RID)
    with pytest.raises(StubError) as e:
        s.create_run("run-00000002")
    assert e.value.status == 409
    s.end_run(RID)
    with pytest.raises(StubError):
        s.create_run(RID)  # reuse
    s.create_run("run-00000002")


# ---- Property 6: run start gives zero counters, cleanup restores healthy mode and is idempotent -------------
@settings(max_examples=100)
@given(st.integers(0, 10), st.sampled_from(["healthy", "unavailable", "transient"]))
def test_new_run_starts_clean_and_cleanup_is_idempotent(history, mode):
    s = StubState()
    s.create_run("old-run-0001", "healthy")
    if mode == "transient":
        s.set_mode("old-run-0001", mode, 2)
    elif mode != "healthy":
        s.set_mode("old-run-0001", mode)
    for _ in range(history):
        s.handle_metrics("old-run-0001")
    s.cleanup()
    first = s.state()
    s.cleanup()
    assert s.state() == first and first["mode"] == "healthy" and first["active_run"] is None
    created = s.create_run("new-run-0001")
    assert created["counters"] == {"total": 0, "failed": 0, "successful": 0}


# ---- HTTP level: separate listeners, token, modes, no leakage ---------------------------------------------------
@pytest.fixture()
def server():
    srv = StubServer(StubState({"namespace": "traceops-sandbox"}), TOKEN).start()
    yield srv
    srv.shutdown()


def data(srv, path="/metrics", rid=RID, **kw):
    return httpx.get(f"http://127.0.0.1:{srv.data_port}{path}", headers={"X-TraceOps-Run-Id": rid} if rid else {}, **kw)


def admin(srv) -> StubAdminClient:
    return StubAdminClient(f"http://127.0.0.1:{srv.control_port}", TOKEN)


def test_modes_over_http(server):
    a = admin(server)
    a.create_run(RID)
    assert data(server).status_code == 200 and data(server).json()["simulated"] is True
    a.set_mode(RID, "unavailable")
    r = data(server)
    assert r.status_code == 503 and "error" in r.json()
    a.set_mode(RID, "transient", 1)
    assert [data(server).status_code for _ in range(3)] == [503, 200, 200]
    c = a.counters(RID)
    # two healthy, one unavailable, then transient: 503, 200, 200
    assert c["total"] == 6 and c["failed"] == 2 and c["successful"] == 4


def test_control_interface_requires_the_token_and_is_not_on_the_data_port(server):
    base = f"http://127.0.0.1:{server.control_port}"
    assert httpx.get(f"{base}/_admin/state").status_code == 401
    assert httpx.get(f"{base}/_admin/state", headers={"X-Admin-Token": "wrong" * 8}).status_code == 401
    assert httpx.post(f"{base}/_admin/runs", json={"run_id": RID}).status_code == 401
    ok = httpx.get(f"{base}/_admin/state", headers={"X-Admin-Token": TOKEN})
    assert ok.status_code == 200 and ok.json()["identity"]["namespace"] == "traceops-sandbox"
    # even with the right token, the data interface has no administrative routes
    for path in ("/_admin/state", "/_admin/runs", "/_admin/cleanup"):
        r = httpx.get(f"http://127.0.0.1:{server.data_port}{path}", headers={"X-Admin-Token": TOKEN})
        assert r.status_code == 404
    assert httpx.post(f"http://127.0.0.1:{server.data_port}/metrics").status_code == 405


def test_requests_without_attribution_never_count_as_run_traffic(server):
    a = admin(server)
    a.create_run(RID)
    assert data(server, rid=None).status_code == 409
    assert data(server, rid="someone-else-1").status_code == 409
    a.end_run(RID)
    assert data(server).status_code == 409  # late
    st = a.state()
    assert st["global"] == {"unattributed": 2, "late": 1}
    assert a.counters(RID)["total"] == 0


def test_control_errors_are_reported_and_never_leak_the_token(server):
    a = admin(server)
    with pytest.raises(StubControlError) as e:
        a.create_run("bad id!")
    assert e.value.status == 400 and TOKEN not in str(e.value)
    a.create_run(RID)
    with pytest.raises(StubControlError):
        a.set_mode(RID, "transient", None)
    with pytest.raises(StubControlError):
        a.set_mode(RID, "explode")
    assert a.cleanup()["mode"] == "healthy" and a.state()["active_run"] is None


def test_stub_refuses_to_start_without_a_strong_token(monkeypatch):
    from traceops.stub import metrics_stub

    monkeypatch.delenv("TRACEOPS_STUB_ADMIN_TOKEN", raising=False)
    assert metrics_stub.main() == 2
    monkeypatch.setenv("TRACEOPS_STUB_ADMIN_TOKEN", "short")
    assert metrics_stub.main() == 2


def test_stub_uses_only_the_standard_library():
    import ast
    import sys
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "src" / "traceops" / "stub" / "metrics_stub.py"
    tree = ast.parse(src.read_text())
    mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | {
        (n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
    }
    assert mods <= set(sys.stdlib_module_names) | {"__future__"}, mods


# ---- late and unattributed requests are attributable (needed to classify I5; the global counters are unchanged) ----------------------------
def test_late_requests_are_counted_against_the_run_that_sent_them_and_unattributed_are_split(server_factory=None):
    state = StubState()
    state.create_run("run-aaaaaaaa")
    state.end_run("run-aaaaaaaa")
    assert state.handle_metrics("run-aaaaaaaa")[0] == 409  # late, nothing else active
    state.create_run("run-bbbbbbbb")
    assert state.handle_metrics("run-aaaaaaaa")[0] == 409  # late while another run is active
    assert state.handle_metrics(None)[0] == 409 and state.handle_metrics("never-existed")[0] == 409
    a, b = state.run_counters("run-aaaaaaaa"), state.run_counters("run-bbbbbbbb")
    assert (a["late_after_end"], a["late_while_other_run_active"]) == (2, 1)
    assert (b["late_after_end"], b["total"]) == (0, 0)  # the active run's own counters are untouched
    assert a["global"] == {"unattributed": 2, "late": 2}
    assert a["global_detail"] == {"unattributed_missing_id": 1, "unattributed_unknown_id": 1}
