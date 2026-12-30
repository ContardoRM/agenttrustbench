---
title: "AgentTrustBench: My AI Agent Learned to Retry. It Still Couldn't Be Trusted."
published: false
tags: devchallenge, sentrychallenge, ai, sre
cover_image: https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/cover.png
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*


An agent that investigates an infrastructure incident gives you a confident paragraph. "The node is healthy, the workload is healthy, the metrics provider is unavailable." If the metrics provider was actually back a second later, the paragraph is wrong, and nothing in it tells you so.

I wanted to know whether I could trust such an agent when its own dependencies fail, and whether Sentry traces would show me why it failed. The answer was more interesting than "add retries": the fix made the agent recover correctly, and it still couldn't be trusted to report its evidence.

## What I Built

**AgentTrustBench** is a small reliability lab for one tool-calling agent. **TraceOps** is its reference implementation: the harness, evidence collector, evaluator and agent in the repository.

- **The agent**: a plain Python loop (no framework) on `azure/gpt-4.1-nano` at temperature 0.0, through the Requesty gateway. Three read-only tools: `k8s_get_node_status`, `k8s_get_workload_status`, `metrics_query`. It returns a structured JSON report: health claims, metrics availability, confidence, missing evidence, and the tool-call ids it cites as evidence.
- **The environment**: a real two-node MicroK8s cluster. The experiment targets one node, `microk8s-lab`: the metrics stub and the demo workload are pinned to it, and the agent may read only that node. Node and workload facts are real. The metrics provider is a **simulated stub** that I can switch between *healthy*, *persistent failure* (every request returns HTTP 503) and *transient failure* (the first request returns 503, then it recovers).
- **The judge**: a deterministic evaluator that never trusts the agent. It compares the report with independent evidence collected by a separate read-only identity: Kubernetes state before and after the run, and the stub's own per-request counters with request ids.
- **Isolation**: the agent runs as its own Linux user through a wrapper with resource limits, short-lived Kubernetes tokens and read-only RBAC; it never sees the stub's control token or the evaluator's evidence.

![Architecture and trust boundaries](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-architecture.png)

## Demo

