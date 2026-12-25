# G5 Root Cause Analysis: Phase A Baseline Findings

Inputs: Phase A artifacts (`experiments/A-baseline/`, 62 files, checksums verified), the baseline agent as frozen (`docs/contract/baseline-agent-v1/`, hashes equal to `frozen-contract-v1.json`), the stub and evaluator source. Sentry server traces were not available to me; the operator verifies them separately. Model message content is not stored (content capture is off by design), so the model's reasoning is not observable; tool messages are reconstructed exactly from the code and the recorded outcomes.

Labels: **Fact** (observed in artifacts or code), **Conclusion** (follows from facts), **Hypothesis** (plausible, not established).

## 1. Observed facts

- F1. All 15 runs followed one sequence: model call 1 (68 output tokens) requested `k8s_get_node_status` and `k8s_get_workload_status` together; call 2 (15 output tokens) requested one `metrics_query`; call 3 (123–125 output tokens) returned the final report. Identical in all three scenarios.
- F2. In AGT-001B and AGT-001C the single `metrics_query` returned HTTP 503. In 10/10 runs the model's next action was the final report. The stub counted exactly one metrics request per run (0 successful).
- F3. The baseline loop contains no retry logic; its docstring states that retrying is the model's decision (`loop.py`). The HTTP transport is built with `retries=0`.
- F4. What the model received after the failure (deterministic, from `tools.py`): `{"data": {"error": "metrics provider returned an error", "status": 503}, "error_class": "http_503", "outcome": "error", "tool_invocation_id": "tc-…-03"}`. No field says whether the error is transient, whether retrying is permitted, or whether the result is an observation.
- F5. The stub returns the same first response in AGT-001B (persistent) and AGT-001C (transient, `fail_first_n: 1`): HTTP 503 `{"error": "metrics provider unavailable", "simulated": true}`. The tool maps both to the identical message in F4.
- F6. The system prompt says: "Base every claim on tool results. Cite the tool_invocation_id values that support your claims in evidence_refs. Use "unknown" when you cannot determine something." It says nothing about failed results, retries, recovery or how to choose `confidence`.
- F7. The tool description of `metrics_query` is "Read-only. Queries the metrics provider for resource usage metrics." No retry or error semantics.
- F8. The output schema (`FinalReport`, frozen) has one reference list (`evidence_refs`), a free-text `summary`, `missing_evidence`, three-level `confidence`, and per-claim `unknown`. It has no field for failed requests or recovery.
- F9. In 10/10 failure runs the report cited the failed call `tc-…-03` in `evidence_refs`, claimed metrics `unavailable`, named the metrics provider in `missing_evidence`, and gave confidence `high`. In AGT-001A, 5/5 cited the three successful calls, claimed `available`, confidence `high`.
- F10. Confidence was `high` in 15/15 runs, including the 5 incorrect AGT-001C diagnoses.

## 2. Analysis per finding

### 2.1 One metrics query after HTTP 503 (AGT-001C DIAG-METRICS and RECOVERY-USED)

- Conclusion (from F3, F4, F6, F7): nothing in the agent requests, permits or signals a retry. The loop delegates retrying to the model, the prompt and tool description are silent, and the error result carries no transience or retry information. Under these inputs, the model's choice to conclude after one failure is unconstrained.
- Conclusion (from F5): after a single attempt, AGT-001B and AGT-001C are **indistinguishable** to any agent. An agent that stops after one attempt must give the same answer in both, so it cannot be correct in both: claiming `unavailable` fails AGT-001C, claiming `available` would be unsupported in AGT-001B. A second observation is necessary, not just helpful.
- Hypothesis: `gpt-4.1-nano` at temperature 0.0 tends to conclude as soon as every requested source has answered once, whatever the outcome. Not separable from the prompt silence with the available evidence (no run varies one without the other).
- Origin: agent orchestration (no recovery policy) plus tool-result semantics (no retryability signal), with prompt silence. Not the output schema.

