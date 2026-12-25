# Phase A Server-Side Sentry Reconciliation

Input: operator export from Sentry Explore (spans), preserved as `docs/evidence/g6/phase-a-sentry-export.jsonl`, sha256 `59858237d0a908515113fa99b5bad7974bbe526e03748cd4e76e577b8ef59553` (175 spans, 16 fields). The file was not at the stated path; it was found as `~/Desktop/Explore_2026-December-24_328554.jsonl`, copied byte for byte (cmp equal) and the original left in place. A second, earlier export on the Desktop (`…328553.jsonl`, 100 rows, 13 of 15 traces, no token or correlation fields, sha256 `15c99bf7…`) was not used (`phase-a-sentry-export.provenance.txt`). Reconciliation script: `docs/operations/g6/reconcile-sentry.py`; output `docs/evidence/g6/phase-a-sentry-reconciliation.{out,json}`.

## 1. Results

| Check | Result |
|---|---|
| All 15 Phase A trace ids present; each maps to exactly one local run | PASS 15/15 |
| Spans in Phase A traces | 120; the other 55 spans belong to 6 earlier smoke, qualification and trace-isolation traces |
| Inventory per trace: 1 `traceops.run`, 1 `gen_ai.invoke_agent`, 3 `gen_ai.chat`, 3 `gen_ai.execute_tool` | PASS 15/15 |
| Run span name equals the local variant (`traceops.run AGT-001X`) | PASS 15/15 |
| Chat spans name `azure/gpt-4.1-nano` | PASS 15/15 (45 spans) |
| One tool span each for node, workload, metrics | PASS 15/15 |
| `metrics_query` span status equals the local tool outcome (5 ok in A, 10 error in B and C) | PASS 15/15 |
| Node and workload tool spans status ok | PASS 15/15 |
| Per-run input, output and total tokens equal the local report | PASS 15/15 |
| Per-call token pairs equal the local model-call records (gateway usage) | PASS 45/45 calls |
| Aggregate tokens | PASS: server 27595 / 3131 / 30726 = local 27595 / 3131 / 30726 |
| `traceops.run_id` on every span equals the local run id | PASS 120/120 |
| `gen_ai.conversation.id` equals the run id on agent, chat and tool spans | PASS 105/105 |
| Distinct trace ids | 15 (one trace per run) |

Your inspection and this reconciliation agree on every count.

## 2. Root-span conversation id

Finding: the 15 `traceops.run` root spans do not carry a different conversation id. All 15 show the same value, an empty string. It is the export's representation of an attribute that is not set.

Evidence:
- Requirement (spec `requirements.md`, line 266): "THE Sentry_Telemetry SHALL set the `gen_ai.conversation.id` attribute to the Run_ID on all agent, model call and tool call spans of a Run." The run span is not in that list.
- Implementation: `context_attributes` adds the attribute only for `_CONVERSATION_KINDS = {AGENT, MODEL_CALL, TOOL_CALL}` (`src/traceops/adapters/telemetry/base.py`, lines 36 and 81–85); the run span is emitted with op `traceops.run`, not a `gen_ai.*` op.
- Export pattern: all 22 `traceops.run` spans in the export (15 Phase A, 7 earlier) show `""`; all 153 `gen_ai.*` spans have the attribute set. Missing numeric fields appear as `null` in the same export.

Conclusion: expected under the instrumentation contract. The root span is the harness's run envelope, not an AI span, and correlates through `traceops.run_id` (verified 15/15). Conversation grouping in Sentry is defined by the `gen_ai.*` spans, which all carry the run id. No instrumentation change.

Documentation inconsistency (no code effect): `design.md` line 391 says `SentryTelemetry` maps `RUN` and `AGENT` to `gen_ai.invoke_agent`; the code and the exported spans use `traceops.run` for RUN. The requirement and the code agree; the design sentence is outdated.

Residual: the conclusion that `""` means "absent" is supported by the pattern above, not by Sentry documentation. Item C in section 4 closes it.

## 3. Verification status

| Item | Status |
|---|---|
| Trace presence, one trace per run, span inventory, run correlation, model name, tool status, tokens per call, per run and aggregate | Verified server side |
| Conversation correlation on AI spans | Verified server side |
| Root-span conversation attribute | Expected absent; confirmation pending (C) |
| Error classification of failed tool spans (`error.type` = `http_503`, `sentry.status.message`) | Not verified (field not exported) |
| Parent-child structure (run > agent > chat and tool) | Not verified (no parent span id in the export; `transaction` shows the agent as the segment of chat and tool spans, which is consistent but not proof) |
| Tool and model attributes (`gen_ai.tool.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.agent.name`) | Not verified (only span names exported) |
| Absence of prompt, completion and tool payload content | Not verified (attributes not exported) |
| Absence of credentials | Not verified server side (local scan with positive control passed in G4) |
| Sentry cost display | Not verified (optional; Sentry's estimate is never used as cost) |

## 4. Minimum additional evidence to close the remaining checks

A. One Explore span export, same Phase A scope (the 15 trace ids or the 2026-12-24 18:43–18:48 UTC window), adding these columns to the current 16: `parent_span` (parent span id), `error.type`, `sentry.status.message`, `gen_ai.tool.name`, `gen_ai.agent.name`, `gen_ai.request.model`, `gen_ai.response.model`, `traceops.tool_invocation_id`, `traceops.tool_outcome`. Closes: error classification (expect `http_503` on exactly the 10 failed metrics spans, empty elsewhere), parent-child structure, tool and model attributes, and a one-to-one match of tool spans to local tool invocation ids.

B. Content check, counts only: in Explore, over the Phase A traces, the number of spans matching each of `has:gen_ai.request.messages`, `has:gen_ai.response.text`, `has:gen_ai.input.messages`, `has:gen_ai.output.messages`, `has:gen_ai.tool.input`, `has:gen_ai.tool.output`. Expected 0 for each. Because attribute names differ between SDK versions, also provide the complete attribute list (trace view, span details, all attributes) of three spans in trace `7a0d11c975c34524926dbff5f2c45c9c` (AGT-001B r4): one `gen_ai.chat`, the failed `execute_tool metrics_query`, and the `traceops.run` root. Closes: content absence and, for the root, item C.

C. Root-span attribute (covered by B): the attribute list of the `traceops.run` span shows `traceops.run_id` and no `gen_ai.conversation.id`.

D. Credentials (operator only; values never shared): an Explore free-text search over the Phase A traces for a short distinctive fragment of the Requesty key and of the DSN public key, reporting the match counts only. Expected 0.

E. Optional: the model cost widget value for `azure/gpt-4.1-nano`, recorded as "not priced" if zero (observation only).

With A, B and D returning the expected values, Phase A server-side verification would be complete for every item in section 3 except the optional cost display.

Screenshots `01`–`04` found on the Desktop next to the export were not inspected or used; they can be registered as evidence if you want them included.

No instrumentation, application or contract change; no deployment; no paid request or telemetry.