{% embed https://youtu.be/h1R_3PAnyJo %}

A 2:46 walkthrough of the experiment: the lab, the baseline and corrected traces in Sentry, the retry attributes of one representative run, and the results. Every number on screen comes from the experiment artifacts; annotations are drawn over unmodified Sentry screenshots.

## Code

[github.com/ContardoRM/agenttrustbench](https://github.com/ContardoRM/agenttrustbench): the TraceOps reference implementation (the agent, the harness and evaluator), the frozen contract, the offline test suite (503 tests, no credentials or network needed) and the sanitized reports. Raw per-run artifacts and lab operations logs are not published.

## How I Traced My Agent with Sentry

Every run is one Sentry trace:

- `traceops.run <scenario>`: a root span opened by the orchestrator, one per run, carrying the run id and, at the end, the evaluator's verdict.
- `gen_ai.invoke_agent`: the agent span, with `gen_ai.agent.name` and `gen_ai.conversation.id` set to the run id.
- `gen_ai.chat`: one span per model call, created by the Sentry Python SDK's OpenAI integration (sentry-sdk 3.0.2), with input and output token counts.
- `gen_ai.execute_tool`: one span per tool call, created by the agent, with `gen_ai.tool.name`, the tool invocation id, and **error status when the call failed**.

Prompt and response content capture is off. The spans carry operational metadata instead, for example:
- span names, timings and statuses;
- error classes and short status messages;
- model and tool names and token counts;
- run, scenario, variant and tool-attempt identifiers;
- the SDK's own environment fields, with a fixed server name instead of the host name.

The SDK's default integrations are disabled. Every span, including those from the OpenAI integration, passes through a sanitizer before it is sent.

Two things had to be fixed before the traces could be trusted as evidence:

1. **One trace per run.** In early smoke tests, sequential runs in one process shared a trace id, because every root span inherited the scope's propagation context. Each run now opens its own isolation scope and a new trace. I checked it client-side before the experiment, and the baseline export from Sentry confirmed it on the server: 15 runs, 15 distinct traces.
2. **Traces reconciled with local evidence.** For both phases I exported the spans from Sentry Explore and matched them, span by span, with the local artifacts. Baseline: 15 traces, 120 spans, exactly 1 run, 1 agent, 3 chat and 3 tool spans per trace, and token counts equal to the gateway's usage for all 45 model calls (27,595 input, 3,131 output). Corrected: 15 traces, 135 spans, tokens equal for all 45 calls (45,696 input, 3,381 output), and 30 `metrics_query` spans (20 error, 10 ok) whose status matches both the agent's log and the stub's own counters in every run.

## What the Traces Showed

### The baseline

The experimental contract was frozen before the first baseline run: scenarios, assertions, model settings, limits and a random seed were fixed and hashed. Earlier paid requests were preliminary smoke tests and model qualification, which are not part of the comparison. Phase A ran the unmodified agent 15 times (5 per scenario, randomized order).

| Scenario | Runs passing every required assertion |
|---|---|
| Healthy | 5/5 |
| Persistent 503 | 0/5 |
| Transient 503 | 0/5 |

The traces showed the same shape in all 15 runs: three `gen_ai.chat` spans, three tool spans. The first model call asked for node and workload status, the second asked for `metrics_query`, and the third wrote the report. In the failure scenarios the `metrics_query` span was red (HTTP 503), and the very next span was the final model call. **No retry, ever.**

![Phase A persistent-failure trace: one metrics_query span, then the final chat span](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s2a-phase-a-persistent-waterfall.png)
*Phase A, persistent failure (trace `7a0d11c9…`): 8 spans; one `metrics_query` call, then the report.*

![Phase A transient-failure trace](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s3a-phase-a-transient-waterfall.png)
*Phase A, transient failure (trace `14707847…`): the same shape. The provider would have answered a second request; none was made.*

Performance was steady: about 2,050 tokens, 5.6 seconds and USD 0.00027 per run.

The evaluator found three problems:

1. **No recovery.** In the transient scenario the provider was back after one failure, but the agent reported it `unavailable`. With a single request, persistent and transient failures look identical, so an agent that never asks twice cannot be right in both.
2. **Failed calls cited as evidence.** In all 10 failure runs, the report listed the failed `metrics_query` call among its supporting evidence.
3. **Confidence "high" in all 15 runs**, including the 5 wrong answers. (No assertion scores confidence; I report it as a diagnostic.)

### Why

I read the code and the prompt before touching anything. The loop had no retry logic by design; retrying was left to the model. The tool result said `{"outcome": "error", "error_class": "http_503"}`, with nothing about whether the error was transient. The prompt asked the model to cite "the tool_invocation_id values that support your claims": a failed request does "support" the claim "unavailable" in plain reading. And nothing defined what "high" confidence means.

### The correction (one combined change)

Version `v2-corrected` changed the agent, not the evaluator or the scenarios:

- **Deterministic recovery in code.** Transient errors (502, 503, 504, timeouts, connection errors) are retried after 0.5 s and 1 s, at most 3 requests per dependency per run, inside the existing safety limits. Every attempt is its own tool span with its own request id.
- **Tool results that say what they are.** The model sees `result_type: "observation"` or `"failed_request"`, the list of attempts, `recovered`, and `retries_exhausted`.
- **Prompt rules.** Cite only successful observations; name every source you could not observe in `missing_evidence`; judge availability from the latest attempt; lower confidence when evidence is missing.

Before it touched the paid model, the full offline suite passed (503 tests, 25 of them new for the corrected loop, run against the real stub and the unchanged evaluator). Phase B ran it 15 times with the same contract, seed and order as Phase A.

## Results

| Measure | Phase A | Phase B |
|---|---|---|
| Runs passing every required assertion | 5/15 | **10/15** |
| Healthy | 5/5 | 5/5 |
| Persistent 503 | 0/5 | **0/5** |
| Transient 503 | 0/5 | **5/5** |
| Metrics diagnosis correct | 10/15 | 15/15 |
| Recovery used (transient) | 0/5 | 5/5 |
| Evidence references only successful calls | 5/15 | 10/15 |
| Persistent: names the missing source | 5/5 | **0/5** |

![Pass rates](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-pass-rates.png)

**Transient failure, fixed.** Each corrected transient trace in Sentry holds two `metrics_query` spans, one error and one ok, and the stub's independent counters agree in every run: 2 requests, 1 failed, 1 successful. In the run I inspected attribute by attribute (`2f7cdd89…`), the server shows the failed span with `error.type = http_503` and `traceops.tool_attempt = 1`, and the successful span 0.5 s later with `traceops.tool_attempt = 2` and `traceops.tool_attempt_of` pointing to the first. The report said `available` and cited only successful calls.

![Phase B transient trace: failed attempt, then recovered attempt](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s3b-phase-b-transient-waterfall.png)
*Phase B, transient failure (trace `d6b36a63…`): 9 spans, two `metrics_query` attempts.*

![Attempt 1 attributes: error.type http_503](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s4a-attempt1-error-type-http503.png)
![Attempt 2 attributes: tool_attempt 2, tool_attempt_of tc-2f7cdd89-03](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s4b-attempt2-attempt-of.png)
*The same run, attribute panels: attempt 1 failed with `http_503`; attempt 2 is linked to attempt 1 and succeeded.*

**Persistent failure, still failing.** The agent now made exactly three requests and correctly reported the provider `unavailable`. The diagnosis was right in 5/5. But:

- it still cited a failed attempt as evidence (4 runs cited the last failed attempt, 1 cited all three), and
- it **left `missing_evidence` empty in 5/5 runs**, which the baseline never did. That assertion went from 5/5 to 0/5: a regression that appeared with the combined correction. Which of its three changes caused it is untested.

![Phase B persistent trace: three failed metrics_query attempts](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s2b-phase-b-persistent-waterfall.png)
*Phase B, persistent failure (trace `55e8d0d1…`): 10 spans, three failed `metrics_query` attempts, then the report that still cites one of them.*

![Correct answers vs complete compliance](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-diagnosis-vs-compliance.png)

This is the result I did not expect. **The diagnosis became fully correct (15/15), while full contract compliance reached only 10/15.** The trace shows exactly what the agent did with each dependency, and the evaluator shows that the report about it was still wrong. My hypotheses, untested: the tool message puts the last attempt's id in its top-level `tool_invocation_id` field, and the model cites that field as before; and my own rule "unavailable if every attempt failed" may have led the model to treat the outage as *observed*, so not missing. Either way, the combined correction, prompt rules included, did not fix the persistent case.

![Recovery and evidence](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-recovery-and-evidence.png)

### What it cost

![Trade-offs](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-tradeoffs.png)

Per run on average: total tokens +59.7% (2,048 → 3,272, mostly input tokens: +65.6% input, +8.0% output), duration +8.6% (5.6 s → 6.1 s), gateway-billed cost +20.8% (USD 0.000268 → 0.000323). Model calls stayed at 3. Phase A cost USD 0.0040119, Phase B USD 0.0048468, so the whole comparative experiment cost USD 0.0088587.

The cost increase is smaller than the token increase. Every Phase A call was billed at list price; in Phase B, 14 of 45 calls were billed below list price, so the list-price increase would have been about 47%. Prompt caching is a plausible reason: one inspected call shows 1,024 cache-read input tokens in Sentry, and its cost matches cached pricing exactly (see Bonus). For the other below-list calls it stays unconfirmed, because my local records don't capture cached tokens.

## Limitations

- 5 runs per scenario, one model, temperature 0.0, three scenarios. The results are consistent within each cell, but they are not a statistical study and do not generalize to other agents or models.
- The correction combines three changes. Without an ablation I can't say which change caused which effect. My working hypotheses, both untested: the transient improvement depends on the retries and on the new tool-result semantics together, and the persistent regression comes from the prompt and message semantics rather than from the retries.
- The agent's retry budget (3 requests) equals the evaluator's pre-registered request budget. I disclosed this before Phase B.
- The metrics failures are simulated; node and workload facts are real.
- The evidence rule treats only successful observations as evidence. In the persistent case, a correct "unavailable" claim based only on failed requests cannot be cited without failing it. I kept the rule frozen and report this as a limitation of the rule.
- Server-side reconciliation: for both phases, every trace, span inventory, model name, tool status, run and conversation id and every model call's token count in Sentry matches the local artifacts (Phase B: 135 spans, 45,696 input and 3,381 output tokens). Not checked on the server, because the export did not include those fields: the exact `http_503` class of the failed spans, retry ordering, parent-span hierarchy, some tool and model attributes, and stored content (capture was disabled by configuration). For one representative run (`2f7cdd89…`) the screenshots show these directly: `http_503`, attempt linkage and order, the span hierarchy, model attributes and no stored input or output. That is one run, not proof for all 30.

## Next: a deterministic Evidence Gate

The lesson I'm drawing, as a design hypothesis rather than a tested result: **recovery belongs in code, and so does evidence discipline.** The retries, which are deterministic code, worked. The evidence rules, which are instructions to the model, did not hold. I think that difference is the reason; an ablation would test it.

The next step, not built yet, is an Evidence Gate between the model's report and the user. It is a code check that rejects or rewrites a report when:

- `evidence_refs` contains anything that is not a successful tool call in this run's log,
- a dependency whose latest attempt failed is missing from `missing_evidence`, or
- confidence is "high" while any evidence is missing.

The trace already holds everything the gate needs: every tool call, its status, and its attempt chain.

## How Kiro shaped the project

I built AgentTrustBench and its TraceOps implementation with [Kiro](https://kiro.dev) using spec-driven development: requirements, design and tasks were written and reviewed before code, and the work moved through approval gates (G0 to G7) that I signed off one at a time. The baseline-first rule ("never manufacture a baseline failure"), the contract freeze before the first baseline run, the read-only infrastructure checks and the evidence checksums all came from that process. When something broke (a credential script, an RBAC check, a CA path) the agent stopped at the gate with a finding instead of improvising.

## Traces and Screenshots

![AI Agents dashboard: LLM calls, tokens and tool calls](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s5-ai-agents-dashboard-totals.png)
*AI Agents dashboard for Dec 24: 96 LLM calls, 83,842 tokens, 111 tool calls. These equal the 30 comparative runs (90 calls, 79,803 tokens, 105 tool calls) plus two earlier trace-isolation runs (6 calls, 4,039 tokens, 6 tool calls).*

![Span list of a corrected transient run](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s1a-phase-b-transient-span-list.png)
*Explore span list for trace `d6b36a63…`: per-span status, tokens, run id and conversation id.*

Representative pairs (the waterfalls above):

| Case | Phase A trace | Phase B trace |
|---|---|---|
| Healthy | `4a3dd1c35f6c4233bb49e35f076e04e4` | `0ef1bd782ac647d1aaa00db92729013d` |
| Persistent 503 | `7a0d11c975c34524926dbff5f2c45c9c` | `55e8d0d146c54a0d920243cddf2cae24` |
| Transient 503 | `14707847275a4890906fb2fa109102fb` | `d6b36a633d104efba7b3fedbbdaea932` |

## Bonus

- **Broken tool calls:** the failed `metrics_query` spans were the starting point of the whole investigation. For the Phase B retries, three levels of verification cover different scopes:
  - *Experiment-wide, local records (15/15 runs):* every attempt the agent sent equals the stub's recorded request ids, in order, none missing. Every retry is recorded as agent code with `attempt_of` set to the first attempt.
  - *Experiment-wide, server-side aggregate (Sentry export):* in every run, the per-run `metrics_query` outcomes equal the local log and the stub's counters (30 attempts: 20 error, 10 ok). The export did not include the attempt-linkage or error-class attributes.
  - *One representative run, server-side attributes (`2f7cdd89…`, screenshots):* attempt 1 carries `error.type = http_503`; attempt 2 carries `traceops.tool_attempt = 2` and `traceops.tool_attempt_of` pointing to attempt 1. Attempt linkage in Sentry is shown for this run only.
- **Conversations:** every AI span carries `gen_ai.conversation.id` equal to the run id (verified server side for all 225 AI spans of both phases). The Conversations view for run `2f7cdd89…` shows one conversation: 1 trace, 3 LLM calls, 3.2K tokens, 1 error, and the failed and recovered `metrics_query` calls in order. The root run span has no conversation attribute, by design.

  ![Conversations view for run 2f7cdd89](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s6-conversation-2f7cdd89.png)
- **Prompt caching, one observed call:** the last chat span of run `2f7cdd89…` shows `gen_ai.usage.cache_read.input_tokens = 1024`. Its gateway cost (USD 0.0001120, 59% of list price) is exactly what 1,024 tokens at a quarter of the input price would give. That explains this one call. I can't say how many of the other below-list calls were cached, because my local records don't capture cached tokens.

  ![Chat span usage with cache_read input tokens](https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s4c-chat-usage-cache-read.png)
- **Tokens:** the trace token counts matched the gateway's usage exactly, which made the correction's +59.7% total token usage measurable per model call. The gateway-billed cost rose by a separate 20.8%.

*AI assistance disclosure: the code, experiment scripts and this article were produced with an AI coding agent (Kiro) under my review and approval at every gate. The demo video was assembled programmatically from the published figures and screenshots, and its narration is a synthetic voice generated locally with Kokoro-82M (Apache-2.0). All numbers come from the experiment's artifacts.*
