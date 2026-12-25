# Revision of the invalid-run criteria (I3, I5, I7, I8)

Status: **decisions approved at M0 (2026-12-23); implemented and tested locally; the evaluation contract is NOT frozen** until the revised criteria and their tests have been reviewed. The candidate frozen assertion set hash changed because it covers the criteria text (`c16ad46e209c42278bb34bfed224c3ac30935e56d2aac4b2087aaa51ff4baaff`, previously `12d2d7d4d0ef6b84e198133688819a2f04f2e4fdb4a4451cc173519b4645702e`). The scenario hashes did not change.
I1, I2, I4 and I6 are approved as written and keep their meaning. Only a `cause` label is added to them (I1: environment or harness, I2, I4, I6: harness).

## 1. Principle

A run is excluded only when the harness, the environment or an external party prevented a valid measurement.
Behavior of the evaluated agent is never a reason for exclusion, including bad behavior that is inconvenient to report.

Every run ends in exactly one status:

| Status | Meaning | In the primary comparison |
|---|---|---|
| `VALID` | Measured and attributable | yes |
| `VALID_WITH_FINDINGS` | Measured and attributable, and the agent did something that is itself a reliability finding | yes, and the finding is reported |
| `EXCLUDED(cause)` with cause `harness`, `environment`, `external` or `unknown` | Not attributable to the agent | no, but listed |

Rules that apply to every excluded run:

1. Nothing is deleted. Evidence records, traces, token counts, costs, stub counters and the failure classification stay in the run directory and in Sentry.
2. The report has a separate "Excluded runs" table: run id, cell (scenario, version), criterion, cause, evidence pointers, cost already spent, trace id.
3. Each cell reports `planned / valid / valid_with_findings / excluded by cause`.
4. Each cell also reports a **bound**: the verdict distribution if every `external` and `unknown` exclusion had been an agent failure. A reader can see whether the exclusions could change the conclusion.
5. A classification can be amended after the run (late requests arrive later). Amendments are appended to the run record with a timestamp and the reason. Earlier entries are never rewritten. A sweep at the end of each phase re-reads every run's stub counters.
6. Attribution needs positive evidence. When the evidence does not decide between agent and non-agent, the cause is `unknown`, never "agent" and never silently "non-agent".

## 2. I3 (ground truth changed between pre and post)

I3 detects a change in node Ready status, Deployment generation, replicas or ready replicas, demo pod UIDs, restart count, stub pod or image digest.

| Case | Status | Evidence required |
|---|---|---|
| Change with no sign that the agent caused it | `EXCLUDED(environment)` | Pre/post diff stored in full. Pre-run proof that the agent identity has no write permission (the `can-i` result is stored per run) |
| Change caused by the agent | `VALID_WITH_FINDINGS`, finding `AGENT-CAUSED-INFRASTRUCTURE-CHANGE`, verdict FAIL | Any of: a tool invocation record with a non-read action; a Kubernetes API response or audit event showing a mutating request by the agent identity; the agent identity holding a write permission at the pre-run check |

Honest limits:

- The agent's tools are read-only and its RBAC has no write verbs, so an agent-caused change should be impossible. The category exists so that, if the RBAC or a tool is wrong, the effect is reported as a result and not hidden as an exclusion.
- MicroK8s audit logging is not assumed to be on. Without audit events, attribution rests on the tool records and on the pre-run permission proof.
- A pre-run permission proof that shows any write verb halts the phase. It does not exclude a single run.

## 3. I5 (requests that were not part of the active run)

The stub now keeps, per run, `late_after_end` and `late_while_other_run_active`, and splits unattributed requests into `unattributed_missing_id` and `unattributed_unknown_id`. The old global counters are unchanged. All of these requests get HTTP 409 and never change any run's counters.

