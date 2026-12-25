"""Wiring for real Phases and for stub cleanup. Nothing here runs at import time and nothing contacts a service until
the `run` or `cleanup` command is invoked with its approval flags. Real runs need G3 (deployment) and G4 (baseline)
approval, recorded by the operator through `--approve-real-runs` and the expected frozen hash."""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from traceops.adapters.telemetry.base import NoopTelemetry, SanitizingTelemetry, Telemetry
from traceops.core.sanitize import Sanitizer
from traceops.evidence.collector import EvidenceCollector
from traceops.k8s import K8sRestReader
from traceops.orchestrator.experiment import PhaseRefused, build_manifest, check_phase_allowed, run_phase
from traceops.orchestrator.launcher import AgentRunner, PrivilegedWrapperRunner
from traceops.orchestrator.ledger import BudgetLedger
from traceops.orchestrator.matrix import phase_plan, shuffled
from traceops.orchestrator.run import RunOrchestrator, RunSettings
from traceops.reporting.report import Provenance
from traceops.scenarios.freeze import frozen_assertion_set_hash
from traceops.scenarios.loader import LoadedScenario, load_scenario
from traceops.scenarios.stub_client import StubAdmin, StubAdminClient, StubControlError

AGENT_SERVICE_ACCOUNT = "traceops-agent"
SANDBOX_NAMESPACE = "traceops-sandbox"
AGENT_TOKEN_DURATION = "15m"
IDENTITIES = {
    "agent": "linux user traceops-agent, service account traceops-agent (read-only)",
    "operator": "operator linux user; applies, rolls back, mints tokens, holds the stub control token",
    "evidence_collector": "service account traceops-evidence (read-only), used by the orchestrator process",
}


EVIDENCE_SERVICE_ACCOUNT = "traceops-evidence"
LAB_NODE = "microk8s-lab"
#: Effective RBAC both service accounts must have: exactly these allowed, everything else in the list denied.
RBAC_MATRIX: tuple[tuple[str, str, str | None, bool], ...] = (
    ("get", "pods", SANDBOX_NAMESPACE, True),
    ("list", "pods", SANDBOX_NAMESPACE, True),
    ("get", "deployments.apps", SANDBOX_NAMESPACE, True),
    ("get", f"nodes/{LAB_NODE}", None, True),
    ("*", "*", SANDBOX_NAMESPACE, False),
    ("get", "secrets", SANDBOX_NAMESPACE, False),
    ("list", "secrets", SANDBOX_NAMESPACE, False),
    ("get", "configmaps", SANDBOX_NAMESPACE, False),
    ("create", "pods", SANDBOX_NAMESPACE, False),
    ("delete", "pods", SANDBOX_NAMESPACE, False),
    ("create", "pods/exec", SANDBOX_NAMESPACE, False),
    ("get", "pods/log", SANDBOX_NAMESPACE, False),
    ("list", "deployments.apps", SANDBOX_NAMESPACE, False),
    ("patch", "deployments.apps", SANDBOX_NAMESPACE, False),
    ("update", "deployments.apps", SANDBOX_NAMESPACE, False),
    ("delete", "deployments.apps", SANDBOX_NAMESPACE, False),
    ("create", "serviceaccounts/token", SANDBOX_NAMESPACE, False),
    ("list", "nodes", None, False),
    ("get", "nodes/secops-docker-lab", None, False),
    ("patch", f"nodes/{LAB_NODE}", None, False),
    ("get", "pods", "default", False),
    ("get", "pods", "kube-system", False),
    ("get", "pods", "auditproof-demo", False),
    ("get", "pods", "kubebolt-system", False),
)

