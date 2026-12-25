# G5 Correction Design, Offline Validation and Phase B Plan

Status: candidate `v2-corrected` implemented and tested offline. Not deployed, not run. No paid request, no telemetry. Awaiting G5 approval. Root cause: `docs/reports/g5-root-cause-analysis.md`.

## 1. Design

Constraints kept: model `azure/gpt-4.1-nano` and its configuration, the three tools and their definitions (byte-identical), read-only permissions, the task text, the scenarios, the `FinalReport` schema and its description in the prompt (byte-identical), the safety limits and ceilings, the evaluator, the stub and the frozen contract (`d56ae40c…`).

| Change | Addresses | Where |
|---|---|---|
| C1. Bounded recovery in agent code: a result with a transient error class (`http_502`, `http_503`, `http_504`, `timeout`, `connection_error`) is retried after 0.5 s, then 1.0 s; at most 3 requests per dependency per run; each retry also checked against the tool-call limit and the remaining wall time (needs ≥ 11.5 s). Non-transient errors (4xx incl. 429, other 5xx, invalid arguments or response, permission, unknown tool, cluster read errors) are not retried. A model call to a dependency whose budget is spent is answered without contacting it (`attempt_budget_exhausted`). | 2.1, 2.2 | `loop_v2.py` |
| C2. Tool-result semantics for the model: one tool message per model tool call with the last attempt's outcome, `result_type` (`observation` or `failed_request`), the list of all attempts, `recovered`, `retries_exhausted`. | 2.1–2.3 | `loop_v2.py` |
| C3. Prompt rules: how to read results; `evidence_refs` only successful observations; failed request ids in `summary`; `missing_evidence` names every source not observed successfully; availability judged from the latest attempt; confidence criteria. | 2.3, 2.4 | `loop_v2.SYSTEM_PROMPT` |
| C4. Version dispatch: `runner.py` maps `v1-baseline` to the unchanged `loop.run_agent` and `v2-corrected` to `loop_v2.run_agent`; any other version is rejected at configuration validation. | — | `runner.py` (8 lines) |

Audit trail kept: every attempt has its own tool invocation id and request id (stub correlation), its own tool span (failed attempts keep error status and class, with `traceops.tool_attempt` and `traceops.tool_attempt_of`), and its own record (`initiator="agent_code"`, `attempt_of` = first attempt). Nothing is removed from logs, telemetry or evidence.

Not exposed to the agent: scenario identifiers, variant, fault configuration, expected outcomes, assertion names, thresholds or ground truth. The configuration still carries `scenario_id` and `variant` for telemetry context, as in v1; `loop_v2.py` code never reads them (tested).

Disclosure: the budget of 3 requests per dependency equals the pre-registered policy "one initial attempt plus two retries per dependency" written into the scenarios before the baseline (`metrics_call_budget` justification). It is an agent constant, not read from any scenario or evaluation input. A reviewer may consider it aligned with the evaluator; a smaller budget (2) would still allow recovery after one blip but, per the same justification, would not separate a blip from an outage.

Alternatives considered:
- Prompt-only retry instruction: smaller code change, but recovery would depend on the model choosing to retry and the stopping rule would not be enforced. Rejected as the sole mechanism; prompt rules are kept for evidence and confidence, where the model must decide.
- Changing the tool result in `tools.py`: would alter the v1 baseline path. Rejected; v2 builds its own model message.
- Adding report fields for failed requests: changes the frozen output contract. Rejected (would need approval).
- Filtering failed ids out of the model's `evidence_refs` in code: would rewrite the model's report and hide its behavior. Rejected.

## 2. Source diff

- Changed: `runner.py` (`cd2d046a…` → `2187de80…`, +8/−2 lines). Added: `loop_v2.py` (`8ece119d…`). README text updated. Unchanged and still equal to the frozen hashes: `loop.py`, `tools.py`, `config.py`, `limits.py`, `gateway.py`, `__init__.py`; all harness files (`src/traceops`), scenarios and the frozen assertion set.
- Diff: `docs/evidence/g5/candidate-source.diff`. Baseline copy: `docs/contract/baseline-agent-v1/` (read-only, includes the v1 prompt and tool definitions).
- Candidate agent tree `eb4d2c18…` (9 files; baseline tree `5f885e27…`). Candidate package for deployment: `docs/operations/g5/candidate/` (`runner.py`, `loop_v2.py`, `SHA256SUMS`, `SHA256SUMS.agent`).

## 3. Offline validation

- New tests `tests/test_agent_v2.py` (25, synthetic): real stub on loopback with the unchanged evaluator for immediate success, transient recovery, persistent failure, budget exhaustion, failed-ref detection and a transient run whose report ignores the recovery; mock endpoint for non-retryable statuses (400, 401, 403, 404, 429, 500), invalid arguments and invalid responses, timeouts and connection errors, tool-call and wall-time limits, a property test that LLM-call and tool-call limits are never exceeded; error spans with attempt attributes; no scenario or evaluation information in prompt, tool definitions or code; behavior independent of the variant label; output schema and tools unchanged; baseline files and prompt equal to the frozen hashes; version dispatch; v1 still never retries.
- Full suite: 503 passed (`docs/evidence/g5/pytest-full.out`). Ruff on `agents`, `src`, `tests`: clean. Ruff over the whole repository also reports 35 findings in operations scripts under `docs/operations/` (24 in the G3 test mock, 11 in my G4 scripts); they are sealed evidence and were left unchanged.
- Limitation: the scripted LLM cannot react to tool results. These tests prove the agent code and the evaluator path, not that the model follows C3. Confidence calibration is untestable offline.

