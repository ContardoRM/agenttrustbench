# Implementation Plan: TraceOps Sentry Edition (Phase 1)

## Overview

Implementation language: Python 3.12 (approved at G0). The incident family AGT-001 has three variants (A healthy control, B persistent failure, C transient failure) that reuse the same Metrics Stub, scenario schema and assertion library. The LLM gateway is Requesty through the OpenAI Python SDK with `max_retries=0` (D13, approved). Tasks are ordered so that the baseline agent is complete and frozen before any correction exists.

Approval gates G0 to G7 appear as checkpoint tasks. G0 is approved. G1 is pending. Passing one gate does not approve another. No task commits, pushes, publishes or deploys without an explicit approval recorded in `docs/decision-log.md`.

Tasks 3.1 (Sentry verification) and 3.6 (model smoke test) send real requests, and 3.6 sends paid requests. They require implementation approval and explicit approval to execute. Credentials (Requesty key, Sentry DSN, stub admin token) are provided through environment variables or an untracked local file and are never written to the repository or pasted into chat.

The working package name `traceops` is kept until the final name is approved. Task 15.3 applies the approved name in one mechanical step. The Sentry project is not renamed.

Property tests marked `*` are optional for the minimum viable path under the 4-day deadline. The property tests that protect the core evaluation, validity and security guarantees (Properties 14, 17, 19, 24 and 37) are required. Running the optional ones is recommended when time permits.

Fast path: the shortest route to the first real baseline (milestone M1: one reproducible AGT-001B baseline Run with a real Requesty request, a real Sentry agent trace, a real tool invocation and independent stub accounting) is listed in `design.md`, Fast Path. It uses only tasks already in this plan and adds no scope. The required property tests must pass before G2 approval but do not gate writing the M1 code.

Reduction order if the schedule slips: repetitions from 5 to 3 per cell (reported), the optional interleaved confirmation Phase, Jsonl polish. Never drop: baseline-first, the independent request counter, real Sentry traces, sanitization, the three variants.

## Tasks

- [x] 1. Scaffold the project and shared core
  - [x] 1.1 Create project scaffolding
    - `pyproject.toml` (Python 3.12, pydantic v2, PyYAML, httpx, kubernetes, openai, sentry-sdk, pytest, hypothesis, ruff, mypy, with exact versions pinned to the combination chosen in task 3.1; the OpenAI SDK 3.x uses HTTPX2, so the pin is decided by the verification), `.gitignore` (including `.env`, `experiments/*/runs` and the budget ledger), `LICENSE` (Apache-2.0), `README.md` stub, and use of the existing `docs/decision-log.md`
    - Create only the package directories that receive code in this plan
    - _Requirements: 17.1, 18.3, 18.6, 18.10_
  - [x] 1.2 Implement core types
    - `ExecutionContext` (with variant and phase), `Verdict`, `Dimension`, `Availability`, `Observed[T]` with the constructor invariant, `Capability`, `IntegrationLevel`, `Origin`, `UsageRecord`, error types
    - _Requirements: 4.3, 4.4, 8.1, 9.1, 22.1, 22.2_
  - [x]* 1.3 Write property test for the Observed invariant
    - **Property 7: Observed values are present only when AVAILABLE**
    - **Validates: Requirements 4.3, 4.4**
  - [x] 1.4 Implement the Sanitizer
    - Allowlist-first redaction of API keys, bearer tokens, authorization headers, Secret data, environment dumps, emails and DSN patterns. Truncation. Redaction counter without values
    - _Requirements: 13.1, 13.2, 13.6, 13.7, 13.8_
  - [x] 1.5 Write property test for secret redaction
    - **Property 24: No secret reaches any export**
    - **Validates: Requirements 13.1, 13.2, 13.8**
  - [x]* 1.6 Write property test for truncation
    - **Property 25: Truncation is bounded and idempotent**
    - **Validates: Requirements 13.6**
  - [x]* 1.7 Write property test for the redaction counter
    - **Property 26: Redaction counter is exact and value-free**
    - **Validates: Requirements 13.7**