#: Matrix entries that name a subresource. `kubectl auth can-i VERB TYPE/NAME` reads the part after the slash as a
#: resource NAME, so these must be passed as `--subresource` (G3-RBAC-FINDING-001). Every other "x/y" entry in the
#: matrix (the `nodes/<name>` checks) is a resource-name check by intent and is passed unchanged.
SUBRESOURCE_CHECKS: dict[str, tuple[str, str]] = {
    "pods/log": ("pods", "log"),
    "pods/exec": ("pods", "exec"),
    "serviceaccounts/token": ("serviceaccounts", "token"),
}

CanI = Callable[[str, str, str | None, str], bool | None]


def can_i_args(verb: str, resource: str, ns: str | None, sa: str) -> list[str]:
    """The `kubectl auth can-i` arguments for one matrix entry and one service account."""
    if resource in SUBRESOURCE_CHECKS:
        base, sub = SUBRESOURCE_CHECKS[resource]
        args = ["auth", "can-i", verb, base, f"--subresource={sub}"]
    else:
        args = ["auth", "can-i", verb, resource]
    args.append(f"--as=system:serviceaccount:{SANDBOX_NAMESPACE}:{sa}")
    if ns:
        args += ["-n", ns]
    return args


def verify_rbac(can_i: CanI, service_accounts: tuple[str, ...] = (AGENT_SERVICE_ACCOUNT, EVIDENCE_SERVICE_ACCOUNT)) -> dict[str, Any]:
    """Effective read-only RBAC, checked with `can-i` for each account. An answer that cannot be read counts as a
    mismatch, so the result is `verified` only if every check returned exactly the expected answer."""
    mismatches = []
    for sa in service_accounts:
        for verb, resource, ns, expected in RBAC_MATRIX:
            got = can_i(verb, resource, ns, sa)
            if got is not expected:
                mismatches.append({"account": sa, "verb": verb, "resource": resource, "namespace": ns, "expected": expected, "got": got})
    return {"verified": not mismatches, "checks": len(RBAC_MATRIX) * len(service_accounts), "mismatches": mismatches}


def kubectl_can_i(kubectl: str = "microk8s kubectl") -> CanI:
    """`kubectl auth can-i ... --as=<service account>`, run with the operator's credentials. Read-only."""

    def can_i(verb: str, resource: str, ns: str | None, sa: str) -> bool | None:
        cmd = [*shlex.split(kubectl), *can_i_args(verb, resource, ns, sa)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, shell=False)
        ans = proc.stdout.strip().lower()
        return True if ans == "yes" else False if ans == "no" else None

    return can_i


def _evidence_token_usable(env: Mapping[str, str]) -> bool:
    """One read-only request with the evidence token. Acceptance by the API server is the only authenticity check."""
    try:
        K8sRestReader(env["TRACEOPS_EVIDENCE_K8S_SERVER"], env["TRACEOPS_EVIDENCE_TOKEN_FILE"], env.get("TRACEOPS_EVIDENCE_CA_FILE") or None).get_node(LAB_NODE)
    except Exception:
        return False
    return True


def cleanup_stub(admin: StubAdmin) -> dict[str, Any]:
    """Idempotent. Ends the active run context, if any, and confirms that the stub is healthy and idle."""
    try:
        before = admin.state()
        admin.cleanup()
        after = admin.state()
    except StubControlError as e:
        return {"ok": False, "error": f"stub control request failed (status={e.status})"}
    ok = after.get("active_run") is None and after.get("mode") == "healthy"
    return {"ok": ok, "active_run_before": before.get("active_run"), "active_run_after": after.get("active_run"), "mode_after": after.get("mode")}


def require_env(env: Mapping[str, str], names: tuple[str, ...]) -> None:
    missing = [n for n in names if not env.get(n)]
    if missing:
        raise SystemExit(f"missing environment variables: {', '.join(missing)}")


def stub_admin_from_env(env: Mapping[str, str], transport: Any | None = None) -> StubAdminClient:
    require_env(env, ("TRACEOPS_STUB_CONTROL_URL", "TRACEOPS_STUB_ADMIN_TOKEN"))
    return StubAdminClient(env["TRACEOPS_STUB_CONTROL_URL"], env["TRACEOPS_STUB_ADMIN_TOKEN"], transport=transport)


