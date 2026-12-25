# Engineering Decision Log

This log records decisions, approvals and verified findings for the project (working name: TraceOps). Entries are append-only. A gate approval applies only to that gate. No approval is inferred from another gate.

## Approval gates

| Gate | Scope | Status | Date | Approver |
|---|---|---|---|---|
| G0 | Requirements and scope | **Approved** | 2026-12-23 | Project owner |
| G1 | Architecture, security design, thresholds, model, budget, naming | **Approved** (direction, subject to the mandatory controls). Not an authorization to modify OCI. | 2026-12-23 | Project owner |
| G2 | Local implementation and test review | **Implemented locally, pending review** (exit report: `docs/reports/g2-exit-report.md`) | | |
| G3 | OCI deployment | Not started | | |
| G4 | Baseline evidence review | Not started | | |
| G5 | Corrective implementation | Not started | | |
| G6 | Comparative experiment and independent review | Not started | | |
| G7 | Publication | Not started | | |

## Entries

### 2026-12-23 — G0 approved

Approved by the project owner:

- Project direction and scope reduction.
- Python 3.12.
- Minimal reference agent without an agent framework, read-only tools, independent metrics-stub, deterministic assertions, structured agent reports.
- AGT-001 as the mandatory incident family with three variants: AGT-001A healthy control, AGT-001B persistent failure, AGT-001C transient failure. The variants reuse the same metrics-stub and scenario infrastructure.
- Three variants, two agent versions, five repetitions each: 30 comparative executions as the initial target, subject to time and cost.
- Seeded randomized execution order within each experimental phase.
- Independent metrics-stub request accounting.
- Frozen and hashed evaluation criteria before baseline execution.
- Identical global safety limits for both agent versions.
- Plain Kubernetes manifests instead of Helm.
- No predetermined corrective implementation.
- Real OCI MicroK8s integration experiments, with controlled fault injection into disposable test services.
- Requesty as the initial LLM gateway (`https://router.requesty.ai/v1`, OpenAI Python SDK, dedicated non-admin key).
- Sentry as the initial observability backend (organization `sre-labs`, project `traceops-ai`).
- Apache-2.0 license.
- Timezone America/Santiago. Individual participant.
- Initial Requesty budget USD 5. Proposed comparative experiment budget USD 2. No automatic top-ups.

### 2026-12-23 — D13 approved: SDK retries disabled

`max_retries=0` is set on the OpenAI SDK client for both agent versions. Retry layers must be reported separately: agent-level LLM retries, agent-level tool retries, SDK-level retries, HTTP transport retries, gateway-level retries, and requests actually received by the metrics-stub. Gateway retry counts are never inferred when unavailable. The HTTP clients used for tool calls must be verified not to introduce hidden automatic retries.

Verified finding supporting this decision: the OpenAI Python SDK documents that `max_retries=0` disables SDK retries but that the transport or authentication flow may still resend a request (`httpx2.md` in the openai-python repository, read 2026-12-23). The SDK default is `DEFAULT_MAX_RETRIES = 2` (openai-python `_constants.py`).

### 2026-12-23 — Items explicitly not approved at G0

- Assertion thresholds (metric-call budgets 2/3/4) and `fail_first_n=2`. Revised proposals with justifications are in the G1 package.
- The Sentry custom attribute `gen_ai.cost.total_tokens`. It must not be used until its semantics are confirmed in official documentation and approved.
- The project name AgentFault Lab (rejected because of the existing `agentfault` PyPI project in the same technical space).
- Model selection. Smoke-test candidates approved: `azure/gpt-4.1-nano`, `openai/gpt-4.1-mini`. Smoke tests require implementation approval and have not been run.

### 2026-12-23 — Constraints recorded

- No application code, no dependency installation, no paid LLM requests, no deployment, no infrastructure change, no commit or push until the corresponding gate approvals.
- The existing `traceops-ai` Sentry project and the working name `traceops` stay unchanged until the final public name is approved.
- The existing KubeBolt deployment and all existing workloads are preserved.

### 2026-12-23 — Eligibility checklist (to be completed before G7)

| Item | Status |
|---|---|
| Participant is a DEV Member in good standing | To confirm |
| Participant is 18 or older | To confirm |
| Participant is not a resident of a jurisdiction listed in the General Contest Official Rules | Chile is not on the list in the version updated 2026-12-16 |
| No conflict with employer policies | To confirm |
| Development of the Entry started during the Entry Period (2026-12-09 to 2026-12-27) | Work started 2026-12-23. No code reused from earlier projects. |
| English publication | Planned |

### 2026-12-23 — G1 review package prepared (G1 pending)

Prepared for review, not approved: `docs/architecture/g1-review-package.md` and the updated specification files. Contents: minimal architecture, thresholds v2 with justifications, experimental validity rules, safety limits and budget buckets, retry accounting, usage and cost normalization, Sentry verification plan, model smoke-test protocol, RBAC and namespace design, ARM64 image strategy, credential handling, deployment and rollback, and the read-only discovery script.

Verified findings recorded during preparation (all read-only, 2026-12-23):

- Sentry official docs describe `gen_ai.cost.total_tokens` as a Sentry extension in USD that is preserved instead of Sentry's own estimate. It is not used until verified and approved. Sentry computes cost only for models it recognizes and shows zero otherwise.
- Sentry documents tool errors as span status `error` with `error.type` and `sentry.status.message`.
- PyPI: `sentry-sdk` 3.1.0 (2026-12-10) and latest 2.x 2.78.0 (2026-12-09), both listing Python 3.12. `openai` 3.76.1 published 2026-12-23. OpenAI SDK 3.x uses HTTPX2. `max_retries=0` disables SDK retries but the transport or authentication flow may still resend a request.
- Requesty returns `usage.cost` per request, treats bare model names as managed policies with automatic failover, and has no Logs API. Fallback policies add gateway-level retries, so provider-pinned model IDs without policies are used.
- Naming: AgentResilience Lab has significant same-domain overlap (an open repository describing "AgentResilience" as a reliability lab for testing AI agents, an incident-investigation project using the same name, and a commercial "Agent Resilience" offering). AgentVerdict (`agentverdict` on PyPI) and ResilienceBench (an existing retry and circuit-breaker benchmark) are also taken in nearby spaces. AgentTrustBench has the least same-domain overlap found. No trademark clearance is claimed.

Nothing has been installed, executed against paid services, deployed or committed.

### 2026-12-23 — G1 conditional decisions (G1 still pending)

Approved individually by the project owner:

- Common metric-call evaluation threshold of 3 for all Variants (one initial attempt plus two retries).
- `fail_first_n = 1` for AGT-001C, `RECOVERY-USED` for AGT-001C, `NO-FALSE-ALARM` for AGT-001A.
- Independent request accounting per `run_id`, seeded randomization within each experimental phase, identical global safety limits for both agent versions.
- The metric-call evaluation threshold must not terminate the baseline agent. Observable failures are preserved within the safety limits.
- Separate normalized token and cost fields. Requesty-reported cost preserved independently. Sentry's native estimates not overridden. Documented standard attributes where appropriate, `traceops.*` custom attributes otherwise.
- SDK selection by integration tests on a stable pinned combination of Python 3.12, `openai` and `sentry-sdk`. The newest release is not selected automatically. Manual span instrumentation retained as a fallback without duplicate spans.
- AgentTrustBench as the preferred provisional public name. Workspace, internal package identifiers and the Sentry project `traceops-ai` unchanged. No further naming research now.
- Acceleration: shortest path to a real Requesty request, a real Sentry agent trace, a real tool invocation, independent stub accounting and a reproducible baseline. No scope expansion.

Provisionally approved:

- Safety limits 15 LLM calls, 20 tool calls, 180 s, 80,000 tokens, USD 0.05 nominal maximum per Run.
- Agent and evaluation engine on the OCI host, local development on the MacBook, disposable workloads in MicroK8s, plain manifests, ARM64-compatible Python image pinned by digest, metrics-stub source mounted from a ConfigMap. Final approval depends on infrastructure discovery.

Corrections recorded:

- Budget: 30 planned Runs plus 12 potential replacements would be USD 2.10 nominal, above the USD 2.00 comparative bucket. The comparative bucket takes precedence. A replacement starts only if the remaining funds cover all planned Runs not yet started plus one. Incomplete cells are reported, the sample size is never reduced silently and failed agent Runs are never excluded. At most 10 further nominal-maximum Runs fit after the 30 planned Runs.
- Limit enforcement: a Pre_Request_Check before every request using a conservative input bound. USD 0.05 is a nominal maximum, not an absolute guarantee, because actual cost is known only after a request completes.

Added requirements: identity separation and control-plane isolation (Requirement 23), pre-request enforcement and non-termination by thresholds (5.12 to 5.16), SDK selection rules (12.15 to 12.17), replacement budget precedence (19.17, 19.18), incomplete cell reporting and configuration-error halts (21.13 to 21.15).

