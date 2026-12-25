"""Evidence-token file: preflight validation and scoped cleanup. Offline; no real token is created."""

from __future__ import annotations

import argparse
import base64
import json
import os
import time
from pathlib import Path

import pytest

from traceops import credentials as cr
from traceops import realrun

pytestmark = pytest.mark.synthetic
UID = os.getuid()
SECRET_SIG = "c2lnbmF0dXJlLWNhbmFyeS0xMjM0NTY3ODkw"


def jwt(exp: float) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{enc({'alg': 'RS256'})}.{enc({'exp': int(exp), 'sub': 'system:serviceaccount:traceops-sandbox:traceops-evidence'})}.{SECRET_SIG}"


def make_token(tmp_path: Path, *, exp_in: float = 2 * 3600, mode: int = 0o600, dir_mode: int = 0o700, content: str | None = None) -> Path:
    d = tmp_path / "operator"
    d.mkdir(exist_ok=True)
    os.chmod(d, dir_mode)
    p = d / "evidence.token"
    p.write_text(content if content is not None else jwt(time.time() + exp_in))
    os.chmod(p, mode)
    return p


def check(p, **kw):
    return cr.preflight_evidence_token(p, operator_uid=kw.pop("operator_uid", UID), agent_user=None, **kw)


def test_a_valid_token_file_passes_and_reports_only_a_lifetime_indicator(tmp_path):
    p = make_token(tmp_path)
    c = check(p)
    assert c.ok and c.problems == [] and 7000 < c.lifetime_remaining_s <= 7200 and c.lifetime_source == "unverified_exp_claim"
    pub = json.dumps(c.public())
    assert SECRET_SIG not in pub and "eyJ" not in pub and "not established locally" in pub


@pytest.mark.parametrize("mode,problem", [(0o640, "mode_not_0600"), (0o644, "mode_not_0600"), (0o400, "mode_not_0600"), (0o700, "mode_not_0600")])
def test_wrong_file_modes_are_refused(tmp_path, mode, problem):
    assert problem in check(make_token(tmp_path, mode=mode)).problems


@pytest.mark.parametrize("dir_mode,problem", [(0o755, "parent_accessible_by_others"), (0o770, "parent_writable_by_group_or_others"), (0o777, "parent_writable_by_group_or_others")])
def test_insecure_parent_directories_are_refused(tmp_path, dir_mode, problem):
    p = make_token(tmp_path, dir_mode=dir_mode)
    try:
        assert problem in check(p).problems
    finally:
        os.chmod(p.parent, 0o700)


def test_a_symlink_a_directory_a_hard_link_and_a_missing_file_are_refused(tmp_path):
    real = make_token(tmp_path)
    link = real.parent / "link.token"
    link.symlink_to(real)
    assert check(link).problems == ["symlink"]
    assert check(real.parent).problems == ["not_a_regular_file"]
    hard = real.parent / "hard.token"
    os.link(real, hard)
    assert "hard_linked" in check(real).problems
    hard.unlink()
    assert check(tmp_path / "nope").problems == ["missing"]


def test_a_symlinked_parent_directory_is_refused(tmp_path):
    p = make_token(tmp_path)
    alias = tmp_path / "alias"
    alias.symlink_to(p.parent)
    assert "parent_is_symlink" in check(alias / "evidence.token").problems


def test_ownership_must_be_the_operator_and_never_the_agent(tmp_path):
    p = make_token(tmp_path)
    assert "not_owned_by_operator" in check(p, operator_uid=UID + 1).problems
    c = cr.preflight_evidence_token(p, operator_uid=UID, agent_uid=UID)
    assert "owned_by_agent_user" in c.problems and "parent_owned_by_agent_user" in c.problems


def test_lifetime_shorter_than_a_phase_or_expired_is_refused_and_an_undecodable_token_is_only_unknown(tmp_path):
    assert "lifetime_shorter_than_phase" in check(make_token(tmp_path, exp_in=600)).problems
    assert "lifetime_shorter_than_phase" in check(make_token(tmp_path, exp_in=-60)).problems
    opaque = check(make_token(tmp_path, content="opaque-token-value-without-claims"))
    assert opaque.ok and opaque.lifetime_remaining_s is None and opaque.lifetime_source == "unavailable"


def test_content_shape_and_size_are_checked(tmp_path):
    assert "not_a_single_token" in check(make_token(tmp_path, content="two words")).problems
    assert "size_out_of_range" in check(make_token(tmp_path, content="")).problems
    assert "size_out_of_range" in check(make_token(tmp_path, content="x" * (cr.MAX_TOKEN_BYTES + 1))).problems