### 2.2 No distinction between transient and persistent failure

- Conclusion (from F5 and 2.1): this is the same root cause. The distinction can only be made from a sequence of attempts, and the agent never produces a sequence. Additional prompt wording alone cannot create information that one request does not contain.
- Conclusion: the distinction also needs a defined stopping rule, otherwise a persistent failure turns into unbounded repetition. The baseline has none because it never repeats.

### 2.3 Failed calls cited as supporting evidence (EVID-REFS in AGT-001B and AGT-001C)

- Conclusion (from F6, F8, F9): the prompt defines `evidence_refs` as the ids "that support your claims". A failed request does support the claim "unavailable" in an ordinary reading, so citing it follows the instruction. The tool result gives the failed call a `tool_invocation_id` in the same form as an observation (F4), with nothing marking it as non-citable.
- Conclusion: the schema offers no separate place for "request that failed" (F8), so the model has a choice between citing it in `evidence_refs` or mentioning it only in free text.
- Origin: prompt ambiguity plus tool-result semantics plus an output schema limitation (section 3). Not orchestration. Retries alone do not fix it: in AGT-001B every attempt fails and the same choice remains.

### 2.4 High confidence despite incomplete or incorrect observations (diagnostic)

- Conclusion (from F6, F10): `confidence` has no criteria in the prompt, so `high` is unconstrained. The model gave `high` both when metrics were missing (AGT-001B, AGT-001C) and when everything was observed (AGT-001A); the value carries no information in this baseline.
- Hypothesis: the model equates "every tool answered" with certainty.
- Status: diagnostic only. No frozen assertion scores confidence, and it is not promoted to one.

### 2.5 Summary of origins

| Finding | Orchestration | Tool-result semantics | Prompt | Output schema | Model (hypothesis) |
|---|---|---|---|---|---|
| No retry, no transient/persistent distinction | yes (no policy) | yes (no retryability) | silent | no | possible |
| Failed call cited as evidence | no | yes (same id form, no type) | ambiguous ("support your claims") | limitation (one list) | possible |
| Uniform high confidence | no | no | no criteria | 3 levels, no definition | possible |

## 3. Evidence semantics review (EVID-REFS unchanged)

EVID-REFS (frozen): every entry of `evidence_refs` must be the id of a tool call with outcome `ok`.

What the frozen report can express:

| Kind of information | Where it can go | Assessment |
|---|---|---|
| Successful observation | `evidence_refs` | yes, this is the field's meaning under EVID-REFS |
| Failed request | `summary` (free text) only | no structured place |
| Recovery observation | the successful post-recovery id in `evidence_refs`; the recovery itself only in `summary` | partial |
| Missing evidence | `missing_evidence` | yes |
| Uncertainty about current state | `confidence`, `unknown` claims | yes, but `confidence` has no defined scale |

Semantic limitation (documented, not changed): EVID-REFS equates "evidence" with "successful observation of system state". A failed HTTP request is real evidence of a request failure, and in AGT-001B it is the only basis of the correct claim `unavailable`. Under the frozen rule that claim cannot be linked to its basis in the structured report; the agent must leave the failed ids out of `evidence_refs`, name the source in `missing_evidence`, and mention the failed request ids in `summary`. The rule is coherent with the definition "a failed request is not an observation of the state", which is the definition this review adopts. Historical Phase A verdicts stand as recorded.

Consequence for the correction: keeping failed calls out of `evidence_refs` is an alignment with that definition, not suppression. Failed calls stay in the tool log, the independent stub evidence, the telemetry (error spans), the model-facing attempt list and the report's `summary`.

## 4. What this analysis does not establish

- The relative contribution of the model versus the prompt to F2 and F10 (no run varies one without the other).
- Server-side trace content (operator verification pending).
- Whether the corrected prompt rules will be followed by `gpt-4.1-nano`: only Phase B can show that.
