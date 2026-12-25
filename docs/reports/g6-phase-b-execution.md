# G6 Phase B Execution Report

Experiment `88e8a30d-a212-44b1-b3df-f562f723eded`, Phase `B-corrected`, agent `traceops-reference-agent` `v2-corrected`, model `azure/gpt-4.1-nano`, temperature 0.0, seed 4242. Run 2026-12-24 19:56:28Z to 20:00:38Z on `microk8s-lab`. Frozen contract v1 (`707e62d0…`, assertion set `d56ae40c…`). Status **completed**.

## 1. Gate and deployment

- Phase A server-side Sentry verification recorded as PASS WITH DOCUMENTED VERIFICATION LIMITATIONS (operator decision; open items deferred to the publication evidence review).
- Integrity before deployment: 14/14 (`docs/evidence/g6/step1-integrity.out`).
- Deployment (`docs/evidence/g6/deploy/`): only `runner.py` (`2187de80…`) and `loop_v2.py` (`8ece119d…`) installed in the lab-vm workspace and agent runtime; 8/8 agent files equal the approved candidate in both trees; owner ubuntu, modes unchanged; pre-G5 runners preserved (`cd2d046a…`); boundary check 28/28; wrapper rejection path PASS. Rollback procedure `ROLLBACK.md` (not executed). No Kubernetes, RBAC, sudoers, credential, stub or contract change.
- Preflight 14/14 with dry run (v2-corrected, B-corrected, seed 4242, order as frozen); ledger 55 entries synchronized; comparative budget USD 1.9960 and aggregate USD 4.9835 remaining against the USD 1.05 worst case; RBAC 48/48; fingerprint unchanged; stub idle and healthy; no token, process or lock. The budget line of the preflight output carries a stale label ("Phase A worst case") from the copied script; the checked figure is the Phase B worst case.
- Launch: lock `B-corrected.lock` taken once, pid 3390562 in its own session; evidence token 119 min, accepted by the API server before the lock.

## 2. First-run gate

Run 1 (AGT-001B r4, `314118ad…`): VALID, gateway served (cost reported), Sentry export ok, isolation and RBAC verified, 17 progress events, three metrics attempts with exact stub correlation. No authentication, telemetry or harness failure, so the Phase continued. The run's assertion failures (EVID-REFS, UNC-MISSING, optional ALT-EVIDENCE) are agent behavior and were preserved.

## 3. Outcome

15 VALID, 0 valid with findings, 0 excluded, 0 replacements, 0 not started; order equal to the frozen schedule. Per-scenario results and the comparison with Phase A: `docs/reports/g6-comparison-report.md`.

## 4. Evidence and infrastructure

| Check | Result |
|---|---|
| Unique run and trace ids (Phase A and B together) | 30 / 30 |
| Sentry export (client side) | ok 15/15; sanitizer redactions 0 |
| Request-id isolation | 15/15; unattributed stub requests 0 |
| Retry correlation: sent `metrics_query` attempts equal the stub's recorded `request_ids`, in order, none missing | 15/15 (AGT-001A 1 each, AGT-001B 3 each, AGT-001C 2 each) |
| Attempt history: retries `initiator=agent_code`, `attempt_of` = first attempt | 15/15; 0 budget refusals |
| Token usage and gateway-reported cost | available for every call; 15 ledger entries each equal to its report |
| Credential scan with the real key, DSN and stub token as patterns (positive control matched the source files) | 0 matches in Phase B artifacts, log, ledger and candidate copy |
| Evidence token | removed by the run's cleanup |
| `/dev/shm` | clean |
| Stub after the Phase | idle (`active_run: null`), healthy, global counter unchanged at 4 |
| F `G5-post` | PASS; fingerprint `7e91f988…` and Helm `e0dbb71a…` identical to G4-post |
| Artifacts | 62 files identical on lab-vm and the workstation; lab-vm copy read-only; manifest `23576094…`, summary `d0e730a8…` |

Error spans for failed attempts and success spans after recovery: by construction each attempt has its own tool span with error status on failure (offline tests), and the Sentry export succeeded for every run. Their presence on the server is **not verified** (no Phase B server export yet).

## 5. Spend

| | USD |
|---|---|
| Phase B (15 runs, gateway-reported) | 0.0048468 |
| Phase B hard bound | 1.05 |
| Comparative bucket (Phase A + B) | 0.0088587 of 2.00 |
| Cumulative, all buckets (70 entries) | 0.0213620 of 5.00 |

Ledger reconciled (the lab-vm ledger extends the previous 55 entries exactly) and adopted; previous copy `experiments/history/budget-ledger.pre-G6.json`. Kiro credits are not visible to the assistant.

## 6. Monitoring and recovery commands used

- Status: `cat docs/operations/g3b-d/prelude.sh docs/operations/g5/phase-b-monitor.sh | ssh lab-vm 'bash -s'`
- Live log: `ssh lab-vm 'tail -f ~/traceops-ops/logs/g5-phase-b.out'`
- Process: `ssh lab-vm 'cat ~/traceops-ops/experiments/B-corrected.lock/pid; pgrep -af "traceops[.]cli run"'`
- Deliberate stop: `ssh lab-vm 'kill -INT "$(cat ~/traceops-ops/experiments/B-corrected.lock/pid)"'` (not needed)