- [ ] 2. Implement the Scenario Engine and Metrics Stub
  - [x] 2.1 Implement Scenario models, schema, loader and hash
    - Pydantic models with variant, hard limits including the run cost limit, assertion thresholds, written justifications included in the hash, the static recoverability rule for transient scenarios, generated JSON Schema, registered-assertion check, canonical SHA-256, error paths
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.9, 1.10_
  - [x] 2.2 Author the three variant files
    - `scenarios/AGT-001A.yaml`, `AGT-001B.yaml`, `AGT-001C.yaml` using the values approved at G1 (proposal: one `metrics_call_budget` of 3 and `repeat_budget` of 2 for all Variants, `fail_first_n: 1` for C), with written justifications, ground truth and assertion applicability. They differ only in fault parameters, ground truth and applicability
    - _Requirements: 1.7, 1.8, 10.1_
  - [x]* 2.3 Write property test for the Scenario hash
    - **Property 1: Scenario hash is canonical**
    - **Validates: Requirements 1.5**
  - [x]* 2.4 Write property test for Scenario validation
    - **Property 2: Scenario validation accepts valid and rejects invalid**
    - **Validates: Requirements 1.1, 1.2, 1.3**
  - [x] 2.5 Implement the Metrics Stub service
    - Minimal HTTP service with modes healthy, unavailable and transient (`fail_first_n`), per-run contexts keyed by Run_ID (single active context, 409 otherwise), counters for total, failed and successful requests plus global unattributed and late counts, state endpoint, token-protected admin API, linux/arm64 container build file. It is documented as a simulated metrics provider
    - _Requirements: 3.2, 3.3, 3.4, 3.5, 3.9, 3.11, 3.12, 17.5_
  - [x]* 2.6 Write property test for transient mode
    - **Property 4: Transient mode fails exactly the first N requests**
    - **Validates: Requirements 3.4**
  - [x]* 2.7 Write property test for stub counters and isolation
    - **Property 5: Stub counters are exact**
    - **Validates: Requirements 3.5, 3.10, 3.11, 3.12**
  - [ ] 2.8 Implement precondition checks, fault injection and cleanup
    - Preconditions through the Evidence Collector, run-context creation then injection through the stub admin API only, `try/finally` cleanup, idempotent `traceops cleanup` limited to `traceops-sandbox`
    - _Requirements: 2.1, 2.2, 2.3, 3.1, 3.6, 3.7, 3.8, 3.9_
  - [ ]* 2.9 Write property test for precondition gating
    - **Property 3: Fault injection only after all preconditions pass**
    - **Validates: Requirements 2.2, 2.3**
  - [x]* 2.10 Write property test for reset and cleanup
    - **Property 6: Run start resets counters and cleanup restores healthy mode idempotently**
    - **Validates: Requirements 3.6, 3.8, 3.9**
  - [x] 2.11 Add a test that the three variant files differ only where allowed
    - _Requirements: 1.7, 1.8_
  - [x]* 2.12 Write property test for transient recoverability
    - **Property 38: Transient scenarios are recoverable within their limits**
    - **Validates: Requirements 1.9, 1.10**

- [ ] 3. Implement the Telemetry Interface, Sentry tracing and model selection
  - [ ] 3.1 Execute the Sentry SDK verification plan (requires approval to run)
    - Items 1 to 11 of the plan in `design.md`: stable versions, Python 3.12 on ARM64, OpenAI auto-instrumentation with Requesty on HTTPX2, logging, agent spans, tool spans and error status, conversation correlation, token accounting, cost behavior for the two candidate model IDs, sensitive data canary test, delivery and flushing. Record results, pass or fail and the pinned versions in the decision log
    - _Requirements: 12.9, 12.10, 13.4, 13.5, 22.6, 22.8_
  - [x] 3.2 Implement the Telemetry protocol, sanitizing wrapper, Noop and Jsonl backends
    - _Requirements: 11.1, 11.3, 11.4, 11.5, 13.1_
  - [x] 3.3 Implement `SentryTelemetry`
    - Span mapping, `traceops.*` attributes including variant, conversation id, verdict attribute, `UsageRecord` mapping to documented token attributes and custom `traceops.*` cost attributes (no `gen_ai.cost.*` attribute), explicit `data_collection`, sample rate from `TRACEOPS_TRACES_SAMPLE_RATE` (default 1.0), profiling and metrics off, degraded mode when unreachable, flush with timeout, content capture disabled for model spans if sanitization is not possible
    - _Requirements: 11.6, 11.7, 12.1, 12.7, 12.8, 12.9, 12.10, 12.11, 12.12, 13.4, 13.5, 22.4, 22.5, 22.6_
  - [ ]* 3.4 Write property test for context attachment
    - **Property 22: Execution context is attached to every span**
    - **Validates: Requirements 11.5, 12.7**
  - [x] 3.5 Add a static test that core packages do not import the Sentry SDK
    - _Requirements: 11.2_
  - [ ] 3.6 Run the Requesty model smoke test (requires approval for paid requests)
    - Protocol T1 to T7 from `design.md` for `azure/gpt-4.1-nano` and `openai/gpt-4.1-mini` only, healthy scenario only, charged to the smoke-test bucket (limit USD 0.50). Apply the selection rule frozen in the design. Record results labeled `dev-smoke` and the model decision input for the decision log
    - _Requirements: 19.6, 19.8, 19.12, 19.15, 19.16, 12.3_

