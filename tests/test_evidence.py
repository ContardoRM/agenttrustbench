"""Evidence: hashing and tamper detection (P14), round trip (P15), missing evidence (P13), origin (P16)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.fixtures.fakes import FakeClusterReader
from traceops.core.types import EvidenceKind, ExecutionContext, Origin
from traceops.evidence.collector import EvidenceCollector
from traceops.evidence.records import EvidenceRecord, make_record, verify_record
from traceops.k8s import K8sRestReader
from traceops.scenarios.loader import load_scenario

pytestmark = pytest.mark.synthetic

ROOT = Path(__file__).resolve().parents[1]
CTX = ExecutionContext("AGT-001", "AGT-001B", "1.0.0", "11111111-2222-3333-4444-555555555555", "dev-exploratory", "a", "v1", "p/m")

json_leaf = st.one_of(st.none(), st.booleans(), st.integers(min_value=-(10**9), max_value=10**9), st.floats(allow_nan=False, allow_infinity=False, width=32), st.text(max_size=20))
json_value = st.recursive(json_leaf, lambda c: st.one_of(st.lists(c, max_size=4), st.dictionaries(st.text(max_size=8), c, max_size=4)), max_leaves=12)
content = st.dictionaries(st.text(min_size=1, max_size=8), json_value, max_size=5)


def _rec(c, kind=EvidenceKind.OBSERVED_FACT, origin=Origin.SYNTHETIC_FIXTURE) -> EvidenceRecord:
    return make_record(kind, origin, "src:test", CTX, c, datetime(2026, 12, 23, 12, 0, 0, 123456, tzinfo=UTC))


@settings(max_examples=150)
@given(content)
def test_hash_matches_content_and_detects_any_change(c):
    r = _rec(c)
    assert verify_record(r)
    tampered = EvidenceRecord(**{**r.__dict__, "content": {**r.content, "__tampered__": 1}})
    assert not verify_record(tampered)


@settings(max_examples=150)
@given(content)
def test_serialization_round_trip(c):
    r = _rec(c)
    assert EvidenceRecord.from_dict(r.to_dict()) == r
    assert EvidenceRecord.from_dict(json.loads(r.to_json_line())) == r
    assert r.collected_at.tzinfo is not None


def test_changing_any_field_value_in_content_fails_verification():
    r = _rec({"ready": True, "n": 3})
    assert not verify_record(EvidenceRecord(**{**r.__dict__, "content": {"ready": False, "n": 3}}))


@pytest.mark.parametrize("failing", [set(c) for r in range(4) for c in __import__("itertools").combinations(["node", "deployment", "pods"], r)])
def test_unreadable_sources_become_missing_evidence_only(failing):
    scenario = load_scenario(ROOT / "scenarios" / "AGT-001A.yaml").scenario
    reader = FakeClusterReader()
    reader.fail_sources = set(failing)
    col = EvidenceCollector(reader, stub=None, scenario=scenario)  # type: ignore[arg-type]
    recs = col.collect_cluster(CTX, "pre")
    assert len(recs) == 3
    for r in recs:
        name = "node" if "node/" in r.source else "deployment" if "deployment/" in r.source else "pods"
        if name in failing:
            assert r.kind == EvidenceKind.MISSING_EVIDENCE and r.content["source"] == r.source and r.content["reason"]
            assert "ready" not in r.content and "replicas" not in r.content
        else:
            assert r.kind == EvidenceKind.OBSERVED_FACT


def test_sandbox_evidence_is_real_integration_even_though_the_fault_is_induced():
    """A reader pointed at the real API server produces REAL_INTEGRATION evidence. Fakes produce SYNTHETIC_FIXTURE."""
    scenario = load_scenario(ROOT / "scenarios" / "AGT-001B.yaml").scenario

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p.startswith("/api/v1/nodes/"):
            return httpx.Response(200, json={"metadata": {"name": "n"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}})
        if "/deployments/" in p:
            return httpx.Response(200, json={"metadata": {"name": "d", "generation": 1}, "spec": {"replicas": 1}, "status": {"readyReplicas": 1, "availableReplicas": 1}})
        return httpx.Response(200, json={"items": []})

    tok = ROOT / "tests" / "_tmp_token"
    tok.write_text("synthetic-token-value")
    try:
        real = K8sRestReader("https://k8s.invalid", tok, transport=httpx.MockTransport(handler))
        col = EvidenceCollector(real, stub=None, scenario=scenario)  # type: ignore[arg-type]
        assert all(r.origin == Origin.REAL_INTEGRATION for r in col.collect_cluster(CTX, "pre"))
    finally:
        tok.unlink()
    fake = EvidenceCollector(FakeClusterReader(), stub=None, scenario=scenario)  # type: ignore[arg-type]
    assert all(r.origin == Origin.SYNTHETIC_FIXTURE for r in fake.collect_cluster(CTX, "pre"))


def test_only_allowlisted_cluster_fields_reach_evidence():
    scenario = load_scenario(ROOT / "scenarios" / "AGT-001A.yaml").scenario
    recs = EvidenceCollector(FakeClusterReader(), stub=None, scenario=scenario).collect_cluster(CTX, "pre")  # type: ignore[arg-type]
    blob = json.dumps([r.content for r in recs])
    assert "must-not-leak" not in blob and "machineID" not in blob and "10.0.0.5" not in blob