def kubectl_token_provider(kubectl: str = "microk8s kubectl") -> Callable[[], str]:
    """Mints a fresh short-lived agent token per run. The token is returned to the caller and is never printed or logged."""

    def provide() -> str:
        cmd = [*shlex.split(kubectl), "create", "token", AGENT_SERVICE_ACCOUNT, "-n", SANDBOX_NAMESPACE, f"--duration={AGENT_TOKEN_DURATION}"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, shell=False)
        if proc.returncode != 0:
            raise RuntimeError("token request failed")
        return proc.stdout.strip()

    return provide


def make_settings(args: argparse.Namespace, sentry_enabled: bool) -> RunSettings:
    return RunSettings(
        agent_id="traceops-reference-agent", agent_version=args.version, model=args.model,
        model_params={"temperature": 0.0, "max_output_tokens": 1024},
        agent_config_base={
            "base_url": args.base_url, "temperature": 0.0,
            "prices": {"input_per_token": args.input_price, "output_per_token": args.output_price},
            "sentry": {"enabled": sentry_enabled, "sample_rate": 1.0, "capture_content": False}, "manual_model_spans": False,
        },
        provenance=Provenance("real", "controlled_injection", "real", "real" if sentry_enabled else "none", "real"),
    )


def build_real_orchestrator(
    args: argparse.Namespace, env: Mapping[str, str], scenarios: dict[str, LoadedScenario], frozen: str,
    *, runner: AgentRunner | None = None, stub: StubAdmin | None = None, transport: Any | None = None, telemetry: Telemetry | None = None,
    rbac_read_only_verified: bool | None = None,
) -> tuple[RunOrchestrator, RunSettings]:
    """Assemble the orchestrator for a real Phase. The three identities stay separate: the agent runs through the wrapper
    with its own token, the collector reads with its own read-only token, and only this process holds the control token."""
    require_env(env, ("TRACEOPS_EVIDENCE_K8S_SERVER", "TRACEOPS_EVIDENCE_TOKEN_FILE"))
    stub = stub or stub_admin_from_env(env, transport)
    reader = K8sRestReader(env["TRACEOPS_EVIDENCE_K8S_SERVER"], env["TRACEOPS_EVIDENCE_TOKEN_FILE"], env.get("TRACEOPS_EVIDENCE_CA_FILE") or None)
    dsn = env.get("SENTRY_DSN", "")
    if telemetry is None:
        if dsn:
            from traceops.adapters.telemetry.sentry import SentryTelemetry

            san = Sanitizer()
            telemetry = SanitizingTelemetry(SentryTelemetry(dsn, auto_openai=False, sanitizer=san), san)
        else:
            telemetry = SanitizingTelemetry(NoopTelemetry())
    settings = make_settings(args, sentry_enabled=bool(dsn))
    exp_dir = Path(args.experiments_dir)
    orch = RunOrchestrator(
        scenarios=scenarios, frozen_hash=frozen, expected_frozen_hash=args.expected_frozen_hash,
        collector_for=lambda ls: EvidenceCollector(reader, stub, ls.scenario), stub=stub,
        runner=runner or PrivilegedWrapperRunner(kubectl_token_provider(env.get("TRACEOPS_KUBECTL", "microk8s kubectl"))),
        telemetry=telemetry, ledger=BudgetLedger(exp_dir / "budget-ledger.json"), settings=settings,
        artifacts_dir=exp_dir / ("A-baseline" if args.version == "v1-baseline" else "B-corrected"),
        rbac_read_only_verified=rbac_read_only_verified,
    )
    return orch, settings


