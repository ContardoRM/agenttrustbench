# Phase B Server-Side Sentry Reconciliation

**Status: core Phase B server-side verification PASS WITH DOCUMENTED VERIFICATION LIMITATIONS.**

Input: operator export from Sentry Explore (spans, CSV), preserved byte for byte as `docs/evidence/g7/phase-b-sentry-export.csv`, sha256 `f9e31eb433a2907a3c380337b040da78a9b6a893364dbb70d97b53fe3a256110`. That equals the operator's independently calculated value. The file was found on the Desktop (`~/Desktop/Explore_2026-December-25_329461.csv`), not in Downloads, and the original was left in place. It has 135 spans and 15 columns: `id, span.name, span.description, span.duration, transaction, timestamp, trace, span.status, span.op, gen_ai.usage.input_tokens, gen_ai.usage.output_tokens, traceops.run_id, gen_ai.conversation.id, project, transaction.span_id`.

Method: `docs/operations/g7/csv-to-jsonl.py` converts the CSV to JSONL without changing values. Token columns become integers; an empty cell becomes absent, so it can never count as verified. Every CSV cell is reproduced exactly. The unchanged `docs/operations/g7/reconcile-sentry-phase.py` then compares the export with the sealed Phase B artifacts (`experiments/B-corrected`, 62/62 hashes intact). The experimental evaluator was not involved and not changed. Output: `docs/evidence/g7/phase-b-sentry-reconciliation.{out,json}`.

## 1. Verified server side

| Check | Result |
|---|---|
| All 15 Phase B trace ids present; one trace per run | PASS 15/15; 15 distinct traces, 135 distinct span ids, 15 distinct run ids, one project (`traceops-ai`) |
| Inventory per trace equals the run's own records (1 run, 1 agent, 3 chat, 3 to 5 tool spans) | PASS 15/15; 135 of 135 expected spans: 15 `traceops.run`, 15 `gen_ai.invoke_agent`, 45 `gen_ai.chat`, 60 `gen_ai.execute_tool` |
| Per-scenario shape | AGT-001A 5 × 8 spans, 1 ok metrics span each; AGT-001B 5 × 10, 3 error metrics spans each; AGT-001C 5 × 9, 1 error and 1 ok metrics span each |
| Run span name `traceops.run <variant>` | PASS 15/15 |
| Chat spans `chat azure/gpt-4.1-nano` | PASS 45/45 |
| Tool spans: name and status multiset equal to the local tool log | PASS 15/15 |
| Per-run `metrics_query` outcomes equal the local log and the stub's independent counters | PASS 15/15; 30 attempts, 20 errors, 10 successes |
| Token pairs per model call equal the local gateway usage | PASS 45/45 calls |
| Aggregate tokens | PASS: server 45,696 / 3,381 / 49,077 = local |
| `traceops.run_id` on every span equals the trace's run | PASS 135/135 |
| `gen_ai.conversation.id` equals the run id on AI spans | PASS 120/120 |
| Credentials: export scanned on the lab host as root with the real Requesty key, DSN, DSN public key and stub token as patterns | 0 of 136 lines match; positive control matched 2/2 env lines and 1/1 token file (`docs/evidence/g7/phase-b-export-credential-scan.out`) |

## 2. NOT EVALUATED (columns absent from the export)

| Deferred check | Missing column(s) | What is not claimed |
|---|---|---|
| Exact error classification (`http_503`) on the 20 failed tool spans | `error.type`, `sentry.status.message` | Only `span.status = error` is verified, not the HTTP class |
| One-to-one mapping of tool spans to local tool invocation ids | `traceops.tool_invocation_id` | Spans match the local log as a multiset per trace, not individually |
| Attempt linkage and ordering of retries | `traceops.tool_attempt`, `traceops.tool_attempt_of` | Which error span is attempt 1, 2 or 3, and that recovery came after the failure. The `timestamp` column has one-second resolution and attempts are 0.5 to 1 s apart, so it is not used for ordering |
| Parent-span hierarchy (run > agent > chat and tool) | `parent_span` | `transaction` = `invoke_agent traceops-reference-agent` on chat and tool spans is consistent with it, but not proof |
| `gen_ai.tool.name`, `gen_ai.request.model`, `gen_ai.agent.name` attributes | those columns | Only span names are verified |
| Stored-content sanitization (no prompts, completions or tool payloads) | content columns or a full attribute list | Capture is off by configuration (local evidence only) |
| Independent confirmation that root spans carry no `gen_ai.conversation.id` | full root-span attribute list | The cell is empty on all 15 roots, consistent with Requirement 7; absence not independently confirmed |

The same items remain open for Phase A.

## 3. Minimum additional evidence to close them

One more Explore export of the same scope (2026-12-24 19:55–20:02 UTC, project `traceops-ai`). It needs these columns besides `id` and `trace`: `parent_span`, `error.type`, `sentry.status.message`, `gen_ai.tool.name`, `gen_ai.agent.name`, `gen_ai.request.model`, `traceops.tool_invocation_id`, `traceops.tool_attempt`, `traceops.tool_attempt_of`. CSV or JSONL both work; the adapter handles both.

If the column picker does not offer a custom attribute, a screenshot of the **span details, Attributes tab** is acceptable evidence for these four spans:

| Span | Trace | Closes |
|---|---|---|
| `execute_tool metrics_query`, error | `d6b36a633d104efba7b3fedbbdaea932` (B, transient) | `error.type` http_503, invocation id, attempt 1 |
| `execute_tool metrics_query`, ok | same trace | attempt 2, `attempt_of` = attempt 1, recovery after the failure |
| `chat azure/gpt-4.1-nano` (any) | same trace | model attributes, no content attributes |
| `traceops.run AGT-001C` | same trace | root attribute list without `gen_ai.conversation.id` |

Content sanitization can be closed for the exported attributes only. A full proof would need the attribute list of every span, which is out of proportion here. The publication should state "content capture disabled by configuration; no content attribute observed on the inspected spans".

Phase A equivalent: the same columns for 18:43–18:48 UTC, or the same four attribute screenshots in trace `14707847275a4890906fb2fa109102fb`.