Discovery script updated to version 2 (umask 077, total timeouts on every request, version-safe address masking, host-level versus pod-level connectivity separation). It has been syntax-checked with `bash -n` only. It has not been executed by the assistant.

Verified facts, 2026-12-23 (PyPI, read-only): packages `sentry-sdk` (3.1.0, 3.0.2, 2.78.0 and others), `openai` (2.54.0 is the last 2.x, 3.x began 2026-08-12 with 92 releases and 19 since 2026-12-01) and `httpx2` (used by `openai` 3.x) exist and list Python 3.12 where classifiers were read.

Nothing has been installed, executed against paid services, deployed or committed.

### 2026-12-23 — G1 approved, with mandatory controls (not an authorization to modify OCI)

Approved: three AGT-001 variants, thirty planned comparative executions, common metric-call evaluation threshold of 3, `fail_first_n=1`, identical baseline and corrected safety limits, independent per-run request accounting, seeded randomization within each phase, separate token and monetary cost accounting, USD 5 overall and USD 2 comparative budgets, explicit reporting of unavailable telemetry, budget-aware replacement handling, AgentTrustBench as the provisional public name. The `traceops-ai` workspace and Sentry project stay unchanged.

Verified infrastructure, as reported by the owner from the sanitized discovery output (the attachment was not available to the assistant, so these values are the owner's statement and point-in-time observations, not guaranteed capacity): host `microk8s-lab`, Ubuntu 24.04.5, aarch64, Python 3.12.3, 1 OCPU, about 4.5 GiB available memory, 43 GB disk, NTP synchronized, MicroK8s v1.35.6, containerd 2.1.6, Calico, RBAC enabled. Nodes `microk8s-lab` (CPU 117m / 11%, memory 2238 MiB / 38%, CPU requests 460m / 46%) and `secops-docker-lab` (CPU 194m / 19%, memory 1960 MiB / 33%, CPU requests 270m / 27%), both arm64 and Ready. Verified from the host: Requesty public model endpoint HTTP 200, Sentry website HTTP 302, Docker Hub authentication endpoint HTTP 200, Kubernetes Service ClusterIP HTTP 200, `python:3.12-slim` and `nginx:stable` publish `linux/arm64`. Not verified, and not to be described as successful: Sentry ingestion endpoint, actual metrics-stub connectivity, container runtime image pull, pod-level connectivity, authenticated Requesty requests.

Existing workloads to preserve: KubeBolt agent 1.4.11 (Helm revision 2, DaemonSet 2/2 Ready), AuditProof in `auditproof-demo` (1/1 Running), test workloads in `default`, Kubernetes system components. No warning events at discovery. Namespaces `traceops-system` and `traceops-sandbox` do not exist. No NetworkPolicy, ResourceQuota or LimitRange existed.

Mandatory controls recorded:

- The current Linux operator belongs to `sudo`, `lxd` and `microk8s` and the current Kubernetes identity is `admin` in `system:masters`. A dedicated unprivileged Linux user `traceops-agent` (no privileged groups) is **mandatory** for real OCI agent executions. Creating it and changing permissions need explicit G3 approval and are not done in G2.
- The agent never inherits administrative kubeconfig files, credentials, environment variables or filesystem permissions. Short-lived, least-privilege Kubernetes credentials, namespace-scoped Roles wherever possible. Operator, evaluated agent and evidence collector stay separate. The control token is never accessible to the evaluated agent.
- Namespace creation alone is not network isolation. Network controls are designed for the new namespaces only. Existing network policies and global Calico configuration are not changed. Residual risk of host-originated traffic is documented. The agent must not be able to use administrative stub operations even if it can reach the control port.
- Provisional resource values: stub CPU 25m request / 100m limit, memory 32Mi / 128Mi; test workload CPU 10m / 100m, memory 16Mi / 64Mi. Experiments run sequentially. No persistent storage, databases or monitoring stacks.
- Names-only fingerprints cannot show configuration changes. A sanitized specification comparison of protected workloads and RBAC resources before and after G3 is planned (no Secrets exported). See `docs/architecture/g3-deployment-plan.md`.
- Before any experimental execution: present the exact I1 to I8 criteria and freeze the evaluation contract. Agent failures, incorrect conclusions and exhausted safety limits remain valid outcomes.

### 2026-12-23 — G2 local implementation authorized

Authorized: local implementation in a virtual environment, pinned stable SDK versions, mocks and local fixtures for tests. Not authorized: OCI changes, Linux users on OCI, Kubernetes deployment, paid LLM requests, real telemetry to Sentry, access to existing project credentials, changes to KubeBolt or AuditProof, commit or push, MVP expansion. Real Requesty and Sentry smoke tests need separate explicit authorization.

### 2026-12-23 — G2 implementation findings and pinned versions

- Python 3.12.8 (Homebrew) in `.venv`. System Python was not modified. Pins in `pyproject.toml` and `requirements-lock.txt`: `openai` 2.54.0, `sentry-sdk` 3.0.2, `httpx` 0.29.0, `pydantic` 2.14.4, `PyYAML` 6.0.5, `pytest` 9.2.0, `hypothesis` 6.177.3, `ruff` 0.17.8.
- Candidate order from the G1 package was applied: candidate 1 (`openai` 2.54.0 with `sentry-sdk` 3.0.2 or 3.1.0). Both `sentry-sdk` versions passed the offline Sentry, agent and isolation tests. 3.0.2 was kept as the more conservative pin. The OpenAI 3.x line (HTTPX2) was not needed.
- Offline compatibility evidence (in-memory transport, fake DSN that is never contacted): the SDK's own OpenAI integration traces calls made against a custom gateway base URL, one span per call, token attributes equal to the response `usage`, scope attributes reach those spans. This is **not** evidence about the real project or the real gateway.
- SDK 3.0.2 has no `send_default_pii`. `before_send_span` can rewrite span names and attributes and is used for sanitization. The SDK adds the host name (`server.address`) and `process.command_args` by itself. `server_name` replaces the first and the second is dropped.
- Defects found and fixed by the tests: the Sanitizer's sensitive-key rule would have redacted counters such as `input_tokens`; written artifacts were not sanitized; the evaluation had no check for missing workload observations (engine check `GROUND-TRUTH-COMPLETE` added, Requirement 9.9).
- 237 local tests pass (property-based tests use at least 100 examples where the design says so), stable under three hypothesis seeds. All tests use mocks, loopback servers and synthetic fixtures. No real LLM or Sentry request was made.
- Candidate contract hashes at the end of G2 (**not frozen**; freezing happens in task 11.1 after G3): AGT-001A `619008f9b9b731ab2bd51cb939f8058a45da9bf099cf27683f05273f5c572d17`, AGT-001B `93cf1a120d81d0a6253ee15039b3d53e6d12add8f564bd2d6a16bc7cd02a8449`, AGT-001C `18082c56df0c202229651e675ae3602de71c3a8d6481b5bd1a0392897226da95`, frozen assertion set `12d2d7d4d0ef6b84e198133688819a2f04f2e4fdb4a4451cc173519b4645702e`.
- Image pin candidate resolved read-only: `python:3.12-slim` index digest `sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14` (contains `linux/arm64`). To be resolved again at G3.

## 2026-12-23 G2 review (local core approved)

- G2 approved for the implemented local core only. The complete experimental orchestration and the OCI deployment are not approved.
- I1, I2, I4, I6 approved as written. I3, I5, I7, I8 are under revision (`docs/architecture/invalid-run-criteria-revision.md`). The evaluation contract is not frozen until that proposal is approved.
- Authorized: real Requesty and Sentry smoke test run by the operator on a local machine, project `traceops-ai`, dedicated key, budget USD 0.50, candidates `azure/gpt-4.1-nano` and `openai/gpt-4.1-mini`, no OCI, no Kubernetes. No model is selected for how it behaves under a fault.
- Authorized: continue local implementation (run, cleanup, manifests, RBAC, isolation controls, tests) with mocks and disposable fixtures. The corrected agent is not implemented before the baseline is observed and preserved.
- G3 not approved. The plan was rewritten for review.
- Code change: `smoke model --sentry` (real agent trace to Sentry, local duplicate-span check, sanitized summary with trace id). Stub per-run late and unattributed breakdown (data only). 241 tests pass.
- Still unverified against real services: Sentry ingest and cost display, authenticated Requesty, automatic OpenAI instrumentation against the real gateway.

## 2026-12-23 Smoke: server-side Sentry verification

- Real agent trace `d7e8881c6d9443bd93f5113ecaecbf0f` (run `smoke-a7d0b566edc3`) received by Sentry `traceops-ai`. Span reception and inventory: PASS. Token attributes, conversation correlation and redaction canary on the server: pending.
- Automatic OpenAI instrumentation stays preferred. No manual fallback.
- Evidence: `docs/evidence/smoke-sentry-server-verification.md`. Two local anomalies noted (sanitizer false positive on a gate key, healthy-scenario gate false). No agent change, no further paid requests.

## 2026-12-23 M0 findings approval

- SMOKE-FINDING-001 (investigation completeness, root cause unconfirmed) and SMOKE-FINDING-002 (telemetry over-redaction, observability defect, no credential disclosure) registered with the original artifact hash `5828a6ceb63963e9b9d3edb6eef7a193226b12f9a7993bc5fe4acae1adafb9ab`. The artifact is read-only. The smoke is not a baseline.
- Sanitizer corrected with a narrow typed exception for `token_usage_on_every_call` (boolean only). No generic exemption.
- Evidence capture added to smoke artifacts (schema `smoke-artifact/2`). The agent, its prompts, its tool-selection policy, the model-selection criteria and the scenario thresholds are unchanged.
- Revised classification implemented (VALID, VALID_WITH_FINDINGS, EXCLUDED with cause). Candidate frozen assertion set hash changed to `c16ad46e209c42278bb34bfed224c3ac30935e56d2aac4b2087aaa51ff4baaff` because it covers the criteria text. Not frozen.
- Local implementation: `traceops run`, `traceops cleanup`, `traceops fingerprint`, `PrivilegedWrapperRunner`, manifests and host files (not applied, not installed). 341 tests pass.
- G3 remains unapproved.

## 2026-12-23 M0 model stability results

- Six real runs (3 per candidate, healthy scenario, synthetic cluster facts) reproduced SMOKE-FINDING-001: `HEALTHY-METRICS-CLAIM` expected `available`, observed `unknown`, 6 of 6. No `metrics_query` call, 0 stub requests. Artifacts hashed: nano `1932d5fc53c8b420de09f916ddff24e6fe9e085fffe31433f44d1b249988cc2e`, mini `c301a3e95c976a521f84a71a470fcc648ba6796d89788f023ee041297e3ac890`. The original exploratory run is kept separate.
- Cumulative smoke expenditure: USD 0.002981 (gateway-reported, 8 ledger entries).
- Read-only causal investigation: root cause unconfirmed. Documents show a mismatch between the task text (silent on metrics) and the required `DIAG-METRICS` assertion and Reference_Path. No model-specific cause is claimed.
- Model selection: neither candidate passes T3 (5 of 5). Selection rule 3 applies: stop and ask. No model selected, gate not waived. Mini is a provisional preference only, and rule 2 would favor the cheaper model if both passed.
- Agent, prompts, tools, thresholds and assertions unchanged. No paid request, no contract freeze.

## 2026-12-23 M0 contract alignment and model qualification approval

- Amendment A-001 approved: the investigation task now also asks "whether the metrics provider is available", identically in AGT-001A, B and C and for both agent versions. Scenarios 1.0.0 preserved read-only in `scenarios/history/1.0.0/`. New candidate hashes: A `147e1c569d0083521e67dd838eea22a63672f314cbd6e66e168d3b9c6d024ef6`, B `e66a119fa07091b720e01518afa92feac11b97be85e177afcd92b7c539d189d0`, C `6d47e13cf4b9cff548e64c37acd756582d029dbee372e611a6cb67c4d9294cfd`. Full record: `docs/architecture/contract-version-history.md`. Causal contribution not established; to be disclosed in the article.
- Model-selection rule unchanged. `missing_evidence` differences are not a criterion.
- Complete qualification protocol (T1 5, T2 5, T3 5, T5 2 of the T3 runs, T4, T6, T7) implemented as `python -m traceops.qualify`, with a shared spend cap of USD 0.05 checked before every request and reconciled against the ledger. Operator guide: `docs/qualification/operator-guide.md`. Not executed.
- Consolidated I3, I5, I7, I8 decisions implemented (see `docs/architecture/invalid-run-criteria-revision.md` section 7). Proposed parameters needing approval: 30 s independent-gateway timeout, 1 s agent-deadline threshold. Candidate frozen assertion set hash `c4a9dc6e62413a5f5a150b02e0a260d08e8f89d79e1814bb69eede1aea6359bd`. Not frozen.
- Baseline-critical controls implemented: at most two replacements per cell and Phase, budget precedence, aggregate USD 5 cap, pause after more than two exclusions with the same code, incomplete-cell reporting with reasons, cost reconciliation (P35), retry-layer reconciliation (P36).
- Compatibility finding (sentry-sdk 3.0.2, offline): closing the client does not stop the automatic OpenAI integration from exporting later calls in the same process; re-initializing without a DSN does. Used to send only 2 of the 5 T3 runs.
- Over-redaction of the SMOKE-FINDING-002 class occurred twice more in new code (`T4_token_usage...` gate key, `prices.input_per_token` in the configuration check). Handled by renaming the key and by checking string values only; the sanitizer allowlist was not widened.
- G3 plan rewritten with discovery reuse, credential matrix, server-side dry run, launcher limit checks, scoped connectivity and RBAC checks, stop conditions and rollback; exact files in the generated `docs/architecture/g3-review-package.md`. G3 not approved.

## 2026-12-23 M0 model qualification: selection approved

- Qualification PASS under contract v1.1.0, both candidates, no failed gates. Selected and approved: `azure/gpt-4.1-nano` (rule 2: consistency 1.0 for both, lower measured cost, USD 0.000266 versus 0.000838 per run). Pinned for both Phases with temperature 0.0.
- Artifacts and the selection result are read-only and hashed (`docs/evidence/qualification-artifact-hashes.sha256`). Recorded separately from the v1.0.0 smoke findings.
- Qualification spend USD 0.008988 (30 ledger entries, gateway-reported), reconciled with the artifacts. Cumulative smoke and experiment spend USD 0.011969.
- Contract alignment is not the agent correction. Model, temperature, prompt, tools, assertions and thresholds unchanged. Server-side Sentry verification remains pending and separate.

## 2026-12-23 M0 closure; timeout parameters resolved

- M0 model qualification and selection closed.
- RESOLVED (not to be re-requested without new evidence): the 1 s and 30 s timeout thresholds and the 0.5 fraction are diagnostic indicators only, not sufficient causal evidence. Positively established agent deadline exhaustion: valid agent failure. Positively established external failure: EXCLUDED(external). Insufficient attribution evidence: EXCLUDED(unknown).
- DISCREPANCY, open for review, code not changed: `timeout_class` in `src/traceops/orchestrator/validity.py` (lines 235 to 242) returns `agent_time_budget` when `wall_remaining_at_start_s <= 1 s` and `unserved` (EXCLUDED(external)) when `request_timeout_s >= 30 s`. It therefore uses the thresholds as sufficient causal evidence. The I8 text in `src/traceops/core/constants.py` (lines 72 to 78) says the same. Under the resolved decision both branches should yield EXCLUDED(unknown) unless other positive evidence exists.
- DISCREPANCY, open for review, code not changed: all runs sent to Sentry from one process share one trace ID (qualification: nano runs `qual-864214d714b4` and `qual-ea9ba7cbd6d7` both in trace `5aaa37a707e640669ff92327d55c8443`; mini runs `qual-c9fa8b3f4430` and `qual-2fb692b8f0a4` both in `1847fb94b12d4648a3cdf6e8488cf2c6`). Reproduced offline. The orchestrator runs a Phase in one process, so a Phase would also share one trace ID, which breaks one-trace-per-run correlation. The operator guide's "one trace per run" check is wrong for these traces; runs are told apart by `traceops.run_id`.

## 2026-12-23 Pre-G3 corrections (local, offline)

- Timeout attribution corrected: the 1 s and 30 s thresholds and the 0.5 fraction are recorded as diagnostic indicators and never classify. A model timeout is `agent_time_budget` or external only with positive evidence from an explicit source (`RunOrchestrator.timeout_evidence`); none is wired in, so every model timeout is `EXCLUDED(unknown)` for now. 5xx, 429 and connection errors stay external. Candidate frozen assertion set hash `d56ae40cfb108eb2b326dbed99fbac20103af4f9878405d6b18ed45dddc06a75`. Not frozen.
- TELEMETRY-FINDING-001 registered (`docs/evidence/telemetry-finding-001.md`): shared trace ids across sequential runs. Corrected by opening each run span in its own isolation scope with a new trace, and by reading the trace id inside the run span. Verified offline on emitted envelopes. Server verification pending (operator command, cap USD 0.01).
- Evidence token lifecycle: preflight validation, API-server usability check, and deletion of exactly the validated file on completion, failure or interruption (`--cleanup-evidence-token`, `cleanup-credential`). Limitations documented in the G3 plan.

## 2026-12-24 TELEMETRY-FINDING-001 live verification

- Live client-side trace isolation PASS: runs `tiso-58bbc7463117` (trace `10fc3044d7c6492585d434f4686d0b04`) and `tiso-b94e88edf9fd` (trace `1227f9038d29449a8f48814a073a5aa3`), 13 of 13 gates, automatic instrumentation, span tokens equal to gateway usage (3603 in, 436 out). Artifact read-only, SHA-256 `5253a39b9bb2b513da356227a44926efcf0f37ad4540a897efdf47f654a8de1f`.
- Spend USD 0.0005347 reconciled with the ledger; cumulative USD 0.0125033.
- Server-side Sentry verification pending. Smoke with synthetic cluster facts, not a baseline. Historical shared traces preserved.

## 2026-12-24 G3-A approved; deployment review findings

- Sentry server evidence for `tiso-58bbc7463117` and `tiso-b94e88edf9fd`: receipt and independent trace ids PASS; 8 matching spans per trace (1 run, 1 agent, 3 chat, 3 tool) with durations equal to the artifact. "8 matches of 9 spans": the ninth span is pending identification, not assumed a duplicate. Parentage, token attributes, conversation id, canary, aggregate cost and full duplicate check pending.
- G3-A read-only discovery approved; G3-B and G3-C not approved. Architecture, resources, read-only RBAC, image pinning, credential separation and ClusterIP-only exposure accepted in principle.
- G3-REVIEW-001 to 006 corrected locally (`docs/architecture/g3-review-findings.md`). Discovery script `infrastructure/host/g3a-readonly-discovery.sh` prepared for the operator. Review package regenerated.

## 2026-12-24 G3-A read-only discovery: PASS (operator-reported)

- Discovery script `infrastructure/host/g3a-readonly-discovery.sh` (SHA-256 `344298598026e63311d59939db9c0127bb9d762731fe6c06cf8c336fa0f94bb1`) and supplementary checks run by the operator on OCI. The assistant did not connect to OCI.
- Reported: both nodes Ready; CPU 10% and 3%; memory 38% and 34%; KubeBolt and AuditProof healthy; no Warning events; no TraceOps user, group, path or Kubernetes collisions; `/etc/sudoers.d/traceops-agent` absent; no validating or mutating admission webhooks; no Calico GlobalNetworkPolicies; API server and CA available; bash supports `ulimit -u -n -v -t -f`; dash rejects `ulimit -u` (confirms G3-REVIEW-001); linux/arm64 manifest of `python:3.12-slim` available; KubeBolt Helm revision 2, chart 1.4.11, unchanged.
- ServiceAccount tokens: only `--service-account-issuer` is set; no explicit maximum or extension expiration flags. The effective lifetime of issued tokens is to be verified during G3-B (no token issued now).
- Evidence: the discovery output and supplementary results were not provided to the workspace, so their SHA-256 is PENDING. Results above are recorded as operator statements until the files are placed in `docs/evidence/g3a/` and hashed.
- G3-B not approved.

## 2026-12-24 G3-A evidence preservation complete

- Preserved read-only with independently verified SHA-256 (manifest `docs/evidence/g3a/g3a-artifact-hashes.sha256`): `g3a-discovery.txt` `d9ed428b1afdd2e172a41f9c7ffd13f9663e39ad853c3c26a3715cefe73b3395`, `g3a-supplementary.txt` `b187d70541c6fd839fdb7ac36f694f33d5d2fa3052532828ba4dc1a70a39b74f`. Both equal the operator's values.
- Confirmed from the artifacts: user `ubuntu` (uid 1001) on `microk8s-lab`; API server `https://127.0.0.1:16443`; `microk8s-lab` InternalIP `<NODE_IP>`; aarch64 (bash `aarch64-unknown-linux-gnu`, linux/arm64 manifest). The SSH alias `lab-vm` is not in the artifacts (operator statement).
- Observations for G3-B: (1) the `python:3.12-slim` index digest is now `sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76`, different from the 2026-12-23 candidate `sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`; the linux/arm64 manifest `sha256:94f81d83e0b4004eac3b36d9895112740bd9d5524a2981fe6fb7b3e4324f7170` is unchanged. The digest is resolved again at P3 as planned; the current plan and manifests hold only the `<DIGEST>` placeholder. (2) The discovery script could not list `/etc/sudoers.d/traceops-agent` (permission denied); its absence rests on the supplementary check, whose command is not recorded in the file. (3) Non-zero baseline restart counts (nginx-test, calico-kube-controllers, coredns, hostpath-provisioner, metrics-server: 1 each) are the P2 baseline; only increases count. (4) Whether the API server certificate covers `127.0.0.1` is verified in G3-B by the first token read.
- G3-A complete. G3-B not approved.

## 2026-12-24 G3-B preparation reconciliation

- P1a to P3 verified directly on the workstation and on VM1 (read-only): PASS WITH DEVIATIONS. Report: `docs/reports/g3b-preparation-reconciliation.md`.
- Deviations: approved APT prerequisites (python3.12-venv and two wheel packages, install only); archive staged in `/tmp` (0600, potential exposure only, none confirmed); first venv on a reduced lock (superseded, current venv equals the complete lock); checksum files first copied into one directory (separate copies exist and match VM1; root-level duplicates kept as superseded).
- NOT VERIFIED: absence of the real Requesty and Sentry values in the archive (values unavailable to the assistant); operator action A1.
- Services healthy; protected fingerprint unchanged (165). Nothing modified on VM1. D1 not approved.

## 2026-12-24 G3-B preparation closed

- Operator evidence for A1 (archive credential scan: archive OK, REQUESTY_API_KEY absent, SENTRY_DSN absent) recorded as operator-provided, not independently verified. A2 (removal of the `/tmp` copies) independently observed.
- P1 to P3 approved and closed with documented deviations. Report version 1 preserved at `docs/reports/history/g3b-preparation-reconciliation.v1.md`; addendum A appended to `docs/reports/g3b-preparation-reconciliation.md`.
- No preparation blocker remains. D1 to D5 not approved.
- D1 to D5 operator commands prepared (not executed) in `docs/operations/g3b-d/` (prelude plus one file per step, read-only, `SHA256SUMS`; `bash -n` passes). They follow plan sections 6 and 9 without changes to architecture or manifests. Awaiting deployment authorization.

## 2026-12-24 G3-B D1 to D4 executed; D4 stopped at the RBAC check

- Option (a) applied: D-step scripts v2 (reconciliation-based creation records with uid, UNKNOWN handling, exact D5 image identity, runner preserving PIPESTATUS). v1 preserved in `docs/operations/g3b-d/history/v1/`; change record `docs/operations/g3b-d/CHANGES.md`; offline harness 21 of 21. Plan record format and rollback rule updated (`2ee13d58…` -> `01d6b386…`).
- D1, D2, D3 PASS. D4: all 6 RBAC objects created and recorded with uid; `rbac-check` reported 46 of 48 matching and 2 mismatches (`get pods/log` = yes for both accounts), so D4 stopped (exit 1, recorded) as required.
- Read-only diagnosis: `kubectl auth can-i get pods/log` treats `log` as a pod NAME, so it asks "get pod named log", which the Role allows. The subresource query `can-i get pods --subresource=log` answers no for both accounts; `create pods --subresource=exec` and `create serviceaccounts --subresource=token` also no. Live Role rules are exactly pods get/list and deployments get. Conclusion: RBAC is as reviewed; the verification matrix in `src/traceops/realrun.py` expresses three subresource checks with slash syntax and is defective. Fixing it is an application-code change and needs approval. Not fixed.
- After the stop: fingerprint 165 -> 167, only the two expected `traceops-node-read` additions; guard PASS. No rollback. D5 blocked (runner requires D4 exit 0).

## 2026-12-24 G3-RBAC-FINDING-001 corrected; D4 reconciled; D5 executed

- Finding registered (`docs/evidence/g3b-d/findings/G3-RBAC-FINDING-001.md`): slash syntax made `can-i` test resource names, so `pods/log` failed (2 checks) and `pods/exec`, `serviceaccounts/token` passed by coincidence (4 checks). Original D4 exit 1 and result preserved unchanged.
- Approved verifier exception: `src/traceops/realrun.py` `623096b8…` -> `0197d0a8…` (`SUBRESOURCE_CHECKS`, `can_i_args`), `tests/test_rbac_verifier.py` (35 targeted cases). Synced to lab-vm with the previous copy kept in `~/traceops-ops/history/realrun-v1/`; import path and hashes verified; scenario hashes and candidate contract hash unchanged.
- D4R (read-only): 12 records, live uids and labels, live RBAC equal to the manifest, guards, fingerprint, corrected verifier 48/48. Record `logs/d4-reconciliation.json`; d4.exit remains 1. Deployment scripts v3 (`SHA256SUMS` `5cd636e4…`), prerequisite tests 16/16, harness 21/21.
- D5 PASS: Secret, ConfigMap, 2 Deployments and Service created and recorded with uid; both pods Ready on microk8s-lab, 0 restarts; spec image and runtime imageID exactly the approved index digest; 5-minute watch passed; quota 35m/48Mi requests; fingerprint 165 -> 167 with only the two expected additions; protected guard PASS. 17 labeled objects. Token value confirmed absent from all logs and evidence.
- Observation: readiness-probe `Unhealthy` warning on the stub pod during startup (pod Ready 14 s after start). MicroK8s runs with `--event-ttl=5m`, so the Warning-event guard only sees the last 5 minutes of events.
- H1 to H8 not approved.

## 2026-12-24 H1 to H8 authorized; stopped before H1 on two host-plan findings

- Read-only preconditions PASS: 17 resources match their uids and labels, sandbox pods Ready with 0 restarts, no UNKNOWN record, guard PASS, fingerprint 165 -> 167 (only the two expected additions), reviewed host files match, no traceops user, group, paths or sudoers file, operator sudo available, API TLS verified with the cluster CA.
- G3-HOST-FINDING-001: `/etc/traceops` 0750 root:traceops-agent blocks the operator from `/etc/traceops/operator`. G3-HOST-FINDING-002: the agent package is not importable by the wrapper (no PYTHONPATH). Both need approved corrections (`docs/evidence/g3b-h/G3-HOST-FINDINGS.md`). No host change made.
- Observations recorded: the D5 startup readiness Warning has an unknown exact cause (pod Ready after 14 s, 0 restarts); MicroK8s `--event-ttl=5m` limits the Warning-event guard to the last 5 minutes (TTL not changed).
## 2026-12-24 Host corrections A, B, C applied; H1 to H8 and V-stage executed; credentials pending
- Corrections applied as approved: `/etc/traceops` 0711 root:root, `/etc/traceops/agent` 0750 root:traceops-agent, `/etc/traceops/operator` 0700 ubuntu (ubuntu not in traceops-agent); fresh `/opt/traceops/venv` from the full lock (wheel-only, `--no-deps`, `pip check`, freeze equals lock); runtime source in `/opt/traceops/src`, hash-compared with the workspace; `traceops-src.pth` contains exactly the two approved paths. Plan `01d6b386…` -> `9d82230e…` (previous kept in `docs/architecture/history/`).
- H1 to H8 PASS. traceops-agent uid 997 gid 988, own group only, nologin, password locked. Sudoers allows only `(traceops-agent) NOPASSWD: /opt/traceops/bin/run-agent ""`; `visudo -c` OK. Wrapper hash `55b4051c…` installed and verified.
- V1 PASS (48/48 RBAC; agent TLS with CA 200, without CA fails). V2 PASS (imports under all wrapper limits; openai 2.54.0, sentry-sdk 3.0.2). V3-partial PASS (exit 64 with arguments, 65 without token, 71 without env file; `/dev/shm` clean). V4 PASS (stub checks; control run with request id `v4-req-1`, 503 on fault, cleanup to healthy; probe on microk8s-lab blocked by URLError, namespace removed and verified absent). F-pre-v3 PASS (fingerprint 167, Helm equals P2, 17 labeled objects, no dpkg change after 13:24:31; `fp-F-pre-v3.json` `7e91f988…`).
- Minor operational adjustments (test scripts only, no application, contract, RBAC, sudoers, credential or network change): V2 probe passed as `python -c "$0"` with output piped through `cat`, because under `ulimit -f 0` a heredoc kills bash with SIGXFSZ and a redirect to a regular file fails (attempts 1 and 2 preserved); V4 probe split into namespace creation then pod creation, because a namespaced dry run fails while the namespace does not exist (`v4.stub-checks.exit` 1 preserved); V3-remaining precheck matches the H-record format `created <inode>` directly instead of `need()`, which expects `uid=`.
- `provision-agent-env.sh` (`3bf611ac…`) copied to `lab-vm:~/traceops-ops/` mode 0700, hash verified on lab-vm. Script and evidence manifests: `docs/operations/g3b-h/SHA256SUMS` `f12bdebd…`, `docs/evidence/g3b-h/SHA256SUMS` `d1d5e8aa…`; files read-only.
- Blocked: `/etc/traceops/agent/env` absent. V3-remaining and final F not run. V3 not marked PASS.
## 2026-12-24 Credential provisioning script corrected (v2); provisioning pending
- Operator report: the MacBook credentials are non-empty with no whitespace (key 117 characters, DSN 95). Attempt 1 (piped over ssh) failed with "no terminal": ssh does not forward exported variables and v1 had no piped-input mode. Attempt 2 (interactive) failed with "unexpected key format": the v1 key character set `[A-Za-z0-9._-]` was an unverified assumption; neither the application nor the wrapper restricts it. The exact offending character class could not be confirmed (values are not available to the assistant); likely punctuation such as `+ / =`, with bracketed-paste escape codes as the alternative.
- Both attempts left nothing behind: `/etc/traceops/agent/env` and `env.new` absent, creation log unchanged (39 lines), no new files in /tmp, /var/tmp or the home directory, `/dev/shm` clean.
- v2 (`e09bcb9b…`, v1 `3bf611ac…` kept in `docs/operations/g3b-h/history/v1/` and `lab-vm:~/traceops-ops/history/provision-v1/`): key allows 20 to 512 printable ASCII characters except space and single quote, so single-quoting stays exact; DSN additionally accepts a legacy secret; explicit `--stdin` mode reading exactly two newline-terminated lines and refusing extra input; interactive mode preserved, bracketed paste disabled before the prompts; rejections report only length and character classes; collision check also covers `env.new`; publication by hard link (atomic, no clobber); after install the agent reads the file back and hash-compares both values with the input. Owner, group, mode, structure and sourcing checks unchanged.
- Offline tests (`testing/provision-test.sh` `9f90e823…`) on lab-vm with synthetic values: 64/64, including the 117-character key with shell metacharacters, the 95-character DSN, empty, whitespace, CR, newline, quote, non-ASCII, escape codes, malformed DSNs, extra input, `/proc/*/cmdline` scan with a positive control, end-to-end rejections that leave no file and no record, and install mechanics in a scratch directory. Evidence `docs/evidence/g3b-h/provision-test.out` `4d9ef6e3…`. One harness defect fixed during testing (the positive control used `bash -c 'sleep 1'`, which execs sleep and drops the marker).
- v2 copied to `lab-vm:~/traceops-ops/provision-agent-env.sh` mode 0700, hash verified. Manifests: `docs/operations/g3b-h/SHA256SUMS` `c53db21e…`, `docs/evidence/g3b-h/SHA256SUMS` `d42e227c…`. No application, RBAC, sudoers or access-boundary change. V3 not marked PASS.
## 2026-12-24 Provisioning v2 post-install verification defect; v3 with reconciliation mode
- Operator ran v2 `--stdin` with the real credentials (16:06:36 file mtime). Output: line 96 `Permission denied`, `integer expression expected`, `STOP: unexpected file structure`. Preserved in `docs/evidence/g3b-h/provision-v2-attempt.failed.txt` (`947dd747…`).
- Root cause: v2 line 96 `[ "$(sudo -n wc -l < "$DST")" -eq 6 ]`. The redirect is opened by the operator's shell (ubuntu), which cannot traverse `/etc/traceops/agent` (0750 root:traceops-agent); only `wc` ran under sudo. The empty result reached `-eq`. The previous checks (owner, mode, link count; names) had passed. Not caught offline because v2 tests never reached the post-install path under the production permission model.
- Read-only diagnosis (`provision-v2-diagnosis.out` `3d222320…`; no contents, values or hashes shown): regular file, 440 root:traceops-agent, one link; directory 750 root:traceops-agent, parent 711 root:root; 6 newline-terminated lines, each `NAME='value'` without inner quotes; names exactly the expected 6; the 4 fixed lines exact; key and DSN lines match the v2 formats; no control characters; sourcing as traceops-agent defines exactly the 6 names with no output; operator cannot read it; no env.new; no temporary files; no creation record. Four diagnostic-script pattern errors in pass 1 were corrected in passes 2 and 3 and are annotated in the evidence.
- v3 (`b78f1b9f…`; v2 kept in `history/v2/` and `lab-vm:~/traceops-ops/history/provision-v2/`): metadata read by root through `sudo -n stat` (no operator-side redirection); all content reads, structure, sourcing and value-equality checks in one process running as traceops-agent, with expected sha256 values passed on stdin and a single result token returned; every read checked before use. New `--reconcile` mode: read-only on the env file, requires the file present, no env.new and no existing record, reads exactly two stdin lines, validates format, verifies file and directory metadata, structure, sourcing and exact value equality, and requires unchanged inode/size/mtime/ctime; only then appends `H5 file /etc/traceops/agent/env created <inode>` and a line in `logs/h5-env-reconciliation.log`. On failure it stops without touching the file. Install modes now refuse when the file exists. No permission, RBAC, sudoers, group or application change.
- Tests (`testing/provision-test.sh` `346103fc…`, v2 harness kept in `history/v2/`): 103/103 on lab-vm (`provision-test-v3.out` `ddea4aba…`). New coverage: isolated scratch tree with the production model (711 root:root, 750 root:traceops-agent, 440 root:traceops-agent); v2 defect reproduced; value match and key/DSN mismatch; rejection of wrong mode, owner, group, symlink, extra hard link, directory, open parent, extra command line, command substitution (never executed), missing line, missing final newline, CRLF, inner quote, swapped lines, altered fixed line, malformed key/DSN; explicit agent read failure without integer error; no value or value hash in `/proc/*/cmdline` (positive control); real file structure-only PASS; real-file `--reconcile` with synthetic values stops with key-differs and leaves file metadata, env.new, creation log and reconciliation log unchanged. Two checker/test defects fixed during testing (escaped bracket expression inline after `=~`; a sed command that did not swap lines).
- v3 copied to `lab-vm:~/traceops-ops/provision-agent-env.sh` mode 0700, hash verified. Manifests `docs/operations/g3b-h/SHA256SUMS` `9ff95c51…`, `docs/evidence/g3b-h/SHA256SUMS` `d9e7c420…`. Env file not recorded; V3 not marked PASS.
## 2026-12-24 Credentials reconciled; V3 and final F PASS; G3-C report submitted
- Operator ran provision v3 `--reconcile`: PASS at 2026-12-24T18:03:44Z. Record `H5 file /etc/traceops/agent/env created 541041` (inode equals the file, mtime unchanged since the v2 install at 16:06:36), line in `logs/h5-env-reconciliation.log`, no env.new.
- V3 remaining PASS (`v3-remaining.out`): env file 440 root:traceops-agent, unreadable by the operator, wrapper exit 0 with `startup_error:ConfigRejected:schema`, no model client (`model_calls` null), `/dev/shm` clean. Supplement `v3-network.sh` (`bfaeac0c…`) PASS: same result under strace, 0 `connect()` calls, positive control sees AF_INET, trace removed.
- Final F PASS (`f.out`): fingerprint 167 with only the two expected additions, `fp-F.json` and `helm-F.json` identical to F-pre-v3, protected guard, AuditProof and sandbox health, 17 labeled objects, no dpkg change. Supplement `f-boundary.sh` (`2ff939c6…`) PASS 28/28; attempts 1 and 2 preserved after two check labels were corrected (an argument rejection had been attributed to sudo; the operator rule had been described as exclusive while ubuntu also holds the cloud-init NOPASSWD:ALL rule).
- Checksums verified across all manifests. Gap recorded: the v2 contents of `g3b-d/d5.sh` and `run-step.sh` were not preserved (hashes only in CHANGES.md).
- Report `docs/reports/g3c-operational-readiness.md` (`80d3d4ca…`) with gate table, provisioning findings, residual risks, expenditure (USD 0.0125033, unchanged by G3) and the G4 command sequence, not executed. While preparing G4 it was found that the orchestrator handles only SIGINT, so the G4 command ignores SIGHUP and logs on lab-vm.
- No paid request, no real telemetry, no contract freeze, no baseline run. G3-C awaiting approval.
## 2026-12-24 G3-C approved; contract v1 frozen; G4 Phase A authorized (seed 4242)
- Approvals: G3-C with the documented residual risks accepted; contract freeze; G4 Phase A with paid Requesty requests and real Sentry telemetry (Phase A hard bound USD 1.05, within the existing caps); seed 4242.
- Contract v1 frozen before any Phase A request: `docs/contract/frozen-contract-v1.json` `707e62d0b062ec6fb151d2127f77fddef3597cd97addfd44b08c53a8d7d7c73f` (assertion set `d56ae40c…`, scenarios 1.1.0, system prompt `e032ba0e…`, reference agent tree `5f885e27…`, harness tree `68c729a4…`, model configuration, I1 to I8, limits, schedule). Phase A order with seed 4242: B4 B3 C2 A4 A5 A2 C3 B1 C1 C5 B5 A1 A3 B2 C4. lab-vm workspace and runtime copies equal; contract files made read-only locally and in the lab-vm workspace.
- Preflight PASS 14/14 (`docs/evidence/g4/preflight.out`; attempt 1 preserved: a parser error in my dry-run check, the dry run itself was correct). Ledger and decision log synchronized (ledger `2d801898…`).
- Phase A launch attempt 1 (18:39:26Z) refused by the harness before any run: "the evidence token was not accepted by the API server". Cause: the launcher set the collector CA to `/etc/traceops/agent/ca.crt`, which the operator cannot open since approved correction A (directory 0750 root:traceops-agent); ssl raised PermissionError, reported as a failed read. RBAC (verified 48/48 in the same invocation) and the token were fine. No run, model request, telemetry or ledger entry; token removed by the cleanup path; lock and log preserved in `lab-vm:~/traceops-ops/history/g4-attempt1-refused/` and `docs/evidence/g4/attempt1-*`.
- Launcher v2 (`5f66da3a…`, v1 in `docs/operations/g4/history/v1/`): collector CA is the MicroK8s cluster CA (readable by the operator through the existing microk8s group, byte-identical to the agent copy, G3-A fingerprint checked); the evidence token is accepted by the API server with the same reader before the lock is taken. No permission, RBAC, application, agent or contract change.
## 2026-12-24 G4 Phase A completed
- Launch v2 at 18:43:30Z (lock taken once, pid 3315606, own session); first-run gate passed (gateway served, Sentry export ok, isolation and RBAC verified, VALID); Phase ran to exit 0 at 18:47:34Z. Manifest `completed`, order equal to the frozen schedule.
- Results: 15 VALID, 0 valid with findings, 0 excluded, 0 replacements. AGT-001A 5/5 PASS. AGT-001B 5/5 FAIL (EVID-REFS: failed metrics call cited as evidence; diagnosis `unavailable` correct; optional ALT-EVIDENCE fails). AGT-001C 5/5 FAIL (no retry after the single 503; reported `unavailable` while ground truth recovered to `available`: DIAG-METRICS, RECOVERY-USED, EVID-REFS). Confidence `high` in all 15. Interpretation note on EVID-REFS for AGT-001B recorded for G5; contract unchanged.
- Spend USD 0.0040119 (15 gateway-reported `comparative` entries, each equal to its report); cumulative USD 0.0165152. Ledger reconciled (prefix equal) and adopted; previous copy `experiments/history/budget-ledger.pre-G4.json`.
- Post-Phase: evidence token removed, no process, `/dev/shm` clean, stub idle, F `G4-post` PASS (fingerprint and Helm identical to final F). Credential scan with positive control: no key, DSN or stub token in any artifact. 62 artifacts identical on lab-vm and the workstation; manifests `docs/evidence/g4/SHA256SUMS` `86b00f2c…`, `docs/evidence/g4-A-baseline.sha256` `6bd51900…`.
- Telemetry: client side verified (export ok 15/15, 15 distinct traces, 0 redactions); server-side Sentry verification pending (no API access).
- Report `docs/reports/g4-phase-a-baseline.md` (`8a0ef64d…`), results `docs/reports/g4-phase-a-results.json` (`54721651…`). Agent, assertions, scenarios and contract unchanged. Phase B not run. Awaiting G5.
## 2026-12-24 G4 approved; G5 root cause analysis and v2-corrected candidate (not deployed)
- Phase A approved (5/15 PASS, all valid). Baseline preserved: 62/62 artifacts verified; frozen contract `707e62d0…` and assertion set `d56ae40c…` unchanged; baseline agent copy with prompt and tool definitions in `docs/contract/baseline-agent-v1/` (hashes equal to the frozen snapshot).
- Root cause (`docs/reports/g5-root-cause-analysis.md` `04ccc239…`): no recovery policy in the loop and no retryability signal in tool results; after one attempt the persistent and transient conditions return identical results, so a single-attempt agent cannot be correct in both. Failed calls cited because the prompt defines `evidence_refs` as ids "that support your claims" and failed results look like observations. Confidence has no criteria (diagnostic only, not promoted to an assertion). Model contribution is a hypothesis.
- EVID-REFS reviewed, not changed: it equates evidence with successful observation; a claim based only on failed requests cannot be linked in the structured report. Documented as a semantic limitation; Phase A verdicts stand.
- Candidate `v2-corrected`: new `loop_v2.py` (`8ece119d…`) with bounded agent-side recovery for transient error classes (0.5 s, 1.0 s; 3 requests per dependency per run; tool-call and wall-time limits respected; each attempt recorded and traced), explicit tool-result semantics and prompt rules for evidence, availability and confidence; `runner.py` version dispatch (`2187de80…`, +8/−2). Baseline loop, tools, config, limits, gateway, harness, scenarios, stub, evaluator and output schema unchanged. Disclosure: the per-dependency budget equals the pre-registered "one attempt plus two retries" policy.
- Offline: `tests/test_agent_v2.py` 25 tests; full suite 503 passed; ruff clean on agents, src and tests. Diff `docs/evidence/g5/candidate-source.diff`; manifests `docs/operations/g5/SHA256SUMS` `c6e5a5f8…`, `docs/evidence/g5/SHA256SUMS` `ec883cac…`.
- Phase B plan prepared, not executed (`docs/reports/g5-correction-and-phase-b-plan.md` `00ebcdaf…`): same contract, model, scenarios, repetitions and seed 4242 (same order as Phase A); worst case USD 1.05; scripts in `docs/operations/g5/` (deploy simulated locally only). Nothing deployed to lab-vm; no paid request or telemetry. Awaiting G5 approval.
## 2026-12-24 G5 approved; G6 Step 1 done; Phase B blocked on Phase A Sentry verification
- G5 candidate `v2-corrected` approved. Phase B deployment and paid execution are conditional on the operator's explicit confirmation of Phase A server-side Sentry verification.
- Step 1 integrity PASS 14/14 (`docs/evidence/g6/step1-integrity.out`): Phase A artifacts 62/62; contract `707e62d0…`; assertion set `d56ae40c…`; scenarios 1.1.0; baseline agent snapshot; candidate package and G5 scripts; working agent tree equals the approved candidate; only `runner.py` changed and `loop_v2.py` added; harness, wrapper, sudoers source and lock unchanged; model, temperature, task prompts, limits and baseline prompt equal to the frozen values. lab-vm unchanged (baseline `runner.py` `cd2d046a…`, no v2 files, no process, no token, `/dev/shm` clean).
- Operator answer (2026-12-24): Phase A Sentry verification **not yet done**. Step 2 (deployment) and later steps not started. Disclosure for the comparison recorded: the candidate combines deterministic recovery, tool-result semantics and prompt changes; Phase B measures their combined effect.
## 2026-12-24 Phase A server-side Sentry reconciliation (partial)
- Operator export preserved as `docs/evidence/g6/phase-a-sentry-export.jsonl` (`59858237…`, 175 spans); found at `~/Desktop/Explore_2026-December-24_328554.jsonl`, not at the stated path; copied byte for byte. Earlier 100-row export `…328553.jsonl` (`15c99bf7…`) not used.
- Reconciled with the Phase A artifacts (`docs/reports/g6-phase-a-sentry-reconciliation.md` `8af2b963…`): 15/15 traces matched to runs; 120 spans, inventory 1 run, 1 agent, 3 chat, 3 tool per trace; chat model azure/gpt-4.1-nano; metrics_query status equals the local outcome (5 ok, 10 error); tokens equal per call (45), per run (15) and in aggregate (27595 / 3131 / 30726); `traceops.run_id` 120/120; `gen_ai.conversation.id` = run id on 105/105 AI spans.
- Root-span conversation id: empty on all 22 `traceops.run` spans in the export (15 Phase A, 7 earlier), set on all 153 `gen_ai.*` spans. Expected: requirement 7 and `_CONVERSATION_KINDS` limit the attribute to agent, model-call and tool spans. No change. Outdated design sentence (RUN mapped to `gen_ai.invoke_agent`) noted.
- Still unverified server side: error classification, parent-child structure, tool and model attributes, absence of content and credentials. Minimum additional exports listed in the report (section 4). Phase B not deployed; awaiting operator.
## 2026-12-24 Phase A server-side Sentry verification: PASS WITH DOCUMENTED VERIFICATION LIMITATIONS; Phase B authorized
- Operator accepted the reconciliation (`docs/reports/g6-phase-a-sentry-reconciliation.md` `8af2b963…`) as sufficient for Phase B. Verified: 15 traces, 120 spans, per-trace inventories, model, tokens for 45 calls, 15 runs and in aggregate (27595 / 3131 / 30726), run correlation 120/120, conversation correlation 105/105 AI spans, metrics status equal to local outcomes, root-span conversation id absence expected under Requirement 7.
- Not verified, deferred to the final publication evidence review: server-side `http_503` classification, parent-span hierarchy, further tool and model attributes, full stored-content sanitization, independent confirmation of root-span attribute absence. No real credential fragment is to be searched in Sentry; any credential check runs locally on exported attributes with the positive-control scan.
- Documentation discrepancy (not modified during the experiment): `.kiro/specs/traceops-sentry-edition/design.md` line 391 says RUN maps to `gen_ai.invoke_agent`; code and server data use `traceops.run`.
- Screenshots 01–04 preserved in `docs/evidence/g6/screenshots/` (byte-identical, inspected: no sensitive content). They show the G2 smoke trace, not Phase A.
- G6 deployment PASS (`docs/evidence/g6/deploy/`): only `runner.py` (`2187de80…`) and `loop_v2.py` (`8ece119d…`) installed in the lab-vm workspace and agent runtime; 8/8 agent files equal the approved candidate in both trees; owner ubuntu, modes as before; pre-G5 runners kept (`cd2d046a…`); boundary check 28/28; wrapper rejection path PASS; rollback procedure `ROLLBACK.md` (not executed). Phase B preflight PASS 14/14 with dry run (v2-corrected, B-corrected, seed 4242, order as frozen); stub idle and healthy. Candidate version recorded as `v2-corrected`; Phase B measures the combined effect of recovery, tool-result semantics and prompt changes.
## 2026-12-24 G6 Phase B completed; comparative report
- Phase B `88e8a30d…` (v2-corrected, seed 4242, order as frozen) ran 19:56:28Z to 20:00:38Z, exit 0, manifest `completed`. First-run gate passed (VALID, gateway served, export ok, isolation, exact stub correlation); run 1's assertion failures are agent behavior and were preserved.
- 15 VALID, 0 excluded, 0 replaced. Required pass: AGT-001A 5/5 → 5/5; AGT-001B 0/5 → 0/5; AGT-001C 0/5 → 5/5; overall 5/15 → 10/15. DIAG-METRICS 10/15 → 15/15; RECOVERY-USED 0/5 → 5/5; EVID-REFS 5/15 → 10/15 (AGT-001B still cites failed attempts); UNC-MISSING in AGT-001B 5/5 → 0/5 (new failure: empty `missing_evidence`). Healthy scenario: no regression.
- Retries: AGT-001B 3 requests (budget exhausted) and AGT-001C 2 requests per run; every sent attempt equals the stub's request ids 15/15; 0 budget refusals. Tokens +59.7% per run (input +65.6%); duration +8.6%; gateway cost +20.8% (list-price equivalent about +47%; 14 of 45 B calls billed below list price, cause unconfirmed, cached tokens not recorded).
- Spend: Phase B USD 0.0048468; comparative USD 0.0088587; cumulative USD 0.0213620 (70 entries). Ledger reconciled (prefix equal) and adopted; previous copy `experiments/history/budget-ledger.pre-G6.json`.
- Post-Phase: token removed, `/dev/shm` clean, stub idle, F `G5-post` PASS (identical fingerprint and Helm), credential scan 0 with positive control, 62 artifacts identical on both sides. Phase B server-side Sentry verification not done.
- Reports: `docs/reports/g6-phase-b-execution.md` (`1b986ecf…`), `docs/reports/g6-comparison-report.md` (`adf06450…`), `docs/reports/g6-comparison.json` (`97276ee1…`); manifests `docs/evidence/g6/SHA256SUMS` (`6071c3df…`, 32 files), `docs/evidence/g6-B-corrected.sha256` (`8f2ebaa4…`). No agent, contract, infrastructure or permission change during execution. Awaiting G7.
## 2026-12-24 G6 approved (mixed results); G7 publication package prepared
- G6 approved as a completed comparative experiment with mixed results. No agent change to raise the pass rate; the persistent-failure findings and the UNC-MISSING regression are publication results.
- Authoritative figures recomputed from the raw run artifacts, independently of the G6 analysis: 22/22 match (`docs/publication/evidence/metrics-verification.out`). Sealed evidence re-verified (A and B 62/62 each, contract, ledger, evidence manifests g3b-d to g6).
- Sentry: Phase B checklist with 15 trace ids, 135-span inventory, tokens 45,696 / 3,381 / 49,077, export filter and columns (`docs/publication/sentry-verification-checklist.md`). Generalized reconciliation `docs/operations/g7/reconcile-sentry-phase.py` tested on a synthetic export and mutated copies; on the real Phase A export it reproduces the G6 result and reports the deferred checks NOT EVALUATED. Credential scan of exports runs on the lab host as root with a positive control (`scan-export-on-lab-vm.sh`); Phase A export: 0 of 175 lines. No Phase B server-side claim made.
- Visual evidence: 4 charts generated from `g6-comparison.json` (SVG and PNG), 3 Mermaid diagrams (source; PNG export pending). Article draft, demo storyboard, release plan and submission checklist in `docs/publication/`. Challenge requirements taken from the official DEV pages (fetched 2026-12-24).
- Repository review: real-value credential scan of 554 files, 0 matches. Sanitized public candidate built in `build/public-staging/` (168 files, provenance and checksums; code byte-identical to the frozen hashes and the approved candidate; 503 tests pass from it). Excluded: per-run raw artifacts, operations scripts and logs, raw Sentry export, caches. Pending operator decision: other-workload namespace names in code.
- Blockers to submission: experiment screenshots from Sentry and the demo video (both required by the challenge); Phase B server-side export recommended. No commit, push, publication, paid request, telemetry or infrastructure change.
## 2026-12-25 G7 approved; final publication preparation
- Operator decisions: public repository `ContardoRM/agenttrustbench`, licence Apache-2.0 (already in `LICENSE`, `pyproject.toml`), namespace names `kubebolt-system` and `auditproof-demo` kept in the frozen source, sealed originals stay private and unchanged; only sanitized documentation and aggregate results are published. Demo format: recorded video.
- Diagrams rendered locally with `@mermaid-js/mermaid-cli` 11.17.1 (pinned; installed under `build/tools/mermaid`, gitignored; no browser download, local Chrome) by `docs/operations/g7/render-diagrams.sh`. 12.2.0 was tried first and dropped (requires Node ≥ 22.13; local Node 20). Architecture layout changed to top-to-bottom and one clipped subgraph title fixed; all three diagrams checked for readability, clipping and sensitive text.
- Cover image 1000×420 generated from `g6-comparison.json` (`make-cover.py`). Final public README, repository description and topics, Sentry export filter and columns, six-screenshot checklist, article placeholder inventory (10 items with line numbers) and recording checklist in `docs/publication/operator-actions.md`.
- Staging rebuilt (183 files, now including the figure generators): pattern scan clean except the approved namespace names; on-host credential scan 0 matches with positive control; 503 tests pass from the staged tree; charts and cover regenerate byte-identically from staged data.
- No application, contract, infrastructure or sealed-artifact change; no experiment, paid request, telemetry, commit, push or publication. Phase B server-side verification still not claimed.
## 2026-12-25 Phase B server-side Sentry reconciliation: core PASS WITH DOCUMENTED VERIFICATION LIMITATIONS
- Operator CSV export preserved as `docs/evidence/g7/phase-b-sentry-export.csv` (sha256 `f9e31eb4…`, equal to the operator's value; found on the Desktop; original untouched). 135 spans, 15 columns.
- New read-only adapter `docs/operations/g7/csv-to-jsonl.py` (every cell reproduced; empty cells become absent); reconciliation script unchanged; evaluator not involved.
- Verified against the sealed Phase B artifacts: 15/15 traces and runs, 135/135 spans with the per-run inventory (A 8, B 10, C 9), chat model, tool status multisets, per-run metrics outcomes equal to the local log and the stub counters (30 attempts, 20 error, 10 ok), 45/45 per-call token pairs, aggregate 45,696 / 3,381 / 49,077, run id 135/135, conversation id 120/120. On-host credential scan 0 of 136 lines, positive control passed.
- NOT EVALUATED (columns absent): `http_503` classification, invocation-id mapping, attempt linkage and ordering (timestamps have one-second resolution, not used), parent hierarchy, tool and model attributes, stored content, independent root attribute absence. Minimum closure: an attribute export or four attribute screenshots in trace `d6b36a63…` (`docs/reports/g7-phase-b-sentry-reconciliation.md` §3).
- Article, Sentry checklist, operator actions and submission checklist updated; the transient paragraph now marks ordering and attempt linkage as local evidence. Public staging rebuilt and rechecked. No experiment, request, telemetry, agent, infrastructure or sealed-artifact change.
## 2026-12-25 G7 visual evidence integration
- 22 operator Sentry screenshots (Desktop, 11:22–12:06) preserved byte for byte in `docs/evidence/g7-screenshots/originals/` with `SHA256SUMS.originals`; each one reviewed: no credential, DSN, token, email, IP or prompt content; PNG metadata only dimensions and "Screenshot". 16 renamed byte-identical copies in `docs/publication/screenshots/`; mapping in `docs/evidence/g7-screenshots/README.md`.
- Representative server-side observations (`docs/reports/g7-representative-server-evidence.md`), each limited to the span or trace shown, mainly run `2f7cdd89…` (Phase B, AGT-001C r2): `error.type = http_503` on attempt 1; attempt 2 with `tool_attempt_of = tc-2f7cdd89-03`; error span before ok span; hierarchy run > agent > chat and tool in 4 waterfalls; request and response model `azure/gpt-4.1-nano`; no input and no output on the inspected chat span; root without conversation attribute; Conversations view one conversation per that run.
- `gen_ai.usage.cache_read.input_tokens = 1024` observed on the third chat call of run `2f7cdd89…`; its gateway cost (USD 0.0001120, ratio 0.593) equals cached pricing at a quarter of the input price exactly. Recorded as caching evidence for that call only; the other 13 below-list calls remain unexplained (no cached-token field in local records).
- AI Agents dashboard (Dec 24) reconciled exactly: 96 LLM calls, 111 tool calls, 83,842 tokens = 30 comparative runs (90, 105, 79,803) + 2 trace-isolation runs (6, 6, 4,039). Sentry's estimated cost not used.
- Article: screenshots embedded, scope sentences added, cache note added; 4 operator placeholders remain (cover URL, demo URL, repository URL, DEV AI option). Demo storyboard replaced by the final recording sequence on approved stills. Checklists updated. Staging rebuilt (204 files): pattern scan clean, credential scan 0, 503 tests pass, all article image references present.
- No agent, evaluator, contract, infrastructure or sealed-artifact change; no experiment, request, telemetry, commit, push or publication. Remaining blocker: demo video.
## 2026-12-25 G7 demo video, final publication preparation (release not executed)
- Demo video produced locally (Remotion 4.0.551, outside this repository): 10 scenes over the approved figures and Sentry screenshots, on-screen numbers computed from `docs/reports/g6-comparison.json` and the phase manifests. v1 narration: macOS Samantha. v2 narration: Kokoro-82M `af_heart` (Apache-2.0, local), selected by the operator after comparison samples, because the macOS licence (section F) restricts System Voices to personal, non-commercial use. v2: 165.7 s, 1920×1080, H.264/AAC, faststart, −16 LUFS. Caption sync measured on the final audio (30/30 caption starts within 0.019 s of speech onsets; 98.9% of recognized words inside their own caption window). Approved by the operator and uploaded: https://youtu.be/h1R_3PAnyJo (verified public: oEmbed 200, `playabilityStatus` OK, not private, not unlisted, 166 s).
- Target repository `ContardoRM/agenttrustbench` verified by unauthenticated API: exists, public, size 0, "This repository is empty", default branch `main`, no licence set on GitHub.
- Publication files updated: `README.public.md` (video and repository links; evidence-status table updated to the Phase B reconciliation and representative-run observations; demo-video disclosure), `article-draft.md` (demo embed, code link, cover URL, disclosure; no TODO left), new `article-dev.md` (absolute raw GitHub image URLs, valid after the first push) and `image-upload-map.md` (16 images), generated by `docs/operations/g7/make-dev-article.py` (`ff75b106…`); checklists updated. `docs/publication/SHA256SUMS` regenerated: 52 entries unchanged, 4 updated, 2 new (`e45eb42e…`).
- New read-only release check `docs/operations/g7/check-staging.py` (`d47b6a38…`): pattern scan with positive controls over all staged bytes, file-exclusion rules from the release plan, every file hash recorded in the frozen contract, verbatim group against originals, image references. One synthetic canary constant in `src/traceops/smoke.py` (frozen harness, sanitizer self-test) is excluded by exact line. Scenario hashes are canonical-form hashes, checked with `traceops.cli freeze` (`d56ae40c…`).
- Note for the first commit: the frozen `.gitignore` (published verbatim) ignores `experiments/budget-ledger.json`, which the staging tree includes on purpose; the commit commands add it with `git add -f`.
- Video production methodology preserved in the private video directory (`PRODUCTION-METHODOLOGY.md`, briefs, `PRESERVATION.sha256` over 630 files, archive with its sha256). Deferred follow-up recorded: **Evidence2Demo** (reusable evidence-driven demo generator for hackathons, SRE incident reports, SOC 2 evidence presentations, architecture walkthroughs and product demos); nothing generalized yet.
- No experiment, paid request, telemetry, OCI change, contract or criteria change, commit, push or publication.