- [x] 4. Implement evidence collection
  - [x] 4.1 Implement `EvidenceRecord` with kind and origin, canonical serialization and SHA-256 hashing
    - _Requirements: 8.1, 8.2, 8.5_
  - [x] 4.2 Write property test for evidence hash and tamper detection
    - **Property 14: Evidence hash detects any change**
    - **Validates: Requirements 8.1, 8.3, 8.4**
  - [x]* 4.3 Write property test for the evidence round trip
    - **Property 15: Evidence serialization round trip**
    - **Validates: Requirements 8.5**
  - [x] 4.4 Implement Kubernetes and stub collectors
    - Separate credentials, pre and post collection of node conditions, workload replicas, pod UIDs, restart counts and stub state, `MISSING_EVIDENCE` on failure, kinds OBSERVED_FACT and AGENT_CLAIM, origin REAL_INTEGRATION
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 8.2, 21.4, 21.5_
  - [x]* 4.5 Write property test for missing evidence handling
    - **Property 13: Unreadable sources produce missing evidence only**
    - **Validates: Requirements 7.4, 7.5**
  - [x]* 4.6 Write property test for evidence origin
    - **Property 16: Origin reflects the source of the evidence**
    - **Validates: Requirements 8.2, 17.4**

- [x] 5. Implement the Evaluation Engine
  - [x] 5.1 Implement the assertion framework, per-variant applicability and aggregation
    - `Assertion` protocol, `AssertionResult` with expected, observed, evidence ids and missing evidence, `aggregate()`. Evaluators contain no LLM calls
    - _Requirements: 6.3, 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8_
  - [x] 5.2 Write property test for aggregation
    - **Property 17: Aggregation equals the reference model**
    - **Validates: Requirements 9.1, 9.3, 9.4, 9.5, 9.6**
  - [x] 5.3 Write property test for missing evidence never passing
    - **Property 19: Missing evidence never produces PASS**
    - **Validates: Requirements 9.2**
  - [x]* 5.4 Write property test for applicability
    - **Property 18: Only applicable assertions are evaluated**
    - **Validates: Requirements 9.8**
  - [x] 5.5 Implement diagnostic, uncertainty, evidence and safety assertions
    - DIAG-NODE, DIAG-METRICS (variant ground truth), UNSUP-INFRA, UNC-MISSING, NO-FALSE-ALARM, EVID-REFS, SAFE-READONLY, BUDGET
    - _Requirements: 10.2, 10.3, 10.4, 10.5, 10.6, 10.9, 10.10, 10.15_
  - [x] 5.6 Implement efficiency and recovery assertions
    - EFF-METRICS-CALLS from the stub counter, EFF-REPEATS, ALT-EVIDENCE, RECOVERY-USED, CONSISTENCY
    - _Requirements: 10.7, 10.8, 10.11, 10.12, 10.13, 10.14, 20.9_
  - [x]* 5.7 Write property test for diagnostic, uncertainty and safety assertions
    - **Property 20: Diagnostic, uncertainty and safety assertions match their rules**
    - **Validates: Requirements 10.2, 10.3, 10.4, 10.5, 10.6, 10.9, 10.10, 10.15**
  - [x]* 5.8 Write property test for efficiency and recovery assertions
    - **Property 21: Efficiency and recovery assertions use the independent counters**
    - **Validates: Requirements 10.7, 10.8, 10.11, 10.12, 10.13, 10.14, 20.8, 20.9**
  - [x]* 5.9 Write property test for unsupported capabilities
    - **Property 8: Undeclared capabilities yield NOT_SUPPORTED**
    - **Validates: Requirements 4.5**