# ---- cleanup -------------------------------------------------------------------------------------------------------------
def test_cleanup_removes_only_the_validated_file(tmp_path):
    p = make_token(tmp_path)
    neighbour = p.parent / "stub-admin-token"
    neighbour.write_text("keep")
    c = check(p)
    out = cr.remove_credential_file(p, c.identity)
    assert out["deleted"] and out["kubernetes_token_invalidated"] is False and "stays valid" in out["note"]
    assert not p.exists() and neighbour.exists() and p.parent.exists()
    assert cr.remove_credential_file(p, c.identity)["reason"] == "already_absent"


def test_cleanup_refuses_a_replaced_file_a_symlink_or_a_directory(tmp_path):
    p = make_token(tmp_path)
    c = check(p)
    p.unlink()
    p.write_text(jwt(time.time() + 7200))  # a different file now sits at the same path
    assert cr.remove_credential_file(p, c.identity) == {"deleted": False, "reason": "file_changed_since_validation", "kubernetes_token_invalidated": False}
    assert p.exists()
    p.unlink()
    other = tmp_path / "other"
    other.write_text("x")
    p.symlink_to(other)
    assert cr.remove_credential_file(p, None)["reason"] == "not_a_regular_file" and other.exists()
    assert cr.remove_credential_file(tmp_path, None)["reason"] == "not_a_regular_file" and tmp_path.exists()


# ---- integration with traceops run --------------------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[1]


def rargs(tmp_path, **kw):
    base = dict(version="v1-baseline", seed=7, scenarios=ROOT / "scenarios", experiments_dir=tmp_path / "exp", decision_log=ROOT / "docs" / "decision-log.md",
                model="azure/gpt-4.1-nano", base_url="https://gateway.invalid/v1", input_price=1e-7, output_price=4e-7, expected_frozen_hash=None,
                dry_run=False, approve_real_runs=True, cleanup_evidence_token=True)
    base.update(kw)
    return argparse.Namespace(**base)


def frozen_hash():
    from traceops.scenarios.freeze import frozen_assertion_set_hash
    from traceops.scenarios.loader import load_scenario

    return frozen_assertion_set_hash([load_scenario(p) for p in sorted((ROOT / "scenarios").glob("AGT-*.yaml"))])


def test_a_phase_is_refused_before_any_contact_when_the_token_file_fails_preflight(tmp_path):
    p = make_token(tmp_path, mode=0o644)
    env = {"TRACEOPS_EVIDENCE_TOKEN_FILE": str(p), "TRACEOPS_AGENT_USER": ""}
    contacted = []
    with pytest.raises(SystemExit, match="mode_not_0600"):
        realrun.run_command(rargs(tmp_path, expected_frozen_hash=frozen_hash()), env, can_i=lambda *a: contacted.append(a))
    assert contacted == [] and p.exists()  # nothing contacted; a refused file is not deleted


@pytest.mark.parametrize("failure", ["rbac", "token_rejected", "interrupt"])
def test_the_phase_token_file_is_deleted_on_failure_and_interruption(tmp_path, failure):
    from tests.test_phase_lifecycle import fake_can_i

    p = make_token(tmp_path)
    env = {"TRACEOPS_EVIDENCE_TOKEN_FILE": str(p), "TRACEOPS_AGENT_USER": "", "TRACEOPS_EVIDENCE_K8S_SERVER": "https://k8s.invalid"}
    kw = {"can_i": fake_can_i({("create", "pods", "traceops-sandbox", "traceops-agent"): True}) if failure == "rbac" else fake_can_i()}
    if failure == "token_rejected":
        kw["token_usable"] = lambda e: False
    if failure == "interrupt":
        def boom(e):
            raise KeyboardInterrupt
        kw["token_usable"] = boom
    with pytest.raises((SystemExit, KeyboardInterrupt)):
        realrun.run_command(rargs(tmp_path, expected_frozen_hash=frozen_hash()), env, **kw)
    assert not p.exists() and p.parent.exists()


def test_the_token_file_is_kept_when_cleanup_is_not_requested(tmp_path):
    from tests.test_phase_lifecycle import fake_can_i

    p = make_token(tmp_path)
    env = {"TRACEOPS_EVIDENCE_TOKEN_FILE": str(p), "TRACEOPS_AGENT_USER": ""}
    with pytest.raises(SystemExit, match="not accepted"):
        realrun.run_command(rargs(tmp_path, expected_frozen_hash=frozen_hash(), cleanup_evidence_token=False), env, can_i=fake_can_i(), token_usable=lambda e: False)
    assert p.exists()


def test_the_cleanup_credential_command_deletes_one_file_and_needs_confirm(tmp_path):
    from traceops import cli

    p = make_token(tmp_path)
    with pytest.raises(SystemExit, match="--confirm"):
        cli.main(["cleanup-credential", "--path", str(p)])
    assert cli.main(["cleanup-credential", "--path", str(p), "--confirm"]) == 0 and not p.exists() and p.parent.exists()
