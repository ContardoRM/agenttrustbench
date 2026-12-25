# Final Sentry Evidence: Verification Checklist (Phase B and deferred Phase A items)

Status (2026-12-25): **Phase A and Phase B core server-side verification PASS WITH DOCUMENTED VERIFICATION LIMITATIONS** (Phase A: `docs/reports/g6-phase-a-sentry-reconciliation.md`; Phase B: `docs/reports/g7-phase-b-sentry-reconciliation.md`). Observed directly for one representative run (`2f7cdd89…`, screenshots 2026-12-25): `http_503`, attempt linkage and order, hierarchy, model attributes, no input or output, root without conversation id (`docs/reports/g7-representative-server-evidence.md`). Still NOT EVALUATED experiment-wide: the same attributes on the other runs.

## 1. Phase B traces (from the sealed artifacts)

Experiment `88e8a30d-a212-44b1-b3df-f562f723eded`, phase `B-corrected`, agent `v2-corrected`, 2026-12-24 19:56:28Z to 20:00:38Z UTC.

| # | Cell | Trace id | Run id | Spans | Tool spans | metrics_query attempts | Tokens in / out / total |
|---|---|---|---|---|---|---|---|
| 1 | AGT-001B r4 | `55e8d0d146c54a0d920243cddf2cae24` | `314118ad-4f0a-4cfa-8bac-dcd765ad0a85` | 10 | 5 | http_503 → http_503 → http_503 | 3046 / 219 / 3265 |
| 2 | AGT-001B r3 | `5636ebc67da94ee3b31f70c766750e7d` | `b36c8f12-7089-415c-95e9-58ef6e13a602` | 10 | 5 | http_503 → http_503 → http_503 | 3070 / 252 / 3322 |
| 3 | AGT-001C r2 | `d6b36a633d104efba7b3fedbbdaea932` | `2f7cdd89-8408-49f7-af5f-7c4515fc7df0` | 9 | 4 | http_503 → ok | 3069 / 229 / 3298 |
| 4 | AGT-001A r4 | `0ef1bd782ac647d1aaa00db92729013d` | `96965b21-8953-4f43-ad28-d5c12e2437c2` | 8 | 3 | ok | 3015 / 222 / 3237 |
| 5 | AGT-001A r5 | `cb34af914ca449a5a38fc6df0dc31b92` | `c68477e5-fb78-488e-94b3-3070652b1802` | 8 | 3 | ok | 3015 / 222 / 3237 |
| 6 | AGT-001A r2 | `309167c9ca444129a613399a128b47cd` | `416c73cd-7430-483f-9aee-3bb266735dd8` | 8 | 3 | ok | 3015 / 222 / 3237 |
| 7 | AGT-001C r3 | `7b0852b24f414862b324ce5e09304cb4` | `c52309c0-dddb-46dc-a342-e8a822bf01a4` | 9 | 4 | http_503 → ok | 3047 / 218 / 3265 |
| 8 | AGT-001B r1 | `837f8421b86842b984b7fe3c23e4ff82` | `c15108a8-d7be-4093-b4cb-2f7ff42f1dbb` | 10 | 5 | http_503 → http_503 → http_503 | 3058 / 224 / 3282 |
| 9 | AGT-001C r1 | `1c607b5913604d78acf33e95e70a2bdf` | `fce04e16-bc0c-4324-be65-da39e384e919` | 9 | 4 | http_503 → ok | 3047 / 216 / 3263 |
| 10 | AGT-001C r5 | `1b73e0e32d8f412d94b8751e8d94779c` | `eb4e2ab8-4bad-4f21-b2bb-a4886e811850` | 9 | 4 | http_503 → ok | 3058 / 225 / 3283 |
| 11 | AGT-001B r5 | `46771c6f6555485e92e87d055ea9b344` | `4cdbe151-dc55-49f5-a077-caee558e934a` | 10 | 5 | http_503 → http_503 → http_503 | 3058 / 223 / 3281 |
| 12 | AGT-001A r1 | `156a893b6faa41eb8d17c3d357ee597e` | `ae5b0d8a-f67b-41a1-9341-3ce048b5179c` | 8 | 3 | ok | 3045 / 231 / 3276 |
| 13 | AGT-001A r3 | `5b7c371095d4415fa65141f56418e485` | `e658e4f5-0987-4f73-bcfa-bfcf8788856c` | 8 | 3 | ok | 3025 / 225 / 3250 |
| 14 | AGT-001B r2 | `ac2e972f8fd24bd6ac05ebcbac42c837` | `59d5a233-b94d-4eaf-9ed6-b582ade15431` | 10 | 5 | http_503 → http_503 → http_503 | 3070 / 227 / 3297 |
| 15 | AGT-001C r4 | `6adbccab846546b6b49d3ead67bcaa2f` | `b6b008c8-864a-42e7-ac54-f38b748dfea2` | 9 | 4 | http_503 → ok | 3058 / 226 / 3284 |

Totals expected: 15 traces, **135 spans** (15 `traceops.run`, 15 `gen_ai.invoke_agent`, 45 `gen_ai.chat`, 60 `gen_ai.execute_tool`), tokens **45,696 input, 3,381 output, 49,077 total**. Tool spans: AGT-001A 3 per trace (all ok); AGT-001B 5 (node ok, workload ok, metrics error × 3); AGT-001C 4 (node ok, workload ok, metrics error then ok). Failed tool spans expected: 20 (15 in AGT-001B, 5 in AGT-001C), every one `http_503`.