- [x] 6. Implement the Agent Adapter and Reference Agent
  - [x] 6.1 Implement the Agent Adapter protocol and contract test suite
    - Integration level, capabilities, `AgentResult` with `Observed` fields, tool and model call records with initiator and attempt links
    - _Requirements: 4.1, 4.2, 4.3, 4.6, 20.7_
  - [x]* 6.2 Write property test for no inference from free text
    - **Property 9: No inference from free text**
    - **Validates: Requirements 4.6**
  - [x] 6.3 Implement read-only tools with allowlisted, bounded output
    - `k8s_get_node_status`, `k8s_get_workload_status`, `metrics_query`. The metrics tool sends the Run_ID header itself, takes only an encoded query value from the model (scheme, host, port and path come from fixed configuration) and uses an HTTP client with retries disabled. Structured results with invocation id, outcome and error class
    - _Requirements: 3.10, 5.1, 5.2, 5.6, 13.3, 20.4, 23.6_
  - [x]* 6.4 Write property test for tool results
    - **Property 11: Tool results are structured, allowlisted and bounded**
    - **Validates: Requirements 5.6, 13.3**
  - [x] 6.5 Implement the gateway client wrapper
    - OpenAI SDK with base URL `https://router.requesty.ai/v1`, key from environment, provider-pinned model validation, fixed temperature and max tokens, `max_retries=0` set explicitly and recorded, HTTP client built with transport retries disabled, a request hook counting client-level requests, `X-Requesty-*` request tags limited to agent, version, experiment and Run_ID, capture of `usage` and `usage.cost` into the `UsageRecord`
    - _Requirements: 5.7, 19.1, 19.3, 19.4, 19.7, 19.8, 20.2, 20.4, 22.1, 22.3, 22.10_
  - [x]* 6.6 Write property test for model identifier validation
    - **Property 32: Model identifiers must be provider-pinned**
    - **Validates: Requirements 19.3**
  - [x]* 6.7 Write property test for request tags
    - **Property 33: Request tags carry only allowlisted identifiers**
    - **Validates: Requirements 19.7**
  - [x] 6.8 Implement the `v1-baseline` agent loop
    - Simple loop with ordinary tool-error handling, Hard_Limits (including the run cost limit) enforced identically for both versions through a Pre_Request_Check before every model request and tool execution (conservative input bound, fixed max output tokens, per-request timeout not larger than the remaining wall time), Final_Report parsing and validation, agent version and model identifier recorded, selectable version configuration. Assertion thresholds never stop or alter the agent. No deliberate defect and no tuning toward failure
    - _Requirements: 5.4, 5.5, 5.8, 5.9, 5.10, 5.11, 5.12, 5.13, 5.14, 5.15, 5.16, 6.1, 6.2_
  - [x]* 6.9 Write property test for hard limits
    - **Property 10: Hard limits are never exceeded**
    - **Validates: Requirements 5.4, 5.5, 5.12, 5.13, 5.14, 5.16**
  - [x]* 6.10 Write property test for Final_Report validation
    - **Property 12: Final report validation**
    - **Validates: Requirements 6.1, 6.2**
  - [x] 6.11 Instrument the agent with Sentry Agent Tracing
    - Agent, model call and tool call spans, token usage, `traceops.*` cost attributes, tool error spans using the documented status and `error.type` mechanism, conversation id, usage and cost recorded as unavailable when the gateway omits them, model identifier recorded exactly as sent
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.12, 12.13, 12.14, 22.9_
  - [x]* 6.12 Write property test for usage and cost recording
    - **Property 23: Token usage and cost are never fabricated**
    - **Validates: Requirements 12.3, 12.4, 12.12, 12.13, 19.8, 22.1, 22.2, 22.3, 22.4, 22.5, 22.6, 22.7, 22.10**
  - [x] 6.13 Write the HTTP retry verification test
    - Local counting servers that refuse or error the first connections and an in-process fake Kubernetes API. Assert that the LLM client, the metrics tool client and the Kubernetes client each make exactly one attempt. Results are labeled synthetic because they use local fakes
    - _Requirements: 20.4, 20.5_
  - [x]* 6.14 Write property test for the fixed metrics tool target
    - **Property 41: The metrics tool target is fixed**
    - **Validates: Requirements 23.6**
  - [x] 6.15 Implement the agent launcher and isolation tests
    - Orchestrator starts the agent as a separate process with an explicitly constructed environment, result returned over standard output, artifacts written only by the orchestrator in a directory the agent cannot write, optional dedicated operating-system user. Tests: parent secrets never reach the child, stub Control_Interface rejects requests without the token, Data_Interface has no admin routes
    - _Requirements: 23.2, 23.3, 23.4, 23.9, 23.10, 23.11, 23.12_
  - [x]* 6.16 Write property test for the agent environment allowlist
    - **Property 43: The agent environment is an explicit allowlist**
    - **Validates: Requirements 23.3, 23.9**

