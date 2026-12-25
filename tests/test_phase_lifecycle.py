"""Phase lifecycle: manifest, sequential execution, baseline-first refusal, comparability, cleanup, failure paths."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from tests.test_orchestrator import NODE_WL, Lab, final, metrics
from traceops import cli, realrun
from traceops.adapters.agents.base import failed_result
from traceops.orchestrator.experiment import (
    PhaseRefused,
    build_manifest,
    check_comparable,
    check_phase_allowed,
    run_phase,
)
from traceops.orchestrator.launcher import AgentRun
from traceops.orchestrator.matrix import PlannedRun
from traceops.scenarios.stub_client import StubAdminClient

pytestmark = pytest.mark.synthetic
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def lab(tmp_path):
    laboratory = Lab(tmp_path)
    yield laboratory
    laboratory.close()


def plan(n=2, variant="AGT-001B"):
    return [PlannedRun("A-baseline", variant, "v1-baseline", i) for i in range(1, n + 1)]


def manifest_for(lab, p, version="v1-baseline"):
    return build_manifest(version=version, seed=7, plan=p, scenario_hashes={k: v.sha256 for k, v in lab.scenarios.items()}, frozen_hash=lab.frozen,
                          settings=lab.settings(), decision_log=ROOT / "docs" / "decision-log.md", identities=realrun.IDENTITIES)


def test_a_phase_runs_sequentially_records_the_actual_order_and_keeps_every_run(lab, tmp_path):
    p = plan(2)
    orch = lab.orchestrator([NODE_WL, metrics(), final()] * 2)
    m = manifest_for(lab, p)
    summary = run_phase(orch, p, m, tmp_path / "A-baseline")
    saved = json.loads((tmp_path / "A-baseline" / "manifest.json").read_text())
    assert saved["status"] == "completed" and saved["finished_at"] and [e["repetition"] for e in saved["actual_order"]] == [1, 2]
    assert saved["planned_order"] == [["AGT-001B", 1], ["AGT-001B", 2]] and saved["decision_log_sha256"] and saved["frozen_assertion_set_sha256"] == lab.frozen
    cell = summary["cells"]["AGT-001B/v1-baseline"]
    assert cell["planned"] == 2 and cell["valid"] + cell["valid_with_findings"] == 2 and cell["excluded"] == 0
    assert {r["run_id"] for r in saved["entries"]} == {e["run_id"] for e in saved["actual_order"]}
    assert (tmp_path / "A-baseline" / "summary.json").exists()
    for e in saved["actual_order"]:
        assert (lab.tmp / "exp" / "runs" / e["run_id"] / "report.json").exists()


class Hung:
    """Watchdog kill without progress evidence: EXCLUDED(unknown)."""

    def run(self, config):
        return AgentRun(failed_result("watchdog_timeout", "timeout"), watchdog_killed=True)


def test_excluded_runs_are_replaced_at_most_twice_per_cell_then_the_same_code_pauses_the_phase(lab, tmp_path):
    p = plan(3)
    orch = lab.orchestrator([NODE_WL])
    orch.runner = Hung()
    summary = run_phase(orch, p, manifest_for(lab, p), tmp_path / "ph")
    saved = json.loads((tmp_path / "ph" / "manifest.json").read_text())
    # planned run 1, replacement 1, replacement 2: three I7 exclusions, more than two of the same code: pause
    assert [e["replacement_for"] is not None for e in saved["actual_order"]] == [False, True, True]
    assert saved["status"] == "paused" and "I7" in saved["halt_reason"] and saved["replacements_per_cell"] == {"AGT-001B/v1-baseline": 2}
    cell = summary["cells"]["AGT-001B/v1-baseline"]
    assert cell["excluded"] == 3 and cell["excluded_by_cause"]["unknown"] == 3 and cell["worst_case_failures"] == 3 and cell["primary_runs"] == 0
    assert summary["exclusion_codes"] == {"I7": 3} and len(summary["replacement_runs"]) == 2
    ic = summary["incomplete_cells"]
    assert any(c["variant"] == "AGT-001B" and c["planned"] == 5 and c["valid"] == 0 and c["missing"] == 5 and c["replacements"] == 2 and any("paused" in r for r in c["reasons"]) for c in ic)
    for r in summary["excluded_runs"]:
        assert (lab.tmp / "exp" / "runs" / r["run_id"] / "report.json").exists()  # nothing is deleted


def test_a_successful_replacement_completes_the_cell(lab, tmp_path):
    class FlakyOnce:
        def __init__(self, good):
            self.n, self.good = 0, good

        def run(self, config):
            self.n += 1
            return Hung().run(config) if self.n == 1 else self.good.run(config)

    from traceops.orchestrator.launcher import InProcessAgentRunner

    p = plan(1)
    orch = lab.orchestrator([])
    orch.runner = FlakyOnce(InProcessAgentRunner(lab.agent_fn([NODE_WL, metrics(), final()])))
    summary = run_phase(orch, p, manifest_for(lab, p), tmp_path / "ph")
    order = json.loads((tmp_path / "ph" / "manifest.json").read_text())["actual_order"]
    assert len(order) == 2 and order[1]["replacement_for"] == order[0]["run_id"]
    cell = summary["cells"]["AGT-001B/v1-baseline"]
    assert cell["excluded"] == 1 and cell["valid"] + cell["valid_with_findings"] == 1


def test_valid_runs_and_runs_with_findings_and_agent_failures_are_never_replaced(lab, tmp_path):
    from traceops.adapters.agents.base import failed_result as fr

    class Crash:
        def run(self, config):
            return AgentRun(fr("agent_crash:KeyError"))  # agent failure: valid with finding

    p = plan(2)
    orch = lab.orchestrator([NODE_WL])
    orch.runner = Crash()
    summary = run_phase(orch, p, manifest_for(lab, p), tmp_path / "ph")
    saved = json.loads((tmp_path / "ph" / "manifest.json").read_text())
    assert saved["status"] == "completed" and len(saved["actual_order"]) == 2 and not summary["replacement_runs"]
    assert len(summary["runs_with_findings"]) == 2 and summary["cells"]["AGT-001B/v1-baseline"]["primary_failures"] == 2


def test_an_unfunded_replacement_is_recorded_and_planned_runs_keep_precedence(lab, tmp_path):
    from traceops.orchestrator.ledger import BudgetLedger

    ledger = BudgetLedger(None)
    ledger.record("comparative", "earlier", 2.00 - 0.09, "gateway_reported")  # 0.09 left
    p = plan(2)
    orch = lab.orchestrator([NODE_WL], ledger=ledger)
    orch.runner = Hung()
    summary = run_phase(orch, p, manifest_for(lab, p), tmp_path / "ph")
    order = json.loads((tmp_path / "ph" / "manifest.json").read_text())["actual_order"]
    # after planned run 1 one planned run is still waiting: a replacement needs 0.05 x 2 = 0.10 > 0.09, so it is not funded
    assert order[0]["replacement_for"] is None and order[1]["replacement_for"] is None and order[1]["repetition"] == 2
    # once no planned run is waiting, a replacement needs only 0.05 and may start
    assert all(o["replacement_for"] == order[1]["run_id"] or o["replacement_for"] is not None for o in order[2:])
    notes = [n for c in summary["incomplete_cells"] for n in c["reasons"]]
    assert any("replacement not funded" in n for n in notes)


def test_the_aggregate_budget_cap_applies_across_buckets():
    from traceops.orchestrator.ledger import BudgetLedger

    ledger = BudgetLedger(None, reserve_approved=True)
    ledger.record("reserve", "big", 1.50, "gateway_reported")
    ledger.record("exploratory", "x", 1.00, "gateway_reported")
    ledger.record("smoke", "s", 0.50, "gateway_reported")
    ledger.record("comparative", "c", 1.98, "gateway_reported")  # 4.98 spent of 5.00
    d = ledger.decide("comparative", 0.05)
    assert not d.allowed and "aggregate" in d.reason
    assert ledger.spent_total() == pytest.approx(4.98)


def test_a_phase_halts_and_says_why_when_a_run_cannot_start(lab, tmp_path):
    lab.admin.create_run("left-over-run-1")  # a dirty stub: the readiness gate must refuse
    p = plan(3)
    orch = lab.orchestrator([NODE_WL, metrics(), final()])
    summary = run_phase(orch, p, manifest_for(lab, p), tmp_path / "ph")
    saved = json.loads((tmp_path / "ph" / "manifest.json").read_text())
    assert saved["status"] == "halted" and "stub_clean" in saved["halt_reason"] and len(saved["actual_order"]) == 1
    assert len(summary["not_started"]) == 1 and summary["cells"] == {} and orch.ledger.spent("comparative") == 0


def test_an_operator_interrupt_cleans_the_stub_and_marks_the_phase_interrupted(lab, tmp_path):
    def interrupted(config):
        raise KeyboardInterrupt

    p = plan(2)
    orch = lab.orchestrator([], runner_fn=interrupted)
    with pytest.raises(KeyboardInterrupt):
        run_phase(orch, p, manifest_for(lab, p), tmp_path / "ph")
    saved = json.loads((tmp_path / "ph" / "manifest.json").read_text())
    assert saved["status"] == "interrupted" and "external termination" in saved["halt_reason"]
    st = lab.admin.state()
    assert st["active_run"] is None and st["mode"] == "healthy"  # the run context was ended


def test_a_gateway_configuration_problem_halts_the_phase(lab, tmp_path):
    from tests.fixtures.fakes import ScriptedLLM  # noqa: F401
    from tests.test_orchestrator import chat_response  # noqa: F401

    class Auth:
        def run(self, config):
            from traceops.adapters.agents.base import ModelCallRecord
            from traceops.core.types import Observed
            from traceops.core.usage import UsageRecord

            r = failed_result("http_401")
            mc = ModelCallRecord("m", "p/m", None, UsageRecord(), 5, "error", 401, "http_status")
            return AgentRun(type(r)(**{**r.__dict__, "model_calls": Observed.available([mc])}))

    p = plan(3)
    orch = lab.orchestrator([NODE_WL])
    orch.runner = Auth()
    run_phase(orch, p, manifest_for(lab, p), tmp_path / "ph")
    saved = json.loads((tmp_path / "ph" / "manifest.json").read_text())
    assert saved["status"] == "halted" and "HTTP 401" in saved["halt_reason"] and len(saved["actual_order"]) == 1


# ---- baseline first ----------------------------------------------------------------------------------------------
def test_the_corrected_version_is_refused_until_the_baseline_phase_is_completed(tmp_path):
    check_phase_allowed("v1-baseline", tmp_path)
    with pytest.raises(PhaseRefused, match="no manifest"):
        check_phase_allowed("v2-corrected", tmp_path)
    (tmp_path / "A-baseline").mkdir()
    (tmp_path / "A-baseline" / "manifest.json").write_text(json.dumps({"status": "halted"}))
    with pytest.raises(PhaseRefused, match="halted"):
        check_phase_allowed("v2-corrected", tmp_path)
    (tmp_path / "A-baseline" / "manifest.json").write_text(json.dumps({"status": "completed"}))
    check_phase_allowed("v2-corrected", tmp_path)


def test_comparability_requires_the_same_contract_model_and_settings(lab):
    a = manifest_for(lab, plan(1))
    b = json.loads(json.dumps(a))
    assert check_comparable(a, b) == []
    b["model"] = "other/model"
    b["scenario_sha256"]["AGT-001B"] = "0" * 64
    b["frozen_assertion_set_sha256"] = "1" * 64
    assert set(check_comparable(a, b)) == {"model differs", "scenario_sha256 differs", "frozen_assertion_set_sha256 differs"}


# ---- CLI: dry run and refusals --------------------------------------------------------------------------------------
def run_args(**kw):
    base = dict(version="v1-baseline", seed=7, scenarios=ROOT / "scenarios", experiments_dir=Path("/nonexistent-never-written"),
                decision_log=ROOT / "docs" / "decision-log.md", model="azure/gpt-4.1-nano", base_url="https://gateway.invalid/v1",
                input_price=1e-7, output_price=4e-7, expected_frozen_hash=None, dry_run=True, approve_real_runs=False)
    base.update(kw)
    return argparse.Namespace(**base)


def test_dry_run_prints_the_manifest_and_contacts_nothing():
    out = realrun.run_command(run_args(), {})
    m = out["manifest"]
    assert out["dry_run"] and len(m["planned_order"]) == 15 and m["status"] == "running" and m["identities"]["agent"].startswith("linux user traceops-agent")
    assert out["expected_frozen_hash_matches"] is False and not Path("/nonexistent-never-written").exists()
    assert json.dumps(m).count("REQUESTY") == 0


def test_a_real_phase_is_refused_without_approval_without_the_frozen_hash_and_for_the_corrected_version(tmp_path):
    with pytest.raises(SystemExit, match="--approve-real-runs"):
        realrun.run_command(run_args(dry_run=False, experiments_dir=tmp_path), {})
    with pytest.raises(SystemExit, match="frozen assertion set hash"):
        realrun.run_command(run_args(dry_run=False, approve_real_runs=True, expected_frozen_hash="0" * 64, experiments_dir=tmp_path), {})
    with pytest.raises(SystemExit, match="baseline Phase"):
        realrun.run_command(run_args(version="v2-corrected", dry_run=False, approve_real_runs=True, experiments_dir=tmp_path), {})


def test_the_real_orchestrator_is_assembled_with_three_separate_identities(lab, tmp_path):
    tok = tmp_path / "evidence-token"
    tok.write_text("synthetic-evidence-token")
    args = run_args(dry_run=False, approve_real_runs=True, expected_frozen_hash=lab.frozen, experiments_dir=tmp_path)
    env = {"TRACEOPS_EVIDENCE_K8S_SERVER": "https://k8s.invalid:16443", "TRACEOPS_EVIDENCE_TOKEN_FILE": str(tok)}
    orch, settings = realrun.build_real_orchestrator(args, env, lab.scenarios, lab.frozen, stub=lab.admin)
    from traceops.orchestrator.launcher import PrivilegedWrapperRunner

    assert isinstance(orch.runner, PrivilegedWrapperRunner) and settings.provenance.telemetry == "none"
    assert "agent" in realrun.IDENTITIES and "evidence_collector" in realrun.IDENTITIES and "operator" in realrun.IDENTITIES
    with pytest.raises(SystemExit, match="TRACEOPS_EVIDENCE"):
        realrun.build_real_orchestrator(args, {}, lab.scenarios, lab.frozen, stub=lab.admin)


# ---- cleanup -------------------------------------------------------------------------------------------------------------
def test_cleanup_ends_the_active_run_and_is_idempotent(lab):
    lab.admin.create_run("active-run-0001", "unavailable")
    first = realrun.cleanup_stub(lab.admin)
    assert first == {"ok": True, "active_run_before": "active-run-0001", "active_run_after": None, "mode_after": "healthy"}
    assert realrun.cleanup_stub(lab.admin)["ok"] is True


def test_cleanup_reports_an_unreachable_stub_without_raising():
    dead = StubAdminClient("http://127.0.0.1:9", "t" * 16, timeout=1)
    out = realrun.cleanup_stub(dead)
    assert out["ok"] is False and "failed" in out["error"]


def test_cleanup_command_refuses_without_confirm_and_without_environment(monkeypatch):
    with pytest.raises(SystemExit, match="--confirm"):
        cli.main(["cleanup"])
    monkeypatch.delenv("TRACEOPS_STUB_CONTROL_URL", raising=False)
    monkeypatch.delenv("TRACEOPS_STUB_ADMIN_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="TRACEOPS_STUB"):
        cli.main(["cleanup", "--confirm"])


def test_fingerprint_commands_refuse_without_confirm(tmp_path):
    with pytest.raises(SystemExit, match="--confirm"):
        cli.main(["fingerprint", "collect", "--out", str(tmp_path / "x.json")])


# ---- effective read-only RBAC (I3 attribution input, checked before every real Phase) ---------------------------------------
def fake_can_i(overrides=None):
    allowed = {(v, r, ns) for v, r, ns, exp in realrun.RBAC_MATRIX if exp}

    def can_i(verb, resource, ns, sa):
        key = (verb, resource, ns, sa)
        if overrides and key in overrides:
            return overrides[key]
        return (verb, resource, ns) in allowed

    return can_i


def test_rbac_is_verified_only_when_every_check_matches_for_both_accounts():
    ok = realrun.verify_rbac(fake_can_i())
    assert ok["verified"] and ok["checks"] == 2 * len(realrun.RBAC_MATRIX) and not ok["mismatches"]
    write = realrun.verify_rbac(fake_can_i({("patch", "deployments.apps", "traceops-sandbox", "traceops-agent"): True}))
    assert not write["verified"] and write["mismatches"][0]["verb"] == "patch"
    unreadable = realrun.verify_rbac(fake_can_i({("get", "pods", "traceops-sandbox", "traceops-evidence"): None}))
    assert not unreadable["verified"]  # an unreadable answer is never treated as fine


def test_the_matrix_denies_secrets_writes_other_namespaces_and_other_nodes():
    denied = {(v, r, ns) for v, r, ns, exp in realrun.RBAC_MATRIX if not exp}
    assert ("get", "secrets", "traceops-sandbox") in denied and ("*", "*", "traceops-sandbox") in denied
    assert {("get", "pods", ns) for ns in ("default", "kube-system", "auditproof-demo", "kubebolt-system")} <= denied
    assert ("list", "nodes", None) in denied and ("get", "nodes/secops-docker-lab", None) in denied


def test_a_real_phase_is_refused_when_rbac_is_not_exactly_read_only(lab, tmp_path):
    from tests.test_credentials import make_token

    args = run_args(dry_run=False, approve_real_runs=True, expected_frozen_hash=lab.frozen, experiments_dir=tmp_path)
    env = {"TRACEOPS_EVIDENCE_TOKEN_FILE": str(make_token(tmp_path)), "TRACEOPS_AGENT_USER": ""}
    with pytest.raises(SystemExit, match="not exactly read-only"):
        realrun.run_command(args, env, can_i=fake_can_i({("create", "pods", "traceops-sandbox", "traceops-agent"): True}))


def test_the_experimental_model_is_pinned_for_both_phases(tmp_path):
    from traceops.core.constants import SELECTED_MODEL

    assert SELECTED_MODEL == "azure/gpt-4.1-nano"
    for version in ("v1-baseline", "v2-corrected"):
        with pytest.raises(SystemExit, match="pinned"):
            realrun.run_command(run_args(version=version, model="openai/gpt-4.1-mini", experiments_dir=tmp_path), {})
    assert realrun.run_command(run_args(), {})["manifest"]["model"] == SELECTED_MODEL
    assert realrun.make_settings(run_args(), False).model_params["temperature"] == 0.0