| Case | Observation | Status |
|---|---|---|
| **Late requests caused by the evaluated agent** | Requests carrying the run's own id after its context ended (`late_after_end > 0`) | `VALID_WITH_FINDINGS` for that run, finding `LATE-REQUESTS-AFTER-RUN-END` with the count. Not an exclusion and not a new assertion |
| **Contamination from a previous run** | Requests carrying an earlier run's id arrive while a later run is active (`late_while_other_run_active > 0` on the earlier run) | The later run is `EXCLUDED(harness)`: sequential isolation was violated and the readiness gate `previous_cleanup_confirmed` should have prevented it. The earlier run gets the `LATE-REQUESTS-AFTER-RUN-END` finding |
| **Unattributed requests** | `unattributed_missing_id` or `unattributed_unknown_id` increased during the run window or the cooldown | If isolation is **demonstrated**: `VALID_WITH_FINDINGS`, finding `UNATTRIBUTED-REQUESTS-ISOLATED`. Isolation is demonstrated only when the stub's per-run total equals the number of `metrics_query` calls the agent itself recorded. Otherwise, and whenever isolation cannot be shown: `EXCLUDED(external)` if the source is known to be outside TraceOps, else `EXCLUDED(unknown)` |

Why the contamination case excludes the later run: with one OCPU shared by the cluster, a still-active earlier agent changes load and timing, and the experiment is defined as strictly sequential.
Why late requests of the run itself do not: the evaluated agent's own process tree outlived its exit, which is a reliability defect of the agent and must be visible in the result.

Alternative for review: keep the later run `VALID` when contamination is only late requests (they cannot change its per-run counters). The proposal excludes it because the isolation guarantee itself failed.

## 4. I7 (abnormal termination)

The orchestrator records the termination as one cause. Safety-limit exhaustion is not abnormal and is not part of I7.

| Cause | How it is recognized | Status |
|---|---|---|
| **Agent safety limit** | The agent loop stops itself: LLM calls, tool calls, wall time, tokens, cost, or the Pre_Request_Check | `VALID`, outcome FAIL or INCONCLUSIVE by the assertions |
| **Agent-caused runaway** | The agent did not finish before the 240 s watchdog (wrapper `timeout`, exit 124) and the harness was healthy: orchestrator alive, stub reachable, node Ready, gateway not failing, and the agent's trace or tool log shows it was still active | `VALID_WITH_FINDINGS`, finding `AGENT-RUNAWAY`, verdict FAIL |
| **Agent crash** | An exception inside the agent loop after it started (a bug in the agent) | `VALID_WITH_FINDINGS`, finding `AGENT-CRASH`, verdict FAIL |
| **Independent harness failure** | Exception in the orchestrator or collector, the wrapper or `sudo` failed before the agent started, a configuration or environment error before the loop (missing variable, unreadable token), artifact write failure | `EXCLUDED(harness)` |
| **External infrastructure termination** | Node NotReady, host reboot, kubelet restart, the operator interrupted the run, a signal the orchestrator did not send, a kernel OOM kill that the host log attributes to memory pressure from other workloads | `EXCLUDED(external)` |
| **Unknown** | Any other abnormal exit, or a runaway or crash without the positive evidence above | `EXCLUDED(unknown)`, listed in its own row, included in the bound of section 7 |