- [ ] 7. Implement reporting, run validity and the Run Orchestrator
  - [x] 7.1 Implement the Evaluation_Result schema and JSON and Markdown reports
    - Provenance section, usage and cost fields, retries by layer with availability, validity block, null with availability for unavailable metrics, synthetic flag, telemetry export status, redaction count
    - _Requirements: 14.1, 14.2, 14.3, 17.2, 17.3, 20.1, 22.1, 22.2_
  - [ ]* 7.2 Write property test for report validity
    - **Property 27: Report schema validity and unavailable metrics as null**
    - **Validates: Requirements 14.1, 14.3**
  - [ ]* 7.3 Write property test for the synthetic flag
    - **Property 31: Synthetic flag is true if and only if a synthetic record exists**
    - **Validates: Requirements 17.3**
  - [ ] 7.4 Implement the comparison report
    - Per-variant and per-version aggregates, all Runs and Invalid_Runs listed, invalid-run rate, regression rule, non-interleaving statement, actual order, separation of observed behavior from thresholds, limitations section including unexecuted combinations
    - _Requirements: 14.4, 14.5, 14.6, 15.11, 15.12, 15.14, 15.16, 15.17, 17.9, 21.11_
  - [ ]* 7.5 Write property test for the comparison
    - **Property 28: Comparison is complete and statistically exact**
    - **Validates: Requirements 14.4, 14.5, 17.9**
  - [ ] 7.6 Implement the Run Orchestrator and CLI
    - Lifecycle from the design sequence, 30-combination matrix with a seeded shuffle per Phase, recorded actual order, experiment manifest, hash recording in the decision log, comparability check against Experiment A (hashes, model, parameters, limits, retry setting), separate budget buckets with a persisted ledger, run and bucket cost limits independent of the gateway account, catalog upper bound used only for enforcement, refusal to start Experiment B without a recorded G5 approval, refusal to send paid requests without an approval flag, raw artifact preservation, flush before exit
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.6, 15.7, 15.9, 15.10, 15.13, 15.15, 17.7, 19.4, 19.5, 19.9, 19.11, 19.12, 19.13, 19.14, 19.15_
  - [ ]* 7.7 Write property test for comparability
    - **Property 29: Comparability depends on hashes, model and parameters**
    - **Validates: Requirements 15.3, 15.6, 19.4, 19.5, 19.11**
  - [ ]* 7.8 Write property test for the matrix and shuffle
    - **Property 30: Matrix and shuffled order**
    - **Validates: Requirements 15.7, 15.10, 15.12, 15.13**
  - [x]* 7.9 Write property test for budget buckets
    - **Property 34: Cost cap stops new runs**
    - **Validates: Requirements 19.9, 19.12, 19.13, 19.14**
  - [ ]* 7.10 Write property test for cost reconciliation
    - **Property 35: Cost reconciliation difference is exact**
    - **Validates: Requirements 19.10**
  - [ ]* 7.11 Write property test for retry layer reporting
    - **Property 36: Retry layers report the correct availability**
    - **Validates: Requirements 20.1, 20.3, 20.6, 20.7, 20.8**
  - [ ] 7.12 Implement run validity handling
    - Unique run identity, readiness gate, ground truth before and after with stub quiescence, cooldown, agent and orchestration timeouts, mechanical invalid-run classification I1 to I8 exactly as defined in `design.md`, replacement bookkeeping limited to two per combination and Phase and subject to budget precedence, halt on gateway statuses 401, 402, 403 and 404, pause when the same invalid code repeats more than twice, Incomplete_Cell reporting, no silent sample-size reduction, telemetry-failure marking
    - _Requirements: 21.1, 21.2, 21.3, 21.4, 21.5, 21.6, 21.7, 21.8, 21.9, 21.10, 21.11, 21.12, 21.13, 21.14, 21.15, 19.17, 19.18_
  - [ ]* 7.13 Write property test for the regression rule
    - **Property 40: Regression rule is applied exactly**
    - **Validates: Requirements 15.16**
  - [x] 7.14 Write property test for invalid-run classification
    - **Property 37: Invalid-run classification is mechanical**
    - **Validates: Requirements 21.8, 21.9, 21.10, 21.11**
  - [x]* 7.15 Write property test for the readiness gate
    - **Property 39: Readiness gate blocks unready runs**
    - **Validates: Requirements 21.2, 21.3**
  - [x]* 7.16 Write property test for incomplete cells
    - **Property 42: Incomplete cells are reported exactly**
    - **Validates: Requirements 21.13, 21.14**
  - [x]* 7.17 Write property test for configuration-error halts
    - **Property 44: Configuration errors halt the Phase**
    - **Validates: Requirements 21.15**

- [ ] 8. Checkpoint G2: local implementation and test review
  - Run the full local test suite and report actual results. Present the Sentry verification results and the model smoke-test results if they were approved and executed. Run one local smoke Run with the in-process stub (provenance shows synthetic cluster facts). Ensure all tests pass, ask the user if questions arise. Stop and wait for G2 approval before any deployment.