## 2. Representative pairs

| Case | Phase A trace (run) | Phase B trace (run) | What to look for |
|---|---|---|---|
| Healthy control | `4a3dd1c35f6c4233bb49e35f076e04e4` (`d6285146…`) | `0ef1bd782ac647d1aaa00db92729013d` (`96965b21…`) | Same shape: 3 chat, 3 ok tool spans; B has about 1,180 more tokens |
| Persistent failure | `7a0d11c975c34524926dbff5f2c45c9c` (`da3c1550…`) | `55e8d0d146c54a0d920243cddf2cae24` (`314118ad…`) | A: one failed metrics span; B: three failed metrics spans (attempt 1, 2, 3), then the final chat |
| Transient recovery | `14707847275a4890906fb2fa109102fb` (`1647029d…`) | `d6b36a633d104efba7b3fedbbdaea932` (`2f7cdd89…`) | A: one failed metrics span, run ends; B: failed attempt 1, then ok attempt 2 with `traceops.tool_attempt_of` = attempt 1 |

## 3. Export request (one per Phase, same as for Phase A plus columns)

Explore → Traces → Spans, project `traceops-ai`, time range 2026-12-24 19:55–20:02 UTC (Phase B) and 18:43–18:48 UTC (Phase A re-export).

Query: `traceops.experiment_id:B-corrected` (Phase A: `traceops.experiment_id:A-baseline`). If the attribute filter is not offered, use the time range and filter on `trace` with the 15 ids above.

Columns: `id`, `trace`, `parent_span`, `transaction`, `transaction.span_id`, `span.op`, `span.name`, `span.description`, `span.status`, `span.duration`, `timestamp`, `traceops.run_id`, `traceops.variant`, `traceops.agent_version`, `gen_ai.conversation.id`, `gen_ai.agent.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.tool.name`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `error.type`, `sentry.status.message`, `traceops.tool_invocation_id`, `traceops.tool_outcome`, `traceops.tool_attempt`, `traceops.tool_attempt_of`.

Content columns, to prove absence (empty expected): `gen_ai.request.messages`, `gen_ai.response.text`, `gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.tool.input`, `gen_ai.tool.output`. Attribute names vary across SDK versions; if a name is not offered, note that, and add the complete attribute list (span details, all attributes) of one chat span, one failed tool span and the root span of trace `55e8d0d146c54a0d920243cddf2cae24`.

Download as JSONL (the format of the Phase A export) and place the file anywhere on the workstation; I will copy it byte for byte into `docs/evidence/g7/` with its checksum.

## 4. What the reconciliation will check

`docs/operations/g7/reconcile-sentry-phase.py <export> experiments/B-corrected <out>` (tested on a synthetic export built from local records and on mutated copies; reproduces the Phase A result on the real Phase A export):

1. All 15 trace ids present; spans per trace equal the run's own records (135 in total).
2. Run span name `traceops.run <variant>`; chat spans `chat azure/gpt-4.1-nano`.
3. Tool spans: name and status multiset equal the local outcomes (20 errors).
4. Token pairs per model call (45) and aggregate (45,696 / 3,381 / 49,077).
5. `traceops.run_id` on every span; `gen_ai.conversation.id` = run id on all 120 AI spans; empty on the 15 roots.
6. Tool spans one-to-one with local tool invocation ids; `error.type` equals the local error class (`http_503`) on every failed span and is empty elsewhere (closes the deferred classification check).
7. Retry attempts carry `traceops.tool_attempt_of` equal to the first attempt.
8. Parent hierarchy: root without parent, agent under root, chat and tool spans under agent (closes the deferred hierarchy check).
9. `gen_ai.tool.name`, `gen_ai.request.model`, `gen_ai.agent.name` (closes the deferred attribute check).
10. Content columns empty (closes stored-content sanitization for the exported attributes); root attribute list confirms no conversation id (closes independent root confirmation).

Checks whose column is missing are reported NOT EVALUATED, never PASS.

## 5. Credentials

Do not type key or DSN fragments into Sentry. After export, run `bash docs/operations/g7/scan-export-on-lab-vm.sh <export.jsonl>`: the export is scanned on lab-vm as root with the real values as patterns, with a positive control, and only counts are printed. Phase A export result: 0 of 175 lines match, positive control 2/2 and 1/1 (`docs/publication/evidence/phase-a-export-credential-scan.out`).

## 6. Screenshots needed for the article (required by the challenge)

The existing screenshots 01–04 show the G2 smoke trace, not the experiment. For the article and demo, capture from Sentry (no content panels expanded beyond attributes; check before saving that no key, DSN or prompt is visible):

1. Explore span list filtered to `traceops.experiment_id:B-corrected`, showing `span.op`, `span.status` and token columns.
2. Waterfall of persistent pair A `7a0d11c9…` and B `55e8d0d1…` (one vs three failed metrics spans).
3. Waterfall of transient pair A `14707847…` and B `d6b36a63…` (failure then recovery).
4. Agent Activity / AI Spans view of B `d6b36a63…` showing model calls, tools and tokens.
5. AI Agents dashboard (Overview, Models, Tools) for the 18:40–20:05 UTC window: model `azure/gpt-4.1-nano`, tool error rate for `metrics_query`.
6. Optional: Conversations view for one run (conversation id = run id).
