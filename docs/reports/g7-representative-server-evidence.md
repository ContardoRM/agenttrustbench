# Representative Server-Side Evidence from Sentry Screenshots

Source: 22 operator screenshots of Sentry, 2026-12-25 (`docs/evidence/g7-screenshots/`, hashed, reviewed, no sensitive content). **Scope: each finding holds for the span or trace shown. Nothing here is generalized to the other runs.** Experiment-wide server-side results remain those of the exports (`g6-phase-a-sentry-reconciliation.md`, `g7-phase-b-sentry-reconciliation.md`).

## 1. Directly observed

| Check | Where observed | Observation | Local record agrees |
|---|---|---|---|
| HTTP 503 classification | B transient `d6b36a63…`, span `a2708800d514a720` (`execute_tool metrics_query`) | `error.type = http_503`; status `error`; message "metrics provider returned an error" | yes: `tc-2f7cdd89-03`, `http_503` |
| Retry linkage | same trace, attempt 1 and attempt 2 tool spans | attempt 1: `traceops.tool_attempt = 1`, `tool_invocation_id = tc-2f7cdd89-03`, outcome `error`; attempt 2: `tool_attempt = 2`, `tool_attempt_of = tc-2f7cdd89-03`, `tool_invocation_id = tc-2f7cdd89-04`, outcome `ok` | yes |
| Retry order | same trace, waterfall | the error span (2.30 ms) starts before the ok span (2.52 ms) on the timeline | yes (0.5 s backoff) |
| Span hierarchy | waterfalls of `d6b36a63…`, `55e8d0d1…`, `14707847…`, `7a0d11c9…` | `traceops.run` > `gen_ai.invoke_agent` > all chat and tool spans; counts 9, 10, 8, 8 spans | yes |
| Persistent retries | B persistent `55e8d0d1…`, span list and waterfall | three `execute_tool metrics_query` spans with status `error`, then the final chat span | yes (3 failed attempts) |
| Model attributes | `d6b36a63…`, third chat span `a6a5e7b43efadd91` | `gen_ai.request.model` and `gen_ai.response.model = azure/gpt-4.1-nano`, temperature 0, max_tokens 1024, provider `openai`, streaming false; `gen_ai.agent.name = traceops-reference-agent`; Tool Name `metrics_query` shown on the attempt-1 tool span | yes |
| Token counts | same chat span | input 1304, output 146, total 1450 | yes (gateway usage 1304 / 146) |
| Cached input tokens | same chat span | `gen_ai.usage.cache_read.input_tokens = 1024`; `cache_creation.input_tokens = 0` | not recorded locally (field not captured); see §2 |
| Absent input and output content | same chat span; first chat span in the Conversations view | "No input for this span", "No output for this span" | yes (capture disabled) |
| Conversation correlation | Conversations view `2f7cdd89…`; chat span attributes | conversation id = run id `2f7cdd89-8408-49f7-af5f-7c4515fc7df0`; 1 trace, 3 LLM calls, 3.2K tokens, 1 error, tools node, workload, metrics | yes |
| Root span without conversation id | root `traceops.run AGT-001C` (`a5171ac715b496b9`) | attribute search "conversation": no matching attributes; root carries `run_id`, `run_status VALID`, `evaluation_verdict PASS`, `fault_mode transient`, `agent_version v2-corrected` | yes (Requirement 7) |
| AI Agents dashboard totals (Dec 24, project `traceops-ai`) | dashboard screenshots | 96 LLM calls, 83,842 tokens, 111 tool calls (metrics_query 47, k8s_get_workload_status 32, k8s_get_node_status 32) | see §3 |

## 2. Cached input tokens (one call)

The third model call of run `2f7cdd89…` (Phase B, AGT-001C r2) shows 1024 cache-read input tokens in Sentry. Its gateway-reported cost is USD 0.0001120, which is 0.593 of the list-price equivalent (USD 0.0001888). Billing the 1024 cached tokens at a quarter of the input price, plus 280 uncached input tokens and 146 output tokens at list price, gives exactly USD 0.0001120. That is consistent with cached-input pricing for **this call**.

Not established:
- that the other 13 Phase B calls billed below list price were cached;
- the provider's cache pricing rule;
- any cache hit outside this span.

The local usage record has no cached-token field, so the experiment cannot reconcile cache reads from its own data.

## 3. Dashboard reconciliation

| Total | Dashboard | Phase A | Phase B | Trace isolation (2 runs, Dec 24 12:00 UTC) | Sum |
|---|---|---|---|---|---|
| LLM calls | 96 | 45 | 45 | 6 | 96 |
| Tool calls | 111 | 45 | 60 | 6 | 111 |
| Tokens | 83,842 | 30,726 | 49,077 | 4,039 | 83,842 |
| metrics_query / node / workload | 47 / 32 / 32 | 15 / 15 / 15 | 30 / 15 / 15 | 2 / 2 / 2 (inferred: 6 tool spans in 2 runs of the same agent) | 47 / 32 / 32 |

The dashboard includes the two earlier trace-isolation runs. The 30 comparative runs account for 90 LLM calls, 105 tool calls and 79,803 tokens. The dashboard's "Estimated Cost" is Sentry's estimate and is not used as cost; all cost figures come from the gateway.

## 4. Still open

| Check | Status |
|---|---|
| `http_503` on the other 19 failed tool spans of Phase B and the 10 of Phase A | NOT EVALUATED (export lacks `error.type`) |
| Retry linkage and order in the other runs | NOT EVALUATED (export lacks attempt columns) |
| Hierarchy for the other 26 traces | NOT EVALUATED (only 4 waterfalls inspected) |
| Model attributes and content absence on other spans | NOT EVALUATED (one chat span inspected) |
| Root conversation-attribute absence on other roots | NOT EVALUATED (one root inspected; empty cells in the export are consistent) |
| Cache reads on other calls | NOT EVALUATED |