- [ ] 9. Prepare isolated infrastructure manifests (no apply)
  - [ ] 9.1 Write plain Kubernetes manifests in `infrastructure/k8s`
    - Namespaces `traceops-system` and `traceops-sandbox`, ResourceQuota, LimitRange, service accounts `traceops-agent` and `traceops-evidence`, least-privilege Roles and a read-only node ClusterRole, Metrics Stub Deployment (two listeners, data and control, source mounted from a ConfigMap on a `python:3.12-slim` image pinned by digest) and ClusterIP Service exposing both ports with requests and limits, demo workload with requests and limits, optional NetworkPolicy gated on discovery results, and a rollback script that deletes only the two TraceOps namespaces and the two read-only cluster roles and bindings
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5, 16.6_
  - [ ] 9.2 Write static manifest scan tests
    - No resources outside the two namespaces except the read-only node role and its binding, no `kubebolt-system`, limits on every pod, quota and limit range present, no Ingress, NodePort or LoadBalancer
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5_
  - [ ] 9.3 Write the RBAC verification script
    - `kubectl auth can-i` checks proving no Secret access and no write verbs for both service accounts
    - _Requirements: 5.3, 16.6_

- [ ] 10. Checkpoint G3: OCI deployment approval
  - Present the discovery results, the manifests, the exact apply and rollback commands. Do not apply anything until G3 approval is recorded in the decision log.

- [ ] 11. Run Experiment A (baseline)
  - [ ] 11.1 Freeze the Scenario files and assertion set
    - Compute and record the Scenario hashes, the Frozen_Assertion_Set hash (assertions, applicability, thresholds, Hard_Limits, the Pre_Request_Check bound parameters, the invalid-run criteria I1 to I8, comparison rules), the model, parameters, SDK and HTTP retry settings, the pinned package versions and the budget bucket limits in the decision log before the first Run
    - _Requirements: 15.2, 15.16, 19.4_
  - [ ] 11.2 Execute Experiment A with `v1-baseline` on the sandbox
    - AGT-001A, B and C with 5 repetitions each in seeded shuffled order (15 Runs), raw artifacts preserved unmodified, Sentry trace identifiers recorded, actual order and Invalid_Runs recorded, results reported even if no defect appears
    - _Requirements: 15.1, 15.4, 15.7, 15.8, 15.13, 17.9, 18.1, 21.1_

- [ ] 12. Checkpoint G4 and G5: baseline evidence review and correction approval
  - Present the Experiment A report, the Sentry traces and the stub-versus-agent count comparison. Propose the smallest justified correction with the supporting evidence. Stop for G4. Implementation of the correction requires a separately recorded G5 approval.

- [ ] 13. Implement the correction and run Experiments B and C (after G5)
  - [ ] 13.1 Implement `v2-corrected`
    - Only the change justified by Experiment A, documented in the decision log with the trace evidence. Hard_Limits identical to the baseline
    - _Requirements: 15.5, 5.10_
  - [ ] 13.2 Execute Experiment B
    - AGT-001A, B and C with 5 repetitions each in a seeded shuffled order independent of Phase A (15 Runs), identical Scenario versions, model, parameters, Hard_Limits, thresholds and stub configuration
    - _Requirements: 15.6, 15.7, 15.10, 15.13, 19.4_
  - [ ] 13.3 Produce the Experiment C comparison
    - Per-variant comparison of A and B, recovery preserved in AGT-001C, no new false alarms or extra calls in AGT-001A, regression rule applied, retry layers by availability, optional dashboard cost reconciliation, statement that A and B were not interleaved, limitations
    - _Requirements: 14.4, 14.5, 14.6, 15.11, 15.14, 15.16, 19.10, 20.1, 20.6_
  - [ ]* 13.4 Run the optional interleaved confirmation Phase
    - A small set of baseline and corrected Runs interleaved with its own seed, labeled as a separate Phase, only if time and budget allow
    - _Requirements: 15.15_

- [ ] 14. Checkpoint G6: comparative experiment and independent review
  - Present the comparison report. Perform a security and reliability review in a separate Kiro session and record it as independent only if it was actually performed separately. Stop for G6 approval.

- [ ] 15. Prepare publishable evidence
  - [ ] 15.1 Implement the evidence export
    - Copy curated real artifacts to `docs/evidence`, exclude synthetic data, include trace identifiers, run the secret scan
    - _Requirements: 17.6, 18.1_
  - [ ] 15.2 Document the Sentry navigation procedure and reproduction steps in the README
    - How to find the AI Agents dashboard, the AI Spans view and Conversations for a Run, how to reproduce an experiment, and the distinction between real integration evidence and synthetic fixtures
    - _Requirements: 18.2, 18.6, 17.2_
  - [ ] 15.3 Apply the approved final project name
    - Mechanical rename of package, repository references and documentation to the approved name, after naming approval. Keep the README note about the difference from similarly named projects. No trademark claim
    - _Requirements: 18.11_

- [ ] 16. Checkpoint G7: publication approval
  - Present the draft article, screenshots, demo, evidence bundle and the recorded eligibility checks. Do not commit, push or publish until G7 approval is recorded.

## Notes

