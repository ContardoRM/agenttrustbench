"""TraceOps command line (local, offline). Real runs and real smoke tests are separate and need explicit approval."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from traceops.core.constants import INVALID_RUN_CRITERIA
from traceops.orchestrator.matrix import PHASE_OF_VERSION, VERSIONS, phase_plan, shuffled
from traceops.scenarios.freeze import frozen_assertion_set, frozen_assertion_set_hash
from traceops.scenarios.loader import LoadedScenario, ScenarioError, load_scenario


def _load_all(directory: Path) -> list[LoadedScenario]:
    return [load_scenario(p) for p in sorted(directory.glob("AGT-*.yaml"))]


def _fingerprint(args: argparse.Namespace) -> int:
    from traceops import protected

    if args.fp_cmd == "collect":
        if not args.confirm:
            raise SystemExit("refused: pass --confirm to read the cluster")
        base = shlex.split(args.kubectl)

        def kubectl_json(a):
            proc = subprocess.run([*base, *a], capture_output=True, text=True, timeout=60, shell=False)
            if proc.returncode != 0:
                raise SystemExit(f"read failed for: {' '.join(a[:3])}")
            return proc.stdout

        fp = protected.fingerprint(protected.collect(kubectl_json))
        protected.write_private(args.out, fp)
        print(json.dumps({"resources": len(fp), "out": str(args.out)}))
        return 0
    before = json.loads(args.before.read_text(encoding="utf-8"))
    after = json.loads(args.after.read_text(encoding="utf-8"))
    result = protected.compare(before, after)
    print(json.dumps({k: v for k, v in result.items() if k != "changed_detail"}, indent=2))
    return 0 if result["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="traceops", description="TraceOps (working name) local tools")
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="validate scenario files and print their hashes")
    v.add_argument("--scenarios", type=Path, default=Path("scenarios"))

    f = sub.add_parser("freeze", help="print the frozen assertion set hash (and optionally the document)")
    f.add_argument("--scenarios", type=Path, default=Path("scenarios"))
    f.add_argument("--json", action="store_true")

    p = sub.add_parser("plan", help="print the seeded, shuffled execution order of one Phase")
    p.add_argument("--version", choices=VERSIONS, required=True)
    p.add_argument("--seed", type=int, required=True)

    sub.add_parser("criteria", help="print the exact invalid-run criteria I1 to I8")

    c = sub.add_parser("cleanup", help="end the active run context of the stub and confirm it is healthy and idle (needs TRACEOPS_STUB_CONTROL_URL and TRACEOPS_STUB_ADMIN_TOKEN)")
    c.add_argument("--confirm", action="store_true", help="required: this contacts the stub control interface")

    r = sub.add_parser("run", help="run one Phase sequentially (use --dry-run first; real runs need explicit approval)")
    r.add_argument("--version", choices=VERSIONS, required=True)
    r.add_argument("--seed", type=int, required=True)
    r.add_argument("--scenarios", type=Path, default=Path("scenarios"))
    r.add_argument("--experiments-dir", type=Path, default=Path("experiments"))
    r.add_argument("--decision-log", type=Path, default=Path("docs/decision-log.md"))
    r.add_argument("--model", required=True)
    r.add_argument("--base-url", default="https://router.requesty.ai/v1")
    r.add_argument("--input-price", type=float, required=True, help="USD per token")
    r.add_argument("--output-price", type=float, required=True, help="USD per token")
    r.add_argument("--expected-frozen-hash", default=None)
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--approve-real-runs", action="store_true")
    r.add_argument("--cleanup-evidence-token", action="store_true", help="delete the TRACEOPS_EVIDENCE_TOKEN_FILE created for this Phase when it ends (success, failure or interrupt)")

    cc = sub.add_parser("cleanup-credential", help="delete one evidence-token file after a failed or killed Phase (only that file)")
    cc.add_argument("--path", type=Path, required=True)
    cc.add_argument("--confirm", action="store_true")

    rb = sub.add_parser("rbac-check", help="effective RBAC of both service accounts with kubectl auth can-i (read-only)")
    rb.add_argument("--kubectl", default="microk8s kubectl")
    rb.add_argument("--confirm", action="store_true", help="required: this contacts the cluster")

    fp = sub.add_parser("fingerprint", help="protected-resource comparison (read-only; never reads Secrets)")
    fsub = fp.add_subparsers(dest="fp_cmd", required=True)
    fc = fsub.add_parser("collect")
    fc.add_argument("--out", type=Path, required=True, help="private output file (mode 0600), keep it outside the repository")
    fc.add_argument("--kubectl", default="microk8s kubectl")
    fc.add_argument("--confirm", action="store_true", help="required: this contacts the cluster")
    fcmp = fsub.add_parser("compare")
    fcmp.add_argument("before", type=Path)
    fcmp.add_argument("after", type=Path)

    args = ap.parse_args(argv)
    try:
        if args.cmd == "validate":
            for ls in _load_all(args.scenarios):
                print(f"{ls.scenario.variant}  v{ls.scenario.version}  sha256={ls.sha256}")
        elif args.cmd == "freeze":
            loaded = _load_all(args.scenarios)
            if args.json:
                print(json.dumps(frozen_assertion_set(loaded), indent=2, sort_keys=True))
            print(f"frozen_assertion_set_sha256={frozen_assertion_set_hash(loaded)}")
        elif args.cmd == "plan":
            order = shuffled(phase_plan(args.version), args.seed)
            print(json.dumps({"phase": PHASE_OF_VERSION[args.version], "seed": args.seed, "order": [[r.variant, r.repetition] for r in order]}))
        elif args.cmd == "criteria":
            for code, text in INVALID_RUN_CRITERIA.items():
                print(f"{code}: {text}")
        elif args.cmd == "cleanup":
            if not args.confirm:
                raise SystemExit("refused: pass --confirm to contact the stub control interface")
            from traceops.realrun import cleanup_stub, stub_admin_from_env

            out = cleanup_stub(stub_admin_from_env(os.environ))
            print(json.dumps(out))
            return 0 if out["ok"] else 1
        elif args.cmd == "run":
            from traceops.realrun import run_command

            out = run_command(args, os.environ)
            print(json.dumps(out, indent=2, default=str))
        elif args.cmd == "fingerprint":
            return _fingerprint(args)
        elif args.cmd == "cleanup-credential":
            if not args.confirm:
                raise SystemExit("refused: pass --confirm to delete the file")
            from traceops.credentials import remove_credential_file

            out = remove_credential_file(args.path, None)
            print(json.dumps(out))
            return 0 if out["deleted"] or out["reason"] == "already_absent" else 1
        elif args.cmd == "rbac-check":
            if not args.confirm:
                raise SystemExit("refused: pass --confirm to read the cluster")
            from traceops.realrun import kubectl_can_i, verify_rbac

            out = verify_rbac(kubectl_can_i(args.kubectl))
            print(json.dumps(out, indent=2))
            return 0 if out["verified"] else 1
    except ScenarioError as e:
        print(f"scenario error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