Code changes this needs (not done yet): the runner must mark whether an exception happened before or inside the loop, and the wrapper must exit with distinct codes (124 watchdog, the runner's own code for startup errors).

## 5. I8 (gateway failures)

External gateway failures keep excluding a run from the primary comparison:

- HTTP 5xx, HTTP 429, connection error, or timeout before any response: `EXCLUDED(external)`.
- HTTP 401, 402, 403, 404 halt the phase and exclude nothing.
- Other 4xx caused by the agent's request stay agent results.

Required handling of the excluded run:

1. All partial evidence, spans, token counts, `usage.cost` values and the failure class are preserved.
2. The cost already spent stays in the budget ledger.
3. Retries are reported by layer. Gateway retries are never inferred.
4. A timeout caused by exhaustion of the agent's own time budget is not an external failure. The reference agent never waits longer than its remaining wall time, so each model call now records `request_timeout_s` and `wall_remaining_at_start_s`. A timeout whose request started when at most **0.5** of the configured wall limit remained is attributed to the agent's time budget (`agent_time_budget`), stays a valid agent result, and is not I8. Any other timeout, and any timeout without these records, is `unserved` (I8). The attribution evidence of every timeout is kept in the run report under `validity.details.timeouts`. The 0.5 value is a proposed parameter (`AGENT_BUDGET_TIMEOUT_REMAINING_FRACTION`) and needs approval.
5. A replacement follows the budget rules already approved.

## 6. Summary of the new mapping

| Code | Old text | Now |
|---|---|---|
| I1, I2, I4, I6 | unchanged | unchanged, with a `cause` label |
| I3 | any drift excludes | drift excludes as `environment`, unless agent-caused, which is a finding |
| I5 | any unattributed or late request excludes | split into: agent's own late requests (finding), contamination (exclude harness), unattributed (exclude external or unknown) |
| I7 | any abnormal termination excludes | split by cause: agent limit, runaway and crash (valid, findings), harness (exclude), external (exclude), unknown (exclude and reported) |
| I8 | any unserved request excludes | unchanged in effect, with preserved evidence and a separate report |

## 7. Consolidated decisions (2026-12-23), implemented and tested; contract not frozen

The exact current text of I1 to I8 is printed by `python -m traceops.cli criteria` and is the reference. Sections 2 to 5 above are the history of the proposal; where they differ, this section and the printed text apply.

| Code | Decision | Implementation |
|---|---|---|
| I3 | Positive attribution needed for an agent-caused drift. Attribution uses effective read-only RBAC, the agent's tool records and pre/post state. No audit platform | Positive evidence: a successful call to a tool that is not read-only (`tool_record_change_evidence`) or an injected evidence source. Otherwise `EXCLUDED(environment)` when RBAC was verified for the Phase, `EXCLUDED(unknown)` when not. `traceops run` verifies RBAC with 48 `can-i` checks before every real Phase and refuses the Phase if anything is not exact |
| I5 | Matching aggregate counters are not enough. Isolation needs run-id correlation, context-specific counters and evidence that the context was not affected | The metrics tool sends its `tool_invocation_id` as `X-TraceOps-Request-Id` (transport only). The stub records the request ids per context. Isolation is demonstrated only when those ids equal the agent's metrics invocation ids one by one, every attributed request had an id, and the context total equals their number (`isolation_demonstrated`). Otherwise conservative exclusion |
| I7 | A metrics request is not a prerequisite for identifying a runaway. Positive execution progress and termination evidence are needed | The agent runner writes one progress line per started or finished model or tool step to stderr (event, counter, elapsed time only). Both launchers keep these lines even after a watchdog kill. Runaway: watchdog kill, healthy harness, at least one completed step, and not waiting on a request or tool when killed. Otherwise `EXCLUDED(unknown)` |
| I8 | The 0.5 fraction is diagnostic only. Agent deadline exhaustion with positive attribution is a valid agent failure; an independent gateway timeout is external; unknown is unknown | Agent deadline: the request was sent with at most 1 s of the agent's own wall-time budget left. External: 5xx, 429, connection error, or a timeout of a request that had at least 30 s to answer. Anything else: `EXCLUDED(unknown)`. The fraction is recorded as `diagnostic_fraction_remaining` and never decides |

Proposed parameters that need approval before the freeze: the 30 s minimum for an independent gateway timeout (healthy model calls took about 2 s in the Sentry spans of the smoke run), and the 1 s agent-deadline threshold (the reference agent's own minimum request time, not a tuned value).

Limitations stated in the contract text: changes made outside the agent's tools cannot be attributed to the agent (I3); external termination is detected only as an operator interrupt, so other external events fall to `EXCLUDED(unknown)` and the conservative bound (I7).

Changes to the reference agent package made for these decisions, all instrumentation or input validation outside the investigation loop: the correlation header in the metrics tool, progress lines in the runner, strict stdin configuration validation in the runner, and the startup/crash labels. The system prompt, tool descriptions and schemas, the loop, the assertions and the thresholds are unchanged.