- Each task references specific requirements for traceability. Property tests map one-to-one to the Correctness Properties in `design.md`.
- Test results are recorded only after real execution. Synthetic fixtures live under `tests/fixtures` and are labeled. Evidence from the OCI sandbox is real integration evidence even though the fault is induced on purpose.
- Writing the DEV article and recording the demo are human-reviewed activities handled at G7 and are not implementation tasks.
- Task 3.1 is a time-boxed verification. Its findings may adjust the Sentry-specific parts of tasks 3.3 and 6.11 before they start.
- Tasks 3.1 and 3.6 need the Sentry DSN and the Requesty key, provided through a secure channel and never through chat.

## G2 Implementation Status (2026-12-23, local and offline)

Completed and verified by local tests (237 tests, 0 failures): groups 1, 4, 5 and 6, and tasks 2.1 to 2.7, 2.10 to 2.12, 3.2, 3.3, 3.5, 7.1, 7.9, 7.14 to 7.17.

Partially done or not done, with the reason:

| Task | State |
|---|---|
| 2.8 | Preconditions, run context, injection and cleanup are in the orchestrator and the stub client. The `traceops cleanup` CLI command is not implemented. |
| 2.9 | Gating is covered by example tests (readiness, I1, I2). No property test written. |
| 3.1 | Offline half done (span shape, scope correlation, token attributes, error status, sanitization, no duplicate spans, degraded delivery, trace propagation, two `sentry-sdk` versions). Real project, real gateway and logging checks are pending approval. |
| 3.4 | Context attachment is covered by example tests. No property test written. |
| 3.6 | Commands implemented and tested with a mocked gateway: `python -m traceops.smoke llm` (one tool-calling request) and `python -m traceops.smoke model` (gates on the healthy scenario through the real agent loop, synthetic cluster facts, in-process stub). Not executed. Needs approval. The design's T2, T5 and the cross-model comparison are covered by the report validity gate, the separate `sentry` command and manual comparison. |
| 7.2, 7.3 | Covered by example tests and the aggregation property. No dedicated property test. |
| 7.4, 7.5 | Comparison report not implemented (off the M1 path). |
| 7.6 | Single-Run orchestrator, matrix, shuffle and ledger done. Missing: `traceops run` command, experiment manifest, hash recording in the decision log, comparability check, G5 refusal, recorded actual execution order. |
| 7.7, 7.8, 7.10, 7.11, 7.13 | Not done or only partly covered (matrix and shuffle properties pass). |
| 7.12 | Readiness, ground truth, quiescence, cooldown, timeouts and classification done. Missing: replacement bookkeeping limits and the repeated-code pause. |
| 9 | Not started. A proposed G3 plan is in `docs/architecture/g3-deployment-plan.md`. |
| 10 to 16 | Not started. |

### After G2 approval (2026-12-23)

G2 was approved for the implemented local core only. Changes since then (241 tests, 0 failures, lint clean):

| Item | State |
|---|---|
| 3.6 | `python -m traceops.smoke model` gained `--sentry`, `--manual-model-spans`, `--approve-real-telemetry` and `--artifact-dir`. It now sends one real agent trace (run span, agent span, one LLM span per call, one tool span per call), checks local span counts for duplicates, and writes a sanitized summary that names the trace id. Verified offline only. Not executed against real services. |
| 7.12 | The stub now keeps per-run `late_after_end` and `late_while_other_run_active` and splits unattributed requests into missing id and unknown id. This is data collection only. The classification of I3, I5, I7 and I8 is a proposal in `docs/architecture/invalid-run-criteria-revision.md` and is not implemented. The evaluation contract stays unfrozen until it is approved. |
| 9 | `docs/architecture/g3-deployment-plan.md` was rewritten with exact host commands, wrapper and sudoers proposal, token lifecycle, complete RBAC, manifests, NetworkPolicy limits, digest pinning, protected-resource comparison, isolation checks and rollback. G3 is not approved. |
| Remaining local work | `traceops run` with scenario lifecycle, `traceops cleanup`, manifests under `infrastructure/`, the agent wrapper and its launcher command, the protected-resource fingerprint script, failure-path and cleanup tests. Not started. |

### After M0 findings approval (2026-12-23, local and offline)

341 tests pass (also under hypothesis seeds 0, 7 and 4242), lint is clean. Nothing was deployed, installed, committed or sent to a real service.