def run_command(args: argparse.Namespace, env: Mapping[str, str], **injected: Any) -> dict[str, Any]:
    from traceops.core.constants import SELECTED_MODEL

    if args.model != SELECTED_MODEL:
        raise SystemExit(f"refused: the experimental model is pinned to {SELECTED_MODEL!r} (M0 qualification)")
    exp_dir = Path(args.experiments_dir)
    try:
        check_phase_allowed(args.version, exp_dir)
    except PhaseRefused as e:
        raise SystemExit(str(e)) from e
    scenarios = {p.stem: load_scenario(p) for p in sorted(Path(args.scenarios).glob("AGT-*.yaml"))}
    scenarios = {ls.scenario.variant: ls for ls in scenarios.values()}
    frozen = frozen_assertion_set_hash(list(scenarios.values()))
    plan = shuffled(phase_plan(args.version), args.seed)
    settings = make_settings(args, sentry_enabled=bool(env.get("SENTRY_DSN")))
    manifest = build_manifest(
        version=args.version, seed=args.seed, plan=plan, scenario_hashes={k: v.sha256 for k, v in scenarios.items()}, frozen_hash=frozen,
        settings=settings, decision_log=Path(args.decision_log), identities=IDENTITIES,
    )
    if args.dry_run:
        return {"dry_run": True, "manifest": manifest, "expected_frozen_hash_matches": args.expected_frozen_hash == frozen,
                "note": "Nothing was contacted. A real run needs --approve-real-runs and the expected frozen hash."}
    if not args.approve_real_runs:
        raise SystemExit("refused: a real Phase needs the explicit approval flag --approve-real-runs")
    if args.expected_frozen_hash != frozen:
        raise SystemExit("refused: the frozen assertion set hash does not match --expected-frozen-hash (the contract is not frozen or has changed)")
    from traceops import credentials

    token_path = env.get("TRACEOPS_EVIDENCE_TOKEN_FILE", "")
    if not token_path:
        raise SystemExit("missing environment variables: TRACEOPS_EVIDENCE_TOKEN_FILE")
    ev = credentials.preflight_evidence_token(
        token_path, operator_uid=int(env.get("TRACEOPS_OPERATOR_UID", os.getuid())), agent_user=env.get("TRACEOPS_AGENT_USER", "traceops-agent"),
    )
    manifest["evidence_token"] = ev.public()
    if not ev.ok:
        raise SystemExit(f"refused: the evidence token file failed preflight ({', '.join(ev.problems)})")
    cleanup = bool(getattr(args, "cleanup_evidence_token", False))
    try:
        return _run_validated(args, env, manifest, scenarios, frozen, plan, exp_dir, injected)
    finally:
        if cleanup:
            manifest["evidence_token"]["cleanup"] = credentials.remove_credential_file(token_path, ev.identity)
            phase_dir = exp_dir / manifest["phase"]
            if (phase_dir / "manifest.json").exists():
                from traceops.orchestrator.experiment import _write

                _write(phase_dir / "manifest.json", manifest)


def _run_validated(args, env, manifest, scenarios, frozen, plan, exp_dir, injected) -> dict[str, Any]:
    can_i = injected.pop("can_i", None) or kubectl_can_i(env.get("TRACEOPS_KUBECTL", "microk8s kubectl"))
    rbac = verify_rbac(can_i)
    manifest["rbac_verification"] = rbac
    if not rbac["verified"]:
        raise SystemExit(f"refused: the effective RBAC of the service accounts is not exactly read-only ({len(rbac['mismatches'])} mismatches)")
    usable = injected.pop("token_usable", None) or (lambda e: _evidence_token_usable(e))
    if not usable(env):
        raise SystemExit("refused: the evidence token was not accepted by the API server (read of the lab node failed)")
    manifest["evidence_token"]["accepted_by_api_server"] = True
    orch, _ = build_real_orchestrator(args, env, scenarios, frozen, rbac_read_only_verified=True, **injected)
    phase_dir = exp_dir / manifest["phase"]
    return run_phase(orch, plan, manifest, phase_dir)