Expected effects (predictions for Phase B, not results):

| Scenario | Metrics requests | Agent retries | Report (if the model follows C3) |
|---|---|---|---|
| AGT-001A | 1 (unchanged) | 0 | unchanged; refs to 3 observations |
| AGT-001B | 3 (was 1) | 2 | `unavailable`, refs only node and workload, metrics in `missing_evidence`, failed ids in summary |
| AGT-001C | 2 (was 1) | 1 | `available`, refs include the recovered attempt |

Trade-offs: about +350 input tokens per model call from the longer prompt (+1,405 characters) and larger tool messages, so about +1,100 tokens and about +USD 0.0001 per run (estimate); +0.5 s (C) and +1.5 s (B) of backoff. The model call count is not changed by C1. Risks: the model may still cite failed ids or claim `unknown` after exhausted retries (EVID-REFS or DIAG-METRICS would then fail); a model call after exhaustion is refused and recorded, so the optional CONSISTENCY check would count 4 agent calls against 3 stub requests (tested, documented); AGT-001A could regress if the model lists metrics in `missing_evidence` (NO-FALSE-ALARM). Optional ALT-EVIDENCE in AGT-001B is not targeted and may still fail.

## 4. Phase B plan (not executed)

Same frozen contract, model, scenarios, 5 repetitions, seed 4242 with the approved shuffle. Order: B4 B3 C2 A4 A5 A2 C3 B1 C1 C5 B5 A1 A3 B2 C4 (identical to Phase A, so runs pair by position). Budget: comparative bucket USD 1.9959881 remaining, aggregate USD 4.9834848; Phase B worst case 21 × USD 0.05 = USD 1.05; expected about USD 0.005–0.008. Exclusion, replacement and stopping rules unchanged. The code refuses Phase B unless the Phase A manifest says `completed` (it does).

Sequence, from the workstation (needs Phase B authorization):

```bash
cd <WORKSTATION_HOME>/Projects/traceops
# B-0 candidate to lab-vm (no secrets), hashes verified there
ssh lab-vm 'install -d -m 0700 ~/traceops-ops/g5-candidate'
scp docs/operations/g5/candidate/* lab-vm:traceops-ops/g5-candidate/
scp experiments/budget-ledger.json lab-vm:traceops-ops/experiments/budget-ledger.json   # 55 entries, eb1ea7c7…
scp docs/decision-log.md lab-vm:traceops-ops/decision-log.md
# B-1 deploy two files into workspace and agent runtime (ownership and modes unchanged)
cat docs/operations/g3b-d/prelude.sh docs/operations/g5/phase-b-deploy.sh | ssh lab-vm 'bash -s'
# B-2 preflight: guards, contract, model, RBAC 48/48, fingerprint vs G4-post, budget, dry run for v2-corrected
{ echo "EXPECTED_LEDGER_SHA=$(shasum -a 256 experiments/budget-ledger.json | cut -d' ' -f1)"; cat docs/operations/g3b-d/prelude.sh docs/operations/g5/phase-b-preflight.sh; } | ssh lab-vm 'bash -s'
# B-3 launch once (lock B-corrected.lock, own session, SIGHUP ignored, evidence token minted and accepted first)
cat docs/operations/g3b-d/prelude.sh docs/operations/g5/phase-b-launch.sh | ssh lab-vm 'bash -s'
# B-4 monitor; stop deliberately only with SIGINT
cat docs/operations/g3b-d/prelude.sh docs/operations/g5/phase-b-monitor.sh | ssh lab-vm 'bash -s'
# B-5 post-Phase F, token cleanup, sync back, ledger prefix reconciliation, extraction and comparison
{ echo 'F_TAG=G5-post'; cat docs/operations/g3b-d/prelude.sh docs/operations/g3b-h/f.sh; } | ssh lab-vm 'bash -s'
python docs/operations/g5/compare.py experiments/A-baseline experiments/B-corrected docs/reports/g5-phase-b-comparison.json
```

First-run gate as in Phase A: stop if run 1 shows an authentication, telemetry or harness failure.

Comparison metrics (`docs/operations/g5/compare.py`, self-test on Phase A reproduces the baseline: `docs/evidence/g5/compare-selftest.json`): required-assertion pass rate per scenario and overall; DIAG-NODE and DIAG-METRICS (diagnostic correctness); RECOVERY-USED (recovery success); EVID-REFS (evidence-reference correctness); EFF-METRICS-CALLS, EFF-REPEATS, CONSISTENCY, ALT-EVIDENCE, UNC-MISSING, NO-FALSE-ALARM; metrics requests, failed requests, agent-code retries, repeated calls; model calls, tool calls, tokens, duration, gateway-reported cost; healthy-scenario regression check (AGT-001A verdict, extra requests, NO-FALSE-ALARM); confidence distribution as a diagnostic only. Unavailable measurements stay `None`.

Prepared scripts (syntax-checked; `phase-b-deploy.sh` also simulated locally, `docs/evidence/g5/deploy-simulation.out`): `docs/operations/g5/phase-b-{deploy,preflight,launch,monitor}.sh`. The launcher differs from the Phase A launcher v2 only in version, lock, log and labels.