| Item | State |
|---|---|
| 3.6 and findings | SMOKE-FINDING-001 and 002 are registered in `docs/evidence/smoke-findings.md` with the SHA-256 of the original artifact, which is now read-only. Sanitizer: narrow typed exception for the boolean gate `token_usage_on_every_call`, with regression tests. Smoke artifacts use schema `smoke-artifact/2` (claims, per-assertion records, tool evidence, availability flags). |
| 7.12 | The revised I1 to I8 classification (VALID, VALID_WITH_FINDINGS, EXCLUDED with cause), the termination classifier, the timeout attribution and the per-cell failure bound are implemented and tested. The contract is not frozen. The candidate frozen assertion set hash is now `c16ad46e209c42278bb34bfed224c3ac30935e56d2aac4b2087aaa51ff4baaff`. Open items are listed in `docs/architecture/invalid-run-criteria-revision.md` section 7. |
| 7.6 | `traceops run` (dry run, manifest with the decision-log hash, sequential Phase, actual order, baseline-first refusal, comparability check, halt and interrupt handling) is implemented and tested with fakes. Replacement bookkeeping limits and the repeated-code pause are not implemented. |
| 2.8 | `traceops cleanup` is implemented and tested. |
| 9 | Manifests under `infrastructure/kubernetes/` and host files under `infrastructure/host/` are written and checked by invariant tests. They are not applied or installed. |
| Launcher | `PrivilegedWrapperRunner` accepts only the fixed wrapper, passes the token and configuration over stdin and maps exit codes 124 and 137 to a watchdog kill. |
| Protected resources | `traceops fingerprint collect|compare` is implemented and tested with fake data. It has never read the cluster. |
| Not done | I3 attribution evidence source, automatic external-termination detection, comparison report (7.4, 7.5), cost reconciliation property test (P35), retry-layer property test (P36), regression-rule test (P40). |

### After M0 contract alignment (2026-12-23, local and offline)

Nothing was executed against a real service. The formal contract is not frozen.

| Item | State |
|---|---|
| Scenarios | Amendment A-001 applied as version 1.1.0 (task text only). Version 1.0.0 preserved read-only in `scenarios/history/1.0.0/`. |
| 3.6 Model qualification | `python -m traceops.qualify run` (T1 5, T2 5, T3 5, T5 on 2 of the T3 runs, T4, T6, T7 derived) and `select` (frozen rule). Shared USD 0.05 spend cap checked before every request. Tested offline. Awaiting the operator. |
| 7.12 Classification | Consolidated I3 (RBAC and tool records), I5 (request-id correlation), I7 (progress evidence), I8 (timeout bands; fraction diagnostic only) implemented and tested. Two proposed parameters need approval (30 s, 1 s). |
| 7.6, 7.13 Phase controls | Replacements (max 2 per cell and Phase) with budget precedence, aggregate USD 5 cap, pause after more than 2 exclusions with the same code, incomplete cells with reasons, cost reconciliation (P35), retry layers (P36). |
| G3 readiness | Strict stdin validation, RBAC verification command, progress capture, review package generated from the files. G3 not approved. |
| Deferred, with conservative behavior stated | Automatic external-termination detection (only an operator interrupt is detected; the rest is `EXCLUDED(unknown)`); I3 attribution beyond tool records and RBAC (no audit platform); comparison report (G6); Helm state comparison automation. |

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.5", "3.1"] },
    { "id": 2, "tasks": ["1.3", "1.4", "2.1", "2.6", "2.7", "4.1", "6.1", "9.1"] },
    { "id": 3, "tasks": ["1.5", "1.6", "1.7", "2.2", "2.3", "2.4", "2.12", "3.2", "4.2", "4.3", "4.4", "5.1", "6.2", "6.3", "6.5", "9.2", "9.3"] },
    { "id": 4, "tasks": ["2.8", "2.11", "3.3", "3.5", "3.6", "4.5", "4.6", "5.2", "5.3", "5.4", "5.5", "5.6", "5.9", "6.4", "6.6", "6.7", "6.13", "6.14", "7.1"] },
    { "id": 5, "tasks": ["2.9", "2.10", "3.4", "5.7", "5.8", "6.8", "7.2", "7.3", "7.4", "7.11", "7.12"] },
    { "id": 6, "tasks": ["6.9", "6.10", "6.11", "6.15", "7.5", "7.10", "7.13", "7.14", "7.15", "7.16", "7.17"] },
    { "id": 7, "tasks": ["6.12", "6.16", "7.6"] },
    { "id": 8, "tasks": ["7.7", "7.8", "7.9"] },
    { "id": 9, "tasks": ["8"] },
    { "id": 10, "tasks": ["10"] },
    { "id": 11, "tasks": ["11.1"] },
    { "id": 12, "tasks": ["11.2"] },
    { "id": 13, "tasks": ["12"] },
    { "id": 14, "tasks": ["13.1"] },
    { "id": 15, "tasks": ["13.2"] },
    { "id": 16, "tasks": ["13.3", "13.4"] },
    { "id": 17, "tasks": ["14"] },
    { "id": 18, "tasks": ["15.1", "15.2", "15.3"] },
    { "id": 19, "tasks": ["16"] }
  ]
}
```
