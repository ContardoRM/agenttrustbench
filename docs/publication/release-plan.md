# Public-release plan (prepared, not executed)

Nothing is committed, pushed or published. The private working tree and every sealed evidence file stay unchanged. A sanitized candidate is built on demand in `build/public-staging/` (gitignored) by `docs/operations/g7/stage-public-release.py`, with `PROVENANCE.json` (original and staged sha256 per file, replacements applied) and `SHA256SUMS`.

## 1. What goes where

| Category | Paths | Treatment | Reason |
|---|---|---|---|
| Code under test and harness | `agents/`, `src/`, `scenarios/`, `infrastructure/`, `scripts/`, `pyproject.toml`, `requirements-lock.txt`, `LICENSE`, `.gitignore` | Publish verbatim | These are the experimented artifacts; hashes equal the frozen contract (checked in staging) |
| Tests | `tests/` | Publish verbatim | Synthetic fixtures only (canary keys, `*.invalid` DSNs, `10.0.0.x` fake IPs); 503 pass from the staged tree |
| Frozen contract | `docs/contract/` | Verbatim, README sanitized | Needed by tests; README mentioned the SSH alias |
| Results and analysis | `docs/reports/g4-*`, `g5-*`, `g6-*` | Sanitized copies | SSH alias and one workstation path |
| Publication | `docs/publication/` | Sanitized copies | Article, figures, checklist, storyboard, verification outputs |
| Spec | `.kiro/specs/` | Sanitized copies | Shows the spec-driven process (decision on other-workload names below) |
| Decision log | `docs/decision-log.md` | Sanitized copy, **operator review** | Complete internal history; needed by one test; long and operational |
| Architecture | `g3-deployment-plan.md`, `g3-review-package.md`, `invalid-run-criteria-revision.md`, `contract-version-history.md` | Sanitized copies | Review package is read by a test |
| Experiment summaries | `experiments/budget-ledger.json`, `*/manifest.json`, `*/summary.json` | Sanitized copies | Run ids, costs, order, hashes; no infrastructure detail |
| Per-run raw artifacts | `experiments/*/runs/` | **Exclude** (already gitignored) | Contain pod uids, image digests and node details; the comparison JSON carries every per-run figure and the original artifact hashes |
| Operations scripts and logs | `docs/operations/**`, `docs/evidence/**` | **Exclude** | Lab topology, CA fingerprint, provisioning and RBAC logs, host paths |
| Raw Sentry export and screenshots | `docs/evidence/g6/*` | **Exclude**; publish only reconciliation results | Contains span ids for the whole project, including earlier smoke runs |
| Discovery script | `docs/architecture/oci-readonly-discovery.sh` | **Exclude** | Cloud-specific discovery |
| Caches and build output | `.venv`, `.hypothesis`, `.pytest_cache`, `.ruff_cache`, `*.egg-info`, `__pycache__`, `.DS_Store` | **Exclude** | Contain absolute workstation paths (`.hypothesis`: 97 files) |
| Public README | `docs/publication/README.public.md` → `README.md` | New file | Safe local execution only |

## 2. Checks already performed

| Check | Result |
|---|---|
| Real credential values (Requesty key, DSN, DSN public key, stub token) in the whole private tree, 554 files, scanned on the lab host as root with a positive control | 0 matches (`evidence/repository-credential-scan.out`) |
| Same scan on the staged candidate | 0 matches (`evidence/staging-credential-scan.out`) |
| Staged candidate: private IPs (outside synthetic fixtures), workstation paths, lab home, SSH alias, CA fingerprint, cloud ids, Kubernetes `uid=` records, non-synthetic DSN shapes | none (`evidence/staging-pattern-scan.out`, rebuilt after the contract README fix) |
| Staged candidate test suite | 503 passed (`evidence/staging-pytest.out`) |
| Staged code equals the frozen harness and baseline agent hashes and the approved v2 candidate | yes |

## 3. Decisions for the operator

1. **Names of other workloads.** The protected-namespace list in `src/traceops/protected.py` and `realrun.py` (and tests, infrastructure and spec text) names two other workloads on the lab cluster (`kubebolt-system`, `auditproof-demo`). They are not secrets. Options: (a) publish as is, keeping the code byte-identical to what was run (recommended); (b) replace them in the public copy, which breaks the hash correspondence with the frozen contract and must then be disclosed.
2. **Node name `microk8s-lab`** appears in scenarios (inside the frozen hashes) and reports. It is a generic hostname; recommended: keep.
3. **Sentry project name `traceops-ai`** and trace ids appear in reports. Trace ids are needed for the article; recommended: keep (they are useless without access to the Sentry organization).
4. **Decision log**: publish the sanitized copy, publish a short summary instead, or omit (one test then needs `--decision-log` pointing to another file).
5. **Licence and attribution**: `LICENSE` is present; confirm it is the intended licence for publication.

## 4. Release steps (for later, after approval)

1. Rebuild: `.venv/bin/python docs/operations/g7/stage-public-release.py`.
2. Re-run the staged checks (pattern scan, `scan-export-on-lab-vm.sh` on a tar of the staging tree, pytest from the staging tree).
3. Review `PROVENANCE.json` for every `changed: true` file and read the sanitized decision log once.
4. Create a new, empty public repository and copy `build/public-staging/` into it (fresh history: no private history is pushed).
5. Push only after the operator's explicit approval.
