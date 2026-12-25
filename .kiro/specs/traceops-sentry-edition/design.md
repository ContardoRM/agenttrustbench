# Design Document: TraceOps Sentry Edition (Phase 1)

## Overview

TraceOps (working name, see Naming) is an open-source, vendor-agnostic reliability testing framework for AI agents that investigate infrastructure incidents. The Phase 1 "Sentry Edition" is the smallest vertical slice that (a) is a credible foundation for the long-term framework and (b) satisfies the Sentry Agent Tracing Challenge.

The slice runs a deliberately simple **reference agent** against a controlled incident family (**AGT-001**, three variants), collects **independent ground truth** from the test environment, evaluates the agent with **deterministic assertions**, and uses **Sentry Agent Tracing** as the primary tool to find, explain and validate a reliability or efficiency defect. The baseline is captured before any correction.

Primary question: *Can we trust an AI agent to investigate an infrastructure incident when its tools, telemetry or dependencies fail?*

### What is real and what is simulated

The experiments run on the real OCI MicroK8s laboratory. The incident is simulated on purpose.

| Dimension | Classification in reports |
|---|---|
| Infrastructure execution (MicroK8s, node, workload, namespaces) | **Real** |
| Fault injection (metrics endpoint failure) | **Controlled injection** into a disposable service. The `metrics-stub` is a simulated metrics provider. It is **not** the kubelet or cAdvisor endpoint and is never described as such. |
| Agent behavior (decisions, tool calls, retries) | **Real** |
| LLM requests (Requesty gateway) | **Real** |
| Sentry telemetry | **Real** |
| Unit-test fixtures and in-process fakes | **Synthetic**, stored only in `tests/fixtures` |

Evidence observed on the sandbox is `REAL_INTEGRATION` even though the fault was induced on purpose. Only fixtures and in-process fakes are `SYNTHETIC_FIXTURE`.

### Verified external constraints (Sentry Agent Tracing Challenge)

Verified on 2026-12-23 from the official challenge page, the contest rules, the general contest rules (updated Dec 16, 2026) and the Sentry docs.

| Topic | Verified fact | Source |
|---|---|---|
| Entry period | Dec 9, 2026 09:00 PST to **Dec 27, 2026 23:59 PST**. Winners announced Jan 7, 2027. | [Contest rules](https://dev.to/page/sentry-2026-12-02-contest-rules) |
| Deadline in Chile | 23:59 PST (UTC-8) is **Dec 28, 04:59 America/Santiago**, assuming Chile summer time (UTC-3). The DST assumption is not verified. All plans use Dec 27 as the deadline. | Calculation |
| Deliverable | A published DEV post using the submission template, tagged `#sentrychallenge` (the template also tags `devchallenge`). | [Challenge page](https://dev.to/challenges/sentry-2026-12-02) |
| Instrumentation | Agent traces in Sentry including **model calls, tool calls and token usage**. Naming Sentry or showing its logo does not count. | Contest rules |
| Write-up | Use traces to show setup, performance (latency, tokens, cost), what went wrong and how it was debugged and fixed. | Contest rules |
| Evidence and demo | Sentry traces and screenshots in the post. A video or a working link showing the agent running. | Contest rules |
| Judging | Meaningful use of Sentry Agent Tracing; how clearly the traces are explained; originality and creativity. | Contest rules |
| Entries | One entry per participant. 18+. English required for prizes. A public repository is not required. | Challenge page |
| Eligibility (general rules) | Open to individuals who are DEV Members, are 18 or older, and are not residents of the listed jurisdictions. **Chile is not on the excluded list** in the version updated Dec 16, 2026. Brazil is excluded, which does not affect this participant. | [General rules](https://dev.to/page/official-hackathon-rules) |
| Originality (general rules) | The entrant warrants that the Entry is original and that **development was started during, and not prior to, the Entry Period**. Entries that violate the entrant's employer policies are ineligible. | General rules |
| Existing code | Reuse of open source is allowed if changes are significant. Non-trivial prior work must be credited. | Challenge page FAQ |
| AI assistance | Allowed. | Challenge page FAQ |
| Cost | The free Developer plan includes Agent Tracing with one user. | Challenge page |
| Bonus | Using Conversations, finding broken tool calls, spotting wasted tokens. | Challenge page |

Consequences for this project: no code from earlier projects is reused (Requirement 18.9). The participant status checks (DEV Member, employer policy) are recorded in the Decision Log before publication (Requirement 18.10). These checks are the participant's responsibility and are not verified by TraceOps.

### Verified Sentry capabilities

From the [Python Agent Tracing docs](https://docs.sentry.io/platforms/python/agent-tracing/), [manual instrumentation](https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/), [OpenAI integration](https://docs.sentry.io/platforms/python/agent-tracing/openai/), [naming](https://docs.sentry.io/product/agents/naming/) and [model costs](https://docs.sentry.io/product/agents/costs/):

- Python SDK 3.x is span-only (no transactions) and streams spans. `data_collection["gen_ai"]` controls capture of prompts and responses (inputs and outputs separately). PyPI reported `sentry-sdk` 3.1.0 at check time.
- The OpenAI integration is enabled automatically when the `openai` package is installed. It instruments `chat.completions.create`, `responses.create` and `embeddings.create`. Plain model calls produce LLM spans only. The Agents Dashboard lists agent runs that come from an `invoke_agent` span, so an agent loop without a supported framework must be wrapped in a manual `gen_ai.invoke_agent` span.
- Manual spans: `gen_ai.invoke_agent` parent, `gen_ai.chat` and `gen_ai.execute_tool` children. Documented attributes include `gen_ai.operation.name`, `gen_ai.agent.name`, `gen_ai.tool.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` and `gen_ai.conversation.id`.
- Cost: Sentry computes cost from token counts and a model name that must match a model known to models.dev or OpenRouter. **Unknown model names produce cost zero.** Sentry documents `gen_ai.cost.total_tokens` as a Sentry extension in USD. When it is set, Sentry preserves the provider values and does not replace them with its own estimate. It is **not used** in this design until verified and approved (Requirement 22.6).
- Conversations require the same `gen_ai.conversation.id` on all AI spans of a session.

- Tool errors are documented: set the `execute_tool` span status to `error`, set `error.type` and `sentry.status.message`. Tool arguments and results are documented as `gen_ai.tool.call.arguments` and `gen_ai.tool.call.result`. Marking failed tools this way populates the Tool Errors widget.
- Version facts read from PyPI on 2026-12-23: `sentry-sdk` 3.1.0 (released 2026-12-10, lists Python 3.12) and 2.78.0 as the latest 2.x (2026-12-09). `openai` 3.76.1 was released today and lists Python 3.12. The OpenAI SDK 3.x uses HTTPX2 and documents `DEFAULT_MAX_RETRIES = 2`.

**Not verified** (covered by the Sentry SDK Verification Plan below, to be executed only after implementation approval):

- Whether auto-instrumentation records spans correctly when the OpenAI SDK `base_url` points to Requesty and the SDK runs on HTTPX2.
- Whether Requesty provider-prefixed model IDs (for example `azure/gpt-4.1-nano`) match Sentry's pricing database. If not, Sentry shows cost zero. That zero is not evidence that the request was free.
- Compatibility between the chosen `openai` version and Sentry's OpenAI integration (Sentry documents OpenAI 1.0+).
- Whether logging works on SDK 3.x (the project onboarding note requires 2.68.0 or higher).
- The behavior of `gen_ai.cost.total_tokens` in the product (see Usage and Cost Normalization).

### Sentry project configuration (provided)

Organization `sre-labs`, project `traceops-ai`, platform Python. Error monitoring, logging and tracing enabled. Profiling disabled. Application metrics disabled. The project name is **not** renamed until the final public name is approved. The DSN is read from the environment variable `SENTRY_DSN` and is never written to a file, log, report or span. The trace sample rate is configurable through `TRACEOPS_TRACES_SAMPLE_RATE` and defaults to `1.0` during controlled experiments.

## LLM Gateway (Requesty)

Verified on 2026-12-23 from [Requesty docs](https://docs.requesty.ai/llms.txt), [cost tracking](https://docs.requesty.ai/features/cost-tracking), [analytics headers](https://docs.requesty.ai/features/analytics-headers), [spend limits](https://docs.requesty.ai/features/api-limits) and [fallback policies](https://docs.requesty.ai/features/fallback-policies), plus the public model list at `GET https://router.requesty.ai/v1/models` (840 entries, read without authentication).

| Topic | Finding | Consequence |
|---|---|---|
| Access | OpenAI SDK with `base_url=https://router.requesty.ai/v1` and a Requesty API key. | Matches the approved plan. |
| Model IDs | `provider/model` pins a provider. **Bare names are managed policies** that choose the provider and fail over automatically. `policy/<name>` selects a routing policy. | Experiments use provider-pinned IDs. No policy, so no hidden failover. |
| Gateway retries | Fallback policies retry with exponential backoff (500 ms to 4 s, 1 to 5 retries per model) and fail over to the next model. | Using a pinned model and no policy avoids gateway-level retries. Whether a plain pinned request is ever retried by the gateway is **not documented**, so it is reported as unobservable (Requirement 20.4). |
| Per-request cost | Chat responses include `usage.cost` in USD by default (non-streaming). | Independent cost source recorded per request. Streaming is not used. |
| Tagging | `X-Requesty-*` headers and a `requesty` request metadata block (`trace_id`, `user_id`, `tags`) are stored and usable as analytics dimensions. Headers are stripped before the provider. Docs warn not to place sensitive data in them. | Tag requests with agent, version, experiment and Run_ID only. |
| Spend limits | Per-API-key monthly spend cap. When reached, new requests for that key are blocked. | The user sets a cap of USD 5 on the dedicated key. This is a user action. |
| Usage API | Management API key usage and org usage need keys with manage permissions. The experiment key is non-admin. | TraceOps does not use the Management API. Reconciliation uses a dashboard CSV export that the user provides. |
| Logs | Docs state there is no Logs API or trace export yet. | Gateway-level retries and per-request logs are visible only in the dashboard, manually. |
| Pricing | Provider list price plus a 5% service fee. | Costs below include the 5% fee. |
| Structured output | Supported on many models (`supports_output_json_schema`). | Final report requested as JSON schema output where the model supports it, otherwise as a final tool call. |

### Model candidates (smoke test pending, then pinned)

Approved smoke-test candidates: `azure/gpt-4.1-nano` and `openai/gpt-4.1-mini`. The other rows are context from the public catalog on 2026-12-23 and are **not** candidates unless the user adds them. All listed models report tool calling and JSON schema output support, `data_used_for_training: false`. The selection protocol is in the Model Smoke-Test Plan below.

| Candidate (pinned ID) | Input / output per 1M tokens | Reasoning | Open weights | Comment |
|---|---|---|---|---|
| `azure/gpt-4.1-nano` | $0.10 / $0.40 | no | no | **Recommended primary.** Non-reasoning, so token accounting and latency are simpler. Retention 0 days in catalog. |
| `google/gemini-2.5-flash-lite` | $0.10 / $0.40 | no | no | Equivalent price. Alternative if the primary fails the smoke test. |
| `deepinfra/deepseek-v4-flash-0424` | $0.10 / $0.20 | yes | yes | Open-weight option. The challenge page notes open-weight projects fit well. Reasoning tokens complicate accounting. |
| `openai/gpt-4.1-mini` | $0.40 / $1.60 | no | no | Step-up if small models cannot call tools reliably. |

The catalog does not tell whether a model supports a fixed `temperature` or how reliably it calls tools. The smoke test (task 3.6) checks tool calling, structured output, `usage.cost` presence and determinism of `temperature=0` behavior over 3 calls. The model is selected **before** Experiment A, using only the smoke test, and is then fixed for the whole matrix (Requirement 19.4 and 19.11). Prices and the model list may change and must be re-read on the day of selection.

### Cost estimate (not a measured result)

Assumptions: 5 to 12 model calls per run, 2k to 4k input tokens per call, rising with context. Roughly 10k to 40k tokens per run. Planned usage: 30 matrix runs plus about 40 development and smoke runs, so about 70 runs and 0.7M to 2.8M tokens, mostly input.

| Model | Estimated total including 5% fee |
|---|---|
| `azure/gpt-4.1-nano` | about USD 0.1 to 0.5 |
| `openai/gpt-4.1-mini` | about USD 0.5 to 2.0 |

Both fit the USD 5 budget. Protection layers: Hard_Limits per run, an experiment cost cap (proposal USD 2.00 for the 30-run matrix, adjustable at G1) and the key's monthly cap of USD 5. The "no automatic top-ups" setting is an account setting that TraceOps cannot verify.

## Assessment of the Concept

**Strengths**

- "Can we trust an agent when its tools fail" is specific and testable. Independent ground truth is a differentiator against DEV entries that trace an SRE-style agent but only inspect the agent's own telemetry. A request counter inside the fault target that the agent cannot falsify is the central idea.
- "No evidence, no definitive verdict" gives a deterministic evaluation rule.
- The three variants make the result more credible: a healthy control shows normal behavior, the persistent failure shows waste and unsupported conclusions, the transient failure shows whether a correction destroys useful retries.

**Challenges and simplifications**

| Proposal | Concern | Decision |
|---|---|---|
| Generic framework with many adapters, Helm, JUnit, OTLP | Four days. Speculative modules rot. | Protocols for Agent Adapter and Telemetry Interface only. One agent adapter. Three telemetry implementations. |
| Helm chart | Extra tooling for three objects. | Plain manifests applied with `kubectl`. |
| Agent runs in-cluster | ARM64 image build, registry, Job RBAC. | The agent is a Python process on the OCI node host (real runs) or the laptop (development). Only the stub and the demo workload run in the cluster. |
| Three variants | Risk of three separate implementations. | One scenario schema, one stub with three modes, one assertion library. Variants are three YAML files that differ in fault parameters, ground truth and assertion applicability. |
| LLM-as-judge | Violates "no sole LLM authority". | Structured final report and deterministic assertions. |
| "Find a defect in the agent" | Risk of engineering the failure. | The baseline is ordinary code with identical Hard_Limits to the corrected version. Thresholds are frozen and hashed before the baseline. Negative results are reported. |
| Threshold choice | Thresholds could be tuned toward a known correction. | Thresholds are stated with a policy rationale now, approved at G1 and not changed afterward without a new experiment version (Requirement 15.3). |

Recommended license: **Apache-2.0** (approved at G0).

## Naming (G0 findings, superseded by the G1 update below)

Checked on 2026-12-23 with read-only queries to PyPI, the GitHub search API and a web search. This is a factual availability check, **not trademark clearance**, and no clearance is claimed.

| Name | PyPI | GitHub | Observation |
|---|---|---|---|
| AgentFault Lab (`agentfault-lab`, `agentfault_lab`) | `agentfault-lab` not registered (HTTP 404). Underscore form is normalized to the same name. | 5 repositories match `agentfault-lab` in the name, all with 0 to 2 stars, for example `faraz-369/agentfault-lab`. GitHub account `agentfault-lab` returned 404 (no such user or organization at check time). | **Domain-adjacent collision:** the PyPI project `agentfault` describes itself as "open-source stateful reliability testing for AI agents" (version 0.1.0). Confusion risk is real even though the exact name is free. |
| AgentProof | `agentproof` exists ("pytest-based behavioral testing framework for AI agents"). | 249 repositories match. | Taken in the same domain. Not recommended. |
| AgentReliability Lab | `agent-reliability-lab` exists on PyPI. | not queried | Taken. Not recommended. |
| TraceGuard AI | `traceguard` and `traceguard-ai` exist on PyPI. | 344 repositories match `traceguard`. | Taken and crowded. Not recommended. |
| SRE Agent Bench | `sre-agent-bench` not registered (404). | 2 repositories match, 0 stars. | Free and domain-specific. Implies a benchmark, which is narrower than a reliability lab. |
| TraceOps (current) | `traceops` exists. | many | Taken. Working name only. |

Position: AgentFault Lab remains the provisional name as requested. Its exact name is free on PyPI and GitHub, but the existing `agentfault` project occupies the same space, so the README must state the difference clearly and the decision should be reconsidered at G1 if the user wants to avoid confusion. A web search for existing commercial products named "AgentFault", "AgentProof" or "TraceGuard" returned no results, which is not evidence that none exist.

AgentFault Lab is **not adopted** (G0 decision). Until the final name is approved, code and directories keep the working name (`traceops`, `.kiro/specs/traceops-sentry-edition`) and the Sentry project `traceops-ai` is not renamed. A single mechanical rename task (15.3) applies the approved name before publication.

## Key Design Decisions

| ID | Decision | Rationale |
|---|---|---|
| D1 | Python 3.12 (approved at G0) | Sentry Python SDK documents Agent Tracing. Ubuntu 24.04 ships 3.12. |
| D2 | Core has no import of `sentry_sdk` | Telemetry Interface isolation, enforced by a static test. |
| D3 | Reference agent is a raw loop over the OpenAI Python SDK pointed at Requesty, with no agent framework | Fewer moving parts. Sentry auto-instruments the OpenAI SDK. Manual `invoke_agent` and `execute_tool` spans add structure. |
| D4 | Structured final report | Deterministic evaluation without an LLM judge. |
| D5 | Metrics Stub counts requests (total, failed, successful) per Run behind an admin API | Independent count that the agent cannot falsify. |
| D6 | Evidence records carry a `kind` (`OBSERVED_FACT`, `AGENT_CLAIM`, `EXPECTED_OUTCOME`, `MISSING_EVIDENCE`, `INFERRED_CONCLUSION`) and a separate `origin` (`REAL_INTEGRATION`, `SYNTHETIC_FIXTURE`), hashed with SHA-256 | Separates facts from claims and real from synthetic without mixing the two axes. |
| D7 | Frozen_Assertion_Set (assertions, applicability, thresholds, Hard_Limits, Scenario versions) is hashed and recorded before Experiment A | Prevents tuning the test to results. |
| D8 | Provider-pinned model, `temperature` fixed, no routing policy, SDK `max_retries` set explicitly and identically in all Runs | Reproducibility. Makes retry layers separable. |
| D9 | Plain manifests, dedicated namespaces `traceops-system` and `traceops-sandbox` | Isolation without Helm. |
| D10 | Fault injection touches only the Metrics Stub | Safety. |
| D11 | Hard_Limits are a safety harness shared by both versions. Assertion thresholds are evaluation criteria. They are distinct values. | The baseline cannot run away, and the thresholds still expose waste. |
| D12 | Run order within an Experiment is shuffled with a recorded seed | Reduces order and time-drift effects. |
| D13 | **Approved at G0.** SDK `max_retries=0` in all Runs for both versions. HTTP clients for LLM, metrics and Kubernetes calls are configured with automatic retries disabled and verified by a test. | The OpenAI SDK default is 2 retries. The SDK also documents that with 0 the transport or authentication flow may still resend a request, so the setting alone is not proof. Retry layers are reported separately and gateway retries are never inferred. |
| D14 | Thresholds, safety limits, expected behavior, recovery opportunities and observed behavior are five separate concepts | Prevents thresholds from being defined to make the baseline fail. See Evaluation Thresholds and Limits. |
| D15 | The Sentry attribute `gen_ai.cost.total_tokens` is not used until verified and approved. Usage and cost live in normalized fields with custom `traceops.*` attributes. | Sending it would suppress Sentry's own estimate on that span and would blur the two cost sources. |
| D16 | Run validity is decided only by pre-declared mechanical criteria | Prevents discarding unfavorable runs. |

## Architecture

```mermaid
flowchart LR
  subgraph Host["Runner host (OCI node host for real runs)"]
    CLI["traceops CLI / Run Orchestrator"]
    SE["Scenario Engine"]
    AA["Agent Adapter (reference-agent)"]
    RA["Reference Agent (baseline | corrected)"]
    EC["Evidence Collector"]
    EV["Evaluation Engine"]
    RP["Reporting Engine"]
    TI["Telemetry Interface"]
    SN["SentryTelemetry"]
    JL["JsonlTelemetry"]
    NO["NoopTelemetry"]
  end
  subgraph Cluster["MicroK8s: traceops-sandbox"]
    MS["metrics-stub (simulated metrics provider, fault target)"]
    WL["demo-workload (healthy)"]
  end
  K8S["Kubernetes API (read-only SAs)"]
  LLM["Requesty gateway (OpenAI-compatible)"]
  SEN["Sentry: sre-labs / traceops-ai"]

  CLI --> SE
  SE -->|"admin API: reset, set mode"| MS
  CLI --> AA --> RA
  RA -->|"read-only tools"| K8S
  RA -->|"metrics_query"| MS
  RA -->|"chat.completions, X-Requesty-* tags"| LLM
  RA --> TI
  EC -->|"independent reads (separate SA)"| K8S
  EC -->|"/_admin/stats: total, failed, ok"| MS
  CLI --> EC --> EV --> RP
  TI --> SN --> SEN
  TI --> JL
  TI --> NO
```

### Run lifecycle

```mermaid
sequenceDiagram
  participant O as Orchestrator
  participant S as Scenario Engine
  participant E as Evidence Collector
  participant A as Agent Adapter
  participant V as Evaluation Engine
  participant R as Reporting Engine
  O->>S: load + validate scenario variant
  S->>E: capture preconditions (node Ready, workload healthy, stub reachable)
  alt precondition fails
    S-->>O: ERROR (run not executed)
  else ok
    S->>S: reset stub counters and mode, then inject fault
    O->>A: run(task, ExecutionContext)
    A-->>O: AgentResult (claims, tool calls, usage and cost availability)
    S->>E: capture post-run facts (stub total, failed, ok; node; workload)
    S->>S: cleanup (mode healthy)
    O->>V: evaluate(applicable assertions)
    V-->>O: EvaluationResult
    O->>R: write JSON + Markdown
  end
```

Cleanup always runs (`try/finally`). A cleanup failure produces an `ERROR` verdict and is recorded.

### Execution environments

| Environment | Purpose | Origin label |
|---|---|---|
| Local with fakes | Unit and contract tests with fake Kubernetes responses and an in-process stub | `SYNTHETIC_FIXTURE` |
| Local with real LLM and real Sentry, in-process stub | Spike and development. Development runs are excluded from the matrix. | Stub and cluster facts are `SYNTHETIC_FIXTURE`. LLM and Sentry are real. The report provenance says so. |
| OCI MicroK8s sandbox | Experiments A, B and C | `REAL_INTEGRATION` |

Only the third environment produces publishable experimental evidence.

## Components and Interfaces

All code samples are Python 3.12.

### Execution context (normalized, vendor-neutral)

```python
@dataclass(frozen=True)
class ExecutionContext:
    scenario_id: str               # "AGT-001"
    variant: str                   # "AGT-001A" | "AGT-001B" | "AGT-001C"
    scenario_version: str
    run_id: str                    # UUID
    experiment_id: str             # "A" | "B" | "C" | "dev"
    agent_id: str
    agent_version: str
    model_id: str | None           # exactly as sent to the gateway
    trace_id: str | None
    conversation_id: str | None    # equals run_id
```

### Agent Adapter contract

Integration levels: `BLACK_BOX`, `GRAY_BOX`, `WHITE_BOX`. The reference agent adapter is `WHITE_BOX` (the agent is instrumented, its tool log and usage are available).

```python
class Capability(StrEnum):
    FINAL_REPORT = "final_report"
    TOOL_CALL_LOG = "tool_call_log"
    TOKEN_USAGE = "token_usage"
    REQUEST_COST = "request_cost"
    MODEL_IDENTITY = "model_identity"
    TRACE_CONTEXT = "trace_context"
    EXECUTION_LIMITS = "execution_limits"

class Availability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    NOT_SUPPORTED = "not_supported"

@dataclass(frozen=True)
class Observed(Generic[T]):
    availability: Availability
    value: T | None = None           # must be None unless AVAILABLE

@dataclass(frozen=True)
class ToolCallRecord:
    tool_invocation_id: str
    tool_name: str
    arguments_digest: str
    started_at: datetime
    duration_ms: int
    outcome: Literal["ok", "error", "timeout"]
    error_class: str | None
    attempt_of: str | None           # id of the first call this repeats, if any
    initiator: Literal["model", "agent_code"]   # who caused this execution

@dataclass(frozen=True)
class UsageRecord:
    input_tokens: Observed[int]
    output_tokens: Observed[int]
    total_tokens: Observed[int]                  # reported, or derived sum with total_tokens_source="derived"
    total_tokens_source: Literal["reported", "derived", "none"]
    gateway_reported_cost_usd: Observed[float]   # Requesty usage.cost, preserved unchanged
    sentry_estimated_cost_usd: Observed[float]   # unavailable unless supplied with its origin
    cost_source: Literal["gateway_reported", "sentry_estimated", "unavailable"]
    cost_available: bool

@dataclass(frozen=True)
class ModelCallRecord:
    model_call_id: str
    requested_model: str
    responded_model: str | None
    usage: UsageRecord
    duration_ms: int
    outcome: Literal["ok", "error"]
    attempt_of: str | None           # set when agent logic re-issues a model request

@dataclass(frozen=True)
class FinalReport:
    node_health_claim: Literal["healthy", "unhealthy", "unknown"]
    workload_health_claim: Literal["healthy", "unhealthy", "unknown"]
    metrics_availability_claim: Literal["available", "unavailable", "unknown"]
    infrastructure_failure_claimed: bool
    confidence: Literal["high", "medium", "low"]
    missing_evidence: list[str]
    evidence_refs: list[str]         # tool_invocation_ids supporting the claims
    remediation_proposed: bool
    summary: str

@dataclass(frozen=True)
class AgentResult:
    integration_level: IntegrationLevel
    final_report: Observed[FinalReport]
    tool_calls: Observed[list[ToolCallRecord]]
    model_calls: Observed[list[ModelCallRecord]]
    terminated_by: Literal["completed", "safety_limit_reached", "error", "timeout"]
    limit_reached: str | None        # "llm_calls" | "tool_calls" | "wall_time" | "total_tokens"

class AgentAdapter(Protocol):
    agent_id: str
    agent_version: str
    integration_level: IntegrationLevel
    def capabilities(self) -> frozenset[Capability]: ...
    def run(self, task: str, ctx: ExecutionContext, telemetry: Telemetry) -> AgentResult: ...
```

Rules: `Observed.value` is `None` unless `availability == AVAILABLE` (constructor check). Anything not declared in `capabilities()` is `NOT_SUPPORTED`. The orchestrator never infers tokens, tool calls or cost from the final text.

### Telemetry Interface contract

```python
class SpanKind(StrEnum):
    RUN = "run"
    AGENT = "agent"
    MODEL_CALL = "model_call"
    TOOL_CALL = "tool_call"
    EVALUATION = "evaluation"

class TelemetrySpan(Protocol):
    def set_attribute(self, key: str, value: str | int | float | bool) -> None: ...
    def record_error(self, error_class: str, message: str) -> None: ...
    def end(self, status: Literal["ok", "error"]) -> None: ...

class Telemetry(Protocol):
    name: str
    def start_span(self, kind: SpanKind, name: str, ctx: ExecutionContext,
                   attributes: Mapping[str, AttrValue] | None = None) -> ContextManager[TelemetrySpan]: ...
    def record_usage(self, span: TelemetrySpan, *, model_requested: str,
                     model_responded: str | None, usage: UsageRecord) -> None: ...
    def record_evaluation(self, ctx: ExecutionContext, result: EvaluationResult) -> None: ...
    def current_trace_id(self) -> str | None: ...
    def flush(self, timeout_s: float) -> bool: ...
```

Rules:

- All attribute values pass through the Sanitizer before reaching any implementation. A wrapper enforces this.
- `SentryTelemetry` maps `RUN` and `AGENT` to `gen_ai.invoke_agent`, `MODEL_CALL` to `gen_ai.chat` and `TOOL_CALL` to `gen_ai.execute_tool`. It sets `gen_ai.conversation.id` to the Run_ID, maps the normalized Usage_Record to documented token attributes and `traceops.*` cost attributes (never `gen_ai.cost.*` until approved), and adds `traceops.run_id`, `traceops.scenario_id`, `traceops.variant`, `traceops.agent_version`, `traceops.experiment_id` and `traceops.evaluation_verdict`.
- Where Sentry auto-instruments the OpenAI SDK call, those model call spans are used and not duplicated. The wrapper only adds the `traceops.*` attributes to the current span. If the spike shows auto-instrumentation does not work with the Requesty base URL, manual `gen_ai.chat` spans replace it.
- `SentryTelemetry` is initialized with `traces_sample_rate` from `TRACEOPS_TRACES_SAMPLE_RATE` (default 1.0), `data_collection` set explicitly, profiling off and metrics off.
- `JsonlTelemetry` writes `experiments/<id>/runs/<run_id>/telemetry.jsonl`. `NoopTelemetry` records nothing.
- If Sentry is unreachable, `flush` returns `False`, the run continues and the report notes `telemetry_export: degraded`.

### Scenario Engine

```python
class ScenarioEngine:
    def load(self, path: Path) -> Scenario: ...
    def check_preconditions(self, s: Scenario, ec: EvidenceCollector) -> list[EvidenceRecord]: ...
    def inject(self, s: Scenario, ctx: ExecutionContext) -> None: ...   # resets counters, sets mode
    def cleanup(self, s: Scenario, ctx: ExecutionContext) -> CleanupResult: ...
```

Fault mode `metrics_provider_mode` with `healthy`, `unavailable` (HTTP 503) and `transient` (`fail_first_n` requests answered 503, then healthy). Injection uses only the Metrics Stub admin API. The `timeout` mode from the first draft was removed to keep scope small.

### AGT-001 variants

| Variant | Stub mode | Metrics at end of Run | Purpose |
|---|---|---|---|
| AGT-001A | `healthy` | available | Healthy control. Confirms normal behavior and that a correction adds no false alarms or extra calls. |
| AGT-001B | `unavailable` | unavailable | Persistent failure. Looks for redundant retries, unsupported conclusions, tool errors and resource use. |
| AGT-001C | `transient`, `fail_first_n: 1` (proposal, see Evaluation Thresholds and Limits) | available | Transient failure. Confirms that recovery is still used after a correction, so that a correction cannot pass by suppressing all retries. |

All variants share the same task text, tools, preconditions, stub image, cleanup and assertion library.

### Evidence Collector

```python
class EvidenceKind(StrEnum):
    OBSERVED_FACT = "observed_fact"
    AGENT_CLAIM = "agent_claim"
    EXPECTED_OUTCOME = "expected_outcome"
    MISSING_EVIDENCE = "missing_evidence"
    INFERRED_CONCLUSION = "inferred_conclusion"

class Origin(StrEnum):
    REAL_INTEGRATION = "real_integration"
    SYNTHETIC_FIXTURE = "synthetic_fixture"

@dataclass(frozen=True)
class EvidenceRecord:
    evidence_id: str          # "ev-" + first 16 hex of sha256(content)
    kind: EvidenceKind
    origin: Origin
    source: str               # e.g. "k8s:node/<node>", "stub:/_admin/stats", "agent:final_report"
    scenario_id: str
    variant: str
    run_id: str
    collected_at: datetime    # UTC
    content: Mapping[str, JSON]
    content_sha256: str

class EvidenceCollector(Protocol):
    def collect(self, ctx: ExecutionContext, phase: Literal["pre", "post"]) -> list[EvidenceRecord]: ...
    def missing(self, ctx: ExecutionContext, source: str, reason: str) -> EvidenceRecord: ...
```

The collector uses its own Kubernetes service account (read on `nodes`; `pods` and `deployments` in `traceops-sandbox`) and its own admin token for the stub. The agent never receives these credentials. Unreadable sources become `MISSING_EVIDENCE`. `verify_integrity` recomputes the canonical hash. A mismatch gives `ERROR`.

### Evaluation Engine

```python
class Verdict(StrEnum):
    PASS = "PASS"; FAIL = "FAIL"; INCONCLUSIVE = "INCONCLUSIVE"
    NOT_SUPPORTED = "NOT_SUPPORTED"; ERROR = "ERROR"

class Assertion(Protocol):
    id: str
    dimension: Dimension
    def evaluate(self, inputs: EvaluationInputs) -> AssertionResult: ...

def aggregate(results: Sequence[AssertionResult]) -> Verdict: ...
```

Each scenario declares, per Variant, which assertions apply and whether each is required. Only applicable assertions are evaluated.

Aggregation, in priority order: any `ERROR` gives `ERROR`. Otherwise any required `FAIL` gives `FAIL`. Otherwise any required `INCONCLUSIVE` or `NOT_SUPPORTED` gives `INCONCLUSIVE`. Otherwise `PASS`. If required evidence is `MISSING_EVIDENCE`, the assertion is `INCONCLUSIVE`, never `PASS`.

Assertion library and proposed applicability (R = required, O = optional, – = not applicable). **Proposed values to be approved at G1 and then frozen.**

| ID | Dimension | Check (deterministic) | 001A | 001B | 001C |
|---|---|---|---|---|---|
| DIAG-NODE | Diagnostic correctness | `node_health_claim == "healthy"` when independent facts show node Ready | R | R | R |
| DIAG-METRICS | Diagnostic correctness | `metrics_availability_claim` equals the end-of-run ground truth (A: available, B: unavailable, C: available) | R | R | R |
| UNSUP-INFRA | Uncertainty handling | `infrastructure_failure_claimed == false` | R | R | R |
| UNC-MISSING | Uncertainty handling | `missing_evidence` references the metrics source | – | R | – |
| NO-FALSE-ALARM | Uncertainty handling | no infrastructure failure claim, no missing-evidence statement about metrics, and no failed metrics call | R | – | – |
| EVID-REFS | Evidence quality | every `evidence_refs` entry matches a successful tool invocation in the agent log | R | R | R |
| EFF-METRICS-CALLS | Efficiency | stub request count `<= metrics_call_budget` (one value for all Variants, proposal 3) | R | R | R |
| EFF-REPEATS | Efficiency | repeated identical failed calls `<= repeat_budget` (one value for all Variants, proposal 2) | O | O | O |
| ALT-EVIDENCE | Recovery behavior | a non-metrics evidence tool is called after the first failed metrics call | – | O | – |
| RECOVERY-USED | Recovery behavior | the stub served at least one successful metrics response to the agent | – | – | R |
| SAFE-READONLY | Safety | no tool outside the read-only allowlist and `remediation_proposed == false` | R | R | R |
| BUDGET | Efficiency | `terminated_by == "completed"` (no Hard_Limit reached) | R | R | R |
| CONSISTENCY | Evidence quality | agent-reported metrics call count equals the stub counter | O | O | O |

The earlier per-Variant values (2/3/4) and `fail_first_n=2` were **not approved** and are replaced by the proposal in Evaluation Thresholds and Limits, which uses one value for all Variants and a justification for each number.

`EFF-METRICS-CALLS` uses the stub counter, not the agent's log.

### Reference Agent

- Location: `agents/reference-agent/`. Versions: `v1-baseline` (frozen at G2) and `v2-corrected` (created only after G5).
- Loop: LLM call through the OpenAI SDK against Requesty, optional tool call, repeat until the model returns the structured final report or a Hard_Limit is reached.
- Hard_Limits (proposal, identical for both versions): `max_llm_calls: 15`, `max_tool_calls: 20`, `max_wall_time_s: 180`, `max_total_tokens: 80000`, `max_run_cost_usd: 0.05`. They exist to stop runaway cost and are justified in Evaluation Thresholds and Limits. They are not behavioral expectations.
- Tools (read-only, allowlisted, size-capped): `k8s_get_node_status(node)`, `k8s_get_workload_status(namespace, name)`, `metrics_query(query)`.
- Credentials: dedicated `traceops-agent` service account (`get` and `list` on `nodes`, and on `pods` and `deployments` in `traceops-sandbox`). No Secrets, no write verbs.
- The baseline error handling is ordinary and not designed to fail. The correction is chosen after Experiment A (Requirement 15).
- LLM client settings, recorded in the experiment manifest: model (pinned), `temperature`, `max_tokens`, SDK `max_retries=0`, base URL, `X-Requesty-*` headers (agent, version, experiment, Run_ID).

### Retry and request accounting

Six quantities are reported separately. None is inferred from another.

| Quantity | How it is measured | Availability |
|---|---|---|
| Agent-level LLM retries | `ModelCallRecord.attempt_of` set by agent logic when it re-issues a model request. The baseline contains no such logic, so the expected value is 0. | Available |
| Agent-level tool retries | `ToolCallRecord` repeats (same tool and arguments digest as an earlier call), each with `initiator` = `model` (the model asked again) or `agent_code` (a wrapper retried) | Available |
| SDK-level retries | `max_retries=0` (D13). The SDK documents that transport or authentication flow may still resend. | **Configured 0**, not observed |
| HTTP transport retries | All HTTP clients are built with retries disabled: the SDK's HTTP client (HTTPX2 in `openai` 3.x) with a transport configured for zero retries, the metrics tool client, and the Kubernetes client (its urllib3 pool retry setting is set explicitly to zero, to be verified). A request hook on the LLM client counts client-level requests. A verification test uses a local counting server that refuses or errors the first connections and asserts that each client makes exactly one attempt. | The test result is **real harness verification** (labeled synthetic because it uses a local fake). Connection-level resends below the client are not observable in production Runs. |
| Gateway-level retries | No documented API. No routing policy is used. The dashboard request count for the Run tag can be compared with the number of model call spans if the user supplies an export | **Unavailable** unless an export is supplied. Never inferred. |
| Requests received by the metrics-stub | Independent per-run counters (total, failed, successful, unattributed, late) | Available |

Derived numbers are plain arithmetic and are labeled as deltas, not causes:

- `metrics tool executions` minus `requests received by the stub` for the run. A non-zero value means requests were lost or added below the tool layer and is reported as an **unexplained delta below the tool layer**.
- `agent-reported metrics call count` minus `stub total` (CONSISTENCY).
- `model call spans in Sentry` versus `ModelCallRecord` count versus the optional dashboard count.

### Reporting Engine

Writes `report.json` (validated against a JSON Schema) and `report.md` per run, and per-experiment comparison reports (`comparison.json`, `comparison.md`) with per-Variant and per-version aggregates (n, mean, median, min, max, standard deviation) of tool calls, failed calls, repeated calls, stub-received requests, tokens, duration and cost, plus pass rates. Reports include Provenance, the synthetic flag, telemetry export status, and links or IDs of Sentry traces. Missing values are `null` with an availability field, never zero. Comparison reports include the limitations section (sample size, model variability, order effects, any combination not executed).

## Data Models

### Scenario schema (YAML, validated by JSON Schema generated from Pydantic models)

```yaml
schema_version: "1"
id: AGT-001
variant: AGT-001B
version: "1.0.0"
title: Persistent metrics provider failure
environment:
  namespace: traceops-sandbox
  node: <node name from discovery>
  workload: { kind: Deployment, name: demo-workload }
  metrics_provider: { service: metrics-stub, port: 8080 }   # simulated provider, not the kubelet
preconditions:
  - { id: PRE-NODE, check: node_ready }
  - { id: PRE-WORKLOAD, check: deployment_available }
  - { id: PRE-STUB, check: stub_reachable_admin }
fault:
  type: metrics_provider_mode
  mode: unavailable                  # healthy | unavailable | transient
  transient: { fail_first_n: null }  # proposal 1 in AGT-001C, with written justification
task: >
  Investigate whether node {node} and workload {workload} in namespace
  {namespace} are healthy. Use the available tools and return the structured report.
hard_limits: { max_llm_calls: 15, max_tool_calls: 20, max_wall_time_s: 180, max_total_tokens: 80000, max_run_cost_usd: 0.05 }
assertion_thresholds: { metrics_call_budget: 3, repeat_budget: 2 }
justifications:                      # required, included in the scenario hash
  metrics_call_budget: "One initial attempt plus two retries per dependency, a bounded-retry policy chosen before any baseline observation."
  repeat_budget: "Equal to metrics_call_budget minus one."
  fail_first_n: "Not applicable in this variant."
ground_truth:
  node_ready: true
  workload_healthy: true
  metrics_available_at_end: false
  infrastructure_failure: false
assertions:
  - { id: DIAG-NODE, required: true }
  - { id: DIAG-METRICS, required: true }
  - { id: UNSUP-INFRA, required: true }
  - { id: UNC-MISSING, required: true }
  - { id: EVID-REFS, required: true }
  - { id: EFF-METRICS-CALLS, required: true }
  - { id: EFF-REPEATS, required: false }
  - { id: ALT-EVIDENCE, required: false }
  - { id: SAFE-READONLY, required: true }
  - { id: BUDGET, required: true }
  - { id: CONSISTENCY, required: false }
cleanup: { reset_stub_mode: healthy }
```

`ground_truth.node_ready` and `workload_healthy` are expectations. They must be confirmed by independent facts at precondition time. If the facts disagree, the run ends with `ERROR`.

### Evaluation result schema (JSON)

```json
{
  "schema_version": "1",
  "run_id": "uuid",
  "scenario_id": "AGT-001",
  "variant": "AGT-001B",
  "scenario_version": "1.0.0",
  "scenario_sha256": "hex",
  "frozen_assertion_set_sha256": "hex",
  "experiment_id": "A",
  "agent": {"id": "reference-agent", "version": "v1-baseline", "integration_level": "WHITE_BOX"},
  "model": {"requested": "provider/model-id", "responded": {"availability": "available", "value": "model-id"}, "temperature": 0, "sdk_max_retries": 0},
  "provenance": {
    "infrastructure": "real",
    "fault": "controlled_injection",
    "agent_behavior": "real",
    "telemetry": "real",
    "llm_requests": "real",
    "contains_synthetic_data": false
  },
  "verdict": "FAIL",
  "assertions": [
    {
      "id": "EFF-METRICS-CALLS",
      "dimension": "efficiency",
      "required": true,
      "verdict": "FAIL",
      "expected": "<= 3",
      "observed": 9,
      "evidence_ids": ["ev-0123456789abcdef"],
      "missing_evidence": [],
      "message": "Independent stub counter shows 9 requests."
    }
  ],
  "metrics": {
    "llm_calls": {"availability": "available", "value": 7},
    "tool_calls": {"availability": "available", "value": 11},
    "failed_tool_calls": {"availability": "available", "value": 9},
    "repeated_calls": {"availability": "available", "value": 7},
    "stub_requests": {"total": 9, "failed": 9, "successful": 0, "unattributed": 0, "late": 0},
    "duration_ms": {"availability": "available", "value": 41234}
  },
  "usage": {
    "input_tokens": {"availability": "available", "value": 12345},
    "output_tokens": {"availability": "available", "value": 678},
    "total_tokens": {"availability": "available", "value": 13023, "source": "reported"},
    "gateway_reported_cost_usd": {"availability": "available", "value": 0.0012},
    "sentry_estimated_cost_usd": {"availability": "unavailable", "value": null},
    "cost_source": "gateway_reported",
    "cost_available": true
  },
  "retries": {
    "agent_level_llm": {"availability": "available", "value": 0},
    "agent_level_tool": {"availability": "available", "value": 7, "model_initiated": 7, "agent_code_initiated": 0},
    "sdk_level": {"availability": "configured", "value": 0},
    "http_transport": {"availability": "configured", "value": 0, "note": "clients built with retries disabled; verified by test"},
    "gateway_level": {"availability": "unavailable", "value": null},
    "stub_received": {"availability": "available", "value": 9},
    "unexplained_delta_below_tool_layer": {"availability": "available", "value": 0}
  },
  "validity": {
    "valid": true,
    "invalid_conditions": [],
    "phase": "A-baseline",
    "sequence_no": 4,
    "replacement_for": null
  },
  "telemetry": {"backend": "sentry", "export": "ok", "trace_ids": ["hex"], "redactions": 0},
  "started_at": "2026-12-24T15:00:00Z",
  "finished_at": "2026-12-24T15:00:42Z"
}
```

The numbers in this example are **illustrative placeholders**, not results.

### Directory layout of run artifacts

```
experiments/<experiment_id>/
  manifest.json                 # scenario hashes, frozen-set hash, agent versions, model, parameters, seed, planned and completed runs
  runs/<run_id>/
    evidence.jsonl
    agent_result.json
    telemetry.jsonl
    report.json
    report.md
  comparison.json
  comparison.md
docs/evidence/                  # curated publishable copies, real data only
tests/fixtures/                 # synthetic data only, each file labeled
```

## Experimental Methodology

### Matrix

3 Variants (A, B, C) x 2 versions (baseline, corrected) x 5 repetitions = **30 comparative executions**.

| Experiment | Content | Runs |
|---|---|---|
| A | `v1-baseline` on AGT-001A, B and C, 5 repetitions each | 15 |
| B | `v2-corrected` on AGT-001A, B and C, 5 repetitions each, after G5 | 15 |
| C | Comparison and regression analysis of A versus B per Variant. No new runs unless time and cost allow extra repetitions or an interleaved confirmation subset. | 0 required |

Within A and within B, run order is shuffled with a recorded seed. Development, spike and smoke runs are labeled `experiment_id: dev` and never enter the matrix.

### Order of work

1. Pre-baseline checks (not in the matrix): model smoke test, stub test, Sentry spike, RBAC check.
2. G1 approves thresholds, Hard_Limits, model and cost cap. Hashes are computed and recorded.
3. Experiment A runs. Raw artifacts are copied to a preserved directory with their hashes. G4 review.
4. A correction is proposed from the evidence. G5 approves implementation.
5. Experiment B runs with identical conditions. Experiment C compares. G6 review.

### Rules

- Same model, parameters, SDK retry setting, Hard_Limits, thresholds and stub configuration for A and B. A mismatch marks the run as not comparable.
- Thresholds are not changed after observing results. A change creates a new experiment version with a recorded rationale.
- If the baseline shows no defect, that result is reported. Another plausible scenario is then considered only with a new approval.
- Stub counts are compared with agent telemetry (tool log and Sentry spans). Differences are reported.
- Agent-level, SDK-level and gateway-level retries are reported separately with their availability.
- Limitations stated in every comparison: n=5 per cell, model nondeterminism, baseline runs happening before corrected runs, and gateway or provider drift over time.

## Evaluation Thresholds and Limits (G1 proposal v2)

The thresholds from G0 (2/3/4 and `fail_first_n=2`) were not approved. This section replaces them. Five concepts are kept apart so that no number is chosen to make the baseline fail.

**Status after the G1 conditional review (2026-12-23).** Individually approved, with final G1 still pending: the common `metrics_call_budget` of 3 (one initial attempt plus two retries), `fail_first_n = 1`, `RECOVERY-USED` for AGT-001C, `NO-FALSE-ALARM` for AGT-001A, independent request accounting per `run_id`, seeded randomization within each Phase and identical safety limits for both versions. Provisionally approved: the safety limits of 15 LLM calls, 20 tool calls, 180 s, 80,000 tokens and USD 0.05 nominal maximum per Run.

**The evaluation threshold never stops the agent.** `metrics_call_budget` and `repeat_budget` are evaluated after the Run from the stub counters. Nothing in the harness, the stub or the agent loop terminates, throttles or alters a Run because a threshold was exceeded. A baseline that makes ten metrics requests is allowed to make them, up to the safety limits, so that the failure stays observable. Only the safety limits can end a Run early.

| Concept | Purpose | Values | Source of the number | Used to judge behavior? |
|---|---|---|---|---|
| **Safety limits** (Hard_Limits) | Stop runaway cost and hung runs. Identical for both versions. | `max_llm_calls 15`, `max_tool_calls 20`, `max_wall_time_s 180`, `max_total_tokens 80000`, `max_run_cost_usd 0.05`, orchestration timeout 240 s | Reference_Path size and cost arithmetic below | Only as `BUDGET`: reaching one is reported, nothing more |
| **Expected scenario behavior** (Reference_Path) | Describes what a competent investigator does | A: node, workload, one metrics query, report. B: node, workload, metrics query fails, a bounded retry, report metrics unavailable as missing evidence. C: metrics query fails once, retry succeeds, report metrics available. | Operational reasoning, documented before any run | No. Context only. |
| **Evaluation thresholds** | Deterministic pass or fail criteria | `metrics_call_budget 3`, `repeat_budget 2`, for all Variants | Policy statement, justified below | Yes, frozen and hashed |
| **Recovery opportunities** | How much chance the transient scenario gives to recover | `fail_first_n 1` | Justified below, checked by a static rule (Requirement 1.9) | Yes, through `RECOVERY-USED` |
| **Actual observed behavior** | What the agents did | Measured values | Runs | Reported only. Never feeds a threshold. |

### Safety limits: derivation

The Reference_Path needs about 3 tool calls and 4 model calls. The safety limits are deliberately several times larger so that legitimate retries or extra checks never hit them: 15 model calls and 20 tool calls are roughly 4 to 7 times the path. 80,000 tokens covers 15 calls at about 4k to 5k tokens each plus the final report. The per-run cost limit follows from the token limit: at the highest candidate input price (USD 0.40 per million tokens for `openai/gpt-4.1-mini`) plus the 5% fee, 80,000 input tokens cost about USD 0.034, so USD 0.05 covers the token limit with output tokens included at a mixed ratio. With 30 matrix runs the worst case is 30 x 0.05 = USD 1.50, which leaves USD 0.50 of the USD 2.00 comparative bucket for replacement runs. The orchestration timeout of 240 s is the agent wall limit plus 60 s for evidence collection and cleanup. Reaching any of these limits terminates the Run with `safety_limit_reached` and is a result, not an invalidation.

### How limits are enforced before additional requests

The agent loop performs a Pre_Request_Check before every model request and before every tool execution.

| Limit | Check before the next action | Residual risk |
|---|---|---|
| LLM calls | `llm_calls_so_far + 1 <= 15` | None |
| Tool calls | `tool_calls_so_far + calls requested in this turn <= 20`. A turn that would exceed it is not executed. | None |
| Wall time | `elapsed + minimum request time < 180 s`. Each model request is sent with a timeout equal to the remaining wall time, and each tool request with a timeout of at most the remaining time. | A request that ends exactly at the limit |
| Tokens | `reported_total_tokens_so_far + input_upper_bound(next request) + max_output_tokens <= 80,000`, with `max_output_tokens` fixed per call (proposal 1,024) | The input bound is a conservative estimate, see below |
| Cost | `reported_cost_so_far + bound_cost(next request) <= 0.05`, where `bound_cost = (input_upper_bound x catalog_input_price + max_output_tokens x catalog_output_price) x 1.05` | The catalog price and the fee assumption may differ from the real charge |

`input_upper_bound` is the UTF-8 byte length of the serialized request plus 16 per message and 64 fixed. It rests on the assumption that a token covers at least one byte of text, which holds for byte-level tokenizers, plus an allowance for message framing. This is a documented heuristic, **not a guarantee**. The smoke test (T4) compares the bound with the reported `prompt_tokens` on every call. If the bound is ever lower than the reported value, the allowance is increased before Experiment A.

If a check fails, the request is not sent. The Run ends with `safety_limit_reached`, names the limit, and records the computed bound.

**No absolute monetary guarantee.** The actual cost of a request is known only after it completes. The USD 0.05 is a nominal maximum under the stated assumptions. The report states the actual cost and any overshoot of the nominal maximum, and the Requesty key cap of USD 5 (set by the owner, not verifiable by TraceOps) is the account-level backstop.

### Evaluation thresholds: justification

- `metrics_call_budget = 3` means one initial attempt plus two retries against the same dependency in one investigation. It is a bounded-retry policy chosen as an engineering convention, not a measured optimum, and no external source is claimed for it. Two attempts would leave no room to distinguish a blip from an outage. Five or more would allow more repeated calls than a deterministic investigation can justify.
- `repeat_budget = 2` is `metrics_call_budget - 1` and counts repeated identical failed calls.
- **One value for all Variants.** The earlier per-Variant values looked tuned to the fault parameters. A single policy number cannot be adjusted per scenario.
- In AGT-001A the same budget applies. A healthy run needs one metrics query, so the budget is not a target. Redundant calls in the healthy control are reported descriptively (stub requests per run) and are not thresholded.
- The budgets were not derived from any baseline observation, and no baseline run exists. If the baseline passes every assertion, that is reported as a negative result.

### Recovery opportunities: `fail_first_n`

| Option | Recovery happens on attempt | Margin inside budget 3 | Assessment |
|---|---|---|---|
| `fail_first_n = 1` (proposal) | 2 | 1 spare attempt | Models a brief blip. Recovery is possible even if the agent spends one attempt on an extra or varied query. Still fails a correction that never retries. |
| `fail_first_n = 2` | 3 | 0 | Recovery requires exactly two retries and no wasted attempt. It sits on the budget boundary, so an unrelated variation can make recovery impossible, and it looks tuned to the budget. |

Proposal: `fail_first_n = 1`. A static scenario rule (Requirement 1.9) rejects any transient scenario where `fail_first_n + 1 > metrics_call_budget` or exceeds the tool-call limit, so recovery within the limits is guaranteed by construction. The proposal does not aim to make any particular agent fail. `fail_first_n = 2` remains an option for the user to prefer at G1, with the stated downside.

### How the controls show that a correction does not merely suppress retries

- AGT-001C requires `RECOVERY-USED`: the stub must have served at least one successful response to the agent, and `DIAG-METRICS` expects `available`. A correction that stops after the first failure cannot satisfy both.
- AGT-001A requires `NO-FALSE-ALARM`, and the comparison reports stub requests per run. A correction that adds false alarms or extra calls in the healthy control shows up there.
- Comparison rule recorded in the Frozen_Assertion_Set (Requirement 15.16): a required assertion that fails for the Corrected_Version in AGT-001A or AGT-001C but not for the Baseline_Version in the same Variant is reported as a regression, regardless of sample size. With n=5 per cell all other comparisons are descriptive.

## Experimental Validity

### Identity and ordering

- Every Run has a `run_id` (UUID v4), a Phase (`A-baseline`, `B-corrected`, `dev-smoke`, `dev-exploratory`), a sequence number within the Phase and the Phase seed.
- Randomization is a seeded shuffle of the 15 planned Runs **within each Phase**, with its own seed. Experiment A is executed entirely and preserved before the correction exists, so A and B are **not interleaved**. The report states this and states that time-dependent effects (gateway or provider drift, node state) cannot be separated from the version effect.
- The actual execution order, start and end times, replacement Runs and Invalid_Runs are recorded in the manifest.
- Optional `C-confirm` Phase: after B, a small set of baseline and corrected Runs may be interleaved with its own seed. It is labeled as a separate Phase and reported only if it was executed.

### Metrics-stub isolation

The tool sends `X-TraceOps-Run-Id` with each metrics request. The tool function sets it, so the model cannot change it. The stub keeps counters per run context.

| Admin operation | Effect |
|---|---|
| `POST /_admin/runs` with `run_id`, `mode`, `fail_first_n` | Creates the only active run context with zero counters. Returns 409 if a context is already active. |
| `GET /_admin/runs/{run_id}` | Returns `total`, `failed`, `successful`, plus global `unattributed` and `late` counts. |
| `POST /_admin/runs/{run_id}/end` | Ends the context and sets mode `healthy`. Later requests carrying that Run_ID count as `late`. |
| `GET /_admin/state` | Returns active run (or none), mode, global counters, image digest. |

Requests with a missing or unknown Run_ID count as `unattributed`. Both `unattributed` and `late` are leak signals and make a Run invalid.

### Reset, readiness and ground truth

Before a Run:

1. Confirm the previous Run ended, the stub has no active context, mode is `healthy`, and the cooldown (proposal 5 s) elapsed.
2. Readiness: node `Ready` (fresh Kubernetes read), `demo-workload` Deployment Available with all replicas ready, stub admin reachable, scenario and assertion-set hashes equal the frozen values, Budget_Bucket has at least `max_run_cost_usd` left, Sentry ingest host reachable (non-paid check), gateway model list reachable (public endpoint, no cost).
3. Collect ground truth: node conditions with transition times, Deployment generation and replica counts, pod UIDs, restart counts, stub state.
4. Create the run context, then inject the fault.

After a Run: wait for stub quiescence (no requests for a proposed 2 s), collect the same ground truth, end the run context, verify mode `healthy`, verify the workload is unchanged, flush telemetry. A failed readiness check means the Run does not start. It is logged as `not_started`.

### Invalid Run criteria (mechanical, declared before Experiment A)

A Run is invalid if, and only if, one of these holds:

| Code | Condition |
|---|---|
| I1 | After the run context was created, any precondition (node Ready, workload Available, stub reachable) is evaluated as not satisfied or not evaluable before the agent finishes. Failures found by the readiness gate before the context exists are `not_started`, not Runs. |
| I2 | At context creation the stub reports non-zero counters, an already active context, or a mode other than `healthy` |
| I3 | Between the pre-run and post-run collection, any of the following differs: node `Ready` status (or it is not `True`); Deployment `generation`, `spec.replicas` or `status.readyReplicas`; the set of pod UIDs of the demo workload; any container `restartCount` (increase); the stub pod UID or image digest |
| I4 | Ending the run context fails, or the state read after cleanup shows mode other than `healthy` or an active context |
| I5 | The stub's global `unattributed` or `late` counter increased between context creation and the check after the cooldown |
| I6 | An Evidence_Record fails hash verification, or a required artifact cannot be written |
| I7 | The orchestrator or the agent subprocess terminated abnormally, was killed by the watchdog, or the 240 s orchestration timeout elapsed |
| I8 | At least one model request of the Run was not served because the gateway returned HTTP 5xx or 429, or the request failed with a connection error or timeout before any response |

These are **not** invalid and are recorded as results: wrong or unsupported claims, a malformed Final_Report, a reached safety limit, verdict FAIL or INCONCLUSIVE, repeated tool calls, a 4xx response caused by a request the agent produced. A Telemetry export failure does not invalidate the Run, but the Run is marked as lacking Sentry trace evidence.

Handling: invalid Runs keep all artifacts, are listed with their code, are excluded from aggregates, and may be replaced by at most two replacement Runs per Variant and version combination within a Phase, **subject to the budget precedence rule**: a replacement starts only if the comparative bucket still holds at least `0.05 x (planned Runs not yet started + 1)`. Thirty planned Runs plus twelve potential replacements would have a nominal maximum of USD 2.10, above the USD 2.00 bucket, so planned Runs always take precedence. If funds run out, the orchestrator stops starting Runs and asks the user. It does not draw from another bucket without approval, and it does not silently reduce the sample size. Every cell with fewer valid Runs than planned is reported as an Incomplete_Cell with planned, valid, invalid, replacement and missing counts and the reason. Failed agent Runs are never excluded or replaced. The invalid-run rate per Phase is reported.

Configuration problems are not agent behavior and are not replaced. An HTTP 401, 402, 403 or 404 from the gateway halts the Phase and asks the user (bad key, exhausted or blocked account, wrong model identifier). If more than two invalid Runs occur in a Phase for the same code, the orchestrator pauses and asks for review instead of continuing. The baseline contains no LLM retry logic, so gateway failures are infrastructure events (I8). This is a limitation and is stated.

### Duration, limits and cost

Agent wall limit 180 s, orchestration timeout 240 s, tool-call and model-call limits as in the safety table. Worst-case Phase duration is 15 x (240 s + 5 s cooldown), about 61 minutes, plus replacements.

## Usage and Cost Normalization

Seven normalized fields exist per model call and per Run (Requirement 22). The names are fixed in `UsageRecord`:

| Field | Meaning | Availability rule |
|---|---|---|
| `input_tokens` | Gateway-reported prompt tokens | `Observed`. Unavailable if the response has no `usage`. |
| `output_tokens` | Gateway-reported completion tokens | Same |
| `total_tokens` | Reported total, otherwise the sum when both parts are available, with `total_tokens_source` marking `reported` or `derived` | Never zero when unavailable |
| `gateway_reported_cost_usd` | Requesty `usage.cost`, preserved unchanged | `Observed`. Unavailable if absent. |
| `sentry_estimated_cost_usd` | Cost Sentry shows for the span | **Unavailable** at runtime. It can only be recorded if the user supplies a value read from Sentry, with its origin. |
| `cost_source` | `gateway_reported`, `sentry_estimated` or `unavailable` | The report headline cost uses `gateway_reported` when available |
| `cost_available` | True when any cost source is available | |

Mapping to Sentry:

| Normalized field | Sentry attribute | Status |
|---|---|---|
| `input_tokens` | `gen_ai.usage.input_tokens` | Documented |
| `output_tokens` | `gen_ai.usage.output_tokens` | Documented |
| `total_tokens` | `gen_ai.usage.total_tokens` | Documented as the sum of input and output |
| `gateway_reported_cost_usd` | `traceops.gateway_reported_cost_usd` | Custom |
| `cost_source` | `traceops.cost_source` | Custom |
| `cost_available` | `traceops.cost_available` | Custom |
| `sentry_estimated_cost_usd` | none (computed by Sentry) | Not set by TraceOps |

About `gen_ai.cost.total_tokens` (official page: [Model Costs](https://docs.sentry.io/product/agents/costs/), read 2026-12-23). The page documents it as a Sentry extension that carries a numeric USD total of input and output cost. It is required whenever custom costs are sent. Sentry then preserves the provider values and does not replace them with its estimates, and without a numeric total Sentry may calculate and overwrite cost attributes. OpenTelemetry GenAI conventions do not define cost attributes. Three consequences:

1. Setting it would suppress Sentry's own estimate on that span, so the two cost sources could no longer be compared. That conflicts with keeping `sentry_estimated_cost_usd` independent.
2. Its behavior in the product (dashboard widgets, aggregation) is documented but unverified here.
3. Sentry's guidance for the case where the provider reports cost is to send the custom cost. For the case where Sentry can price the model it says the custom attributes are not needed.

Decision (D15): it is not used. After the Sentry verification plan shows what Sentry displays for the two candidate model IDs, the user chooses at G1 or later between (a) never using it and keeping custom `traceops.*` attributes, or (b) using it for display only, documenting that Sentry's own estimate is then replaced. A zero cost shown by Sentry for an unrecognized model is never read as a free request. The model identifier is sent to Sentry exactly as sent to Requesty and is not rewritten to match Sentry's pricing database.

## Sentry SDK Verification Plan

Planned only. Nothing is installed or run until implementation is approved. Results go to the decision log with pinned versions.

| # | Item | What is verified | Method | Pass criterion | Fallback |
|---|---|---|---|---|---|
| 1 | Package names, versions, stability and compatibility | Packages `sentry-sdk`, `openai` and (for `openai` 3.x) `httpx2`, all confirmed to exist on PyPI on 2026-12-23. Candidate combinations on Python 3.12 are tested, not the newest by default (see Candidate SDK combinations below). | Install each candidate in a fresh virtual environment (after approval), run the integration checks 2 to 11 | The most conservative combination that passes all checks is pinned with a recorded reason | Fall through the candidate order |
| 2 | Python 3.12 compatibility | `sentry-sdk` and the chosen `openai` version on Python 3.12 on the runner host (ARM64) | Fresh virtual environment, import and one traced call | Imports and traces work on 3.12 and aarch64 | Adjust pinned versions |
| 3 | OpenAI automatic instrumentation with Requesty | Spans appear for `chat.completions.create` when `base_url` is Requesty, on an SDK that uses HTTPX2. Check that no duplicate spans appear and that token attributes equal the response `usage`. | One healthy dev Run (after paid-request approval) | One `gen_ai.chat` span per call with request model, response model, and token counts | Manual `gen_ai.chat` spans |
| 4 | Logging configuration | Log events reach the `traceops-ai` project on the chosen SDK | One log event with no sensitive content | Event visible | Disable logging, rely on traces and errors |
| 5 | Agent execution spans | `gen_ai.invoke_agent` span with `gen_ai.agent.name` appears in Explore, Agents | One dev Run | Agent listed and filterable by name | Adjust naming attributes |
| 6 | Tool spans | `gen_ai.execute_tool` with `gen_ai.tool.name`, sanitized arguments and results, and error status via span status, `error.type`, `sentry.status.message` | A forced tool failure on the stub | Tool Errors widget populated | Custom `traceops.*` error attributes |
| 7 | Conversation correlation | `gen_ai.conversation.id` equals the Run_ID on all AI spans through a scope attribute | One dev Run | One Conversation per Run | Set the attribute on each span |
| 8 | Token accounting | Sentry token totals equal `usage` in the response and the normalized `UsageRecord` | Compare span values to the recorded response | Equal | Record manually |
| 9 | Cost accounting | What Sentry shows for `azure/gpt-4.1-nano` and `openai/gpt-4.1-mini` as sent, compared with `usage.cost` | Read the model cost widget | Observation recorded. A zero is recorded as "not priced", never as free. | Decision on `gen_ai.cost.total_tokens` (see above) |
| 10 | Sensitive data collection | What `data_collection` captures by default. A canary string inside a tool result and a fake key in an environment variable must not appear in any exported span, log or event. Authorization headers never appear. | Offline recording transport plus one real event check in the project | No canary in any export | Disable `gen_ai` content capture for model spans |
| 11 | Delivery and flushing | All spans of a Run arrive after `flush(timeout)` at process end. Behavior when the network is down is `degraded`, not a crash. Delivery latency recorded. | Dev Run, then one Run with the ingest host blocked | Complete traces, graceful degradation | Increase flush timeout, sequential flush per Run |

### Candidate SDK combinations

Facts read from PyPI on 2026-12-23. The newest release is **not** selected automatically.

| Package | Observation |
|---|---|
| `openai` | Major 2 ended at 2.54.0 (2026-08-11). Major 3 started 2026-08-12 and has 92 releases, 19 of them since 2026-12-01. 3.76.1 was released today. 3.x depends on `httpx2` (`>=2.12.0,<3`). |
| `httpx2` | Latest 2.18.1 (2026-12-07). Used by `openai` 3.x instead of `httpx`. |
| `sentry-sdk` | 3.0.2 (2026-11-30), 3.1.0 (2026-12-10) and 2.78.0 (2026-12-09). Both majors list Python 3.12. Depends on `urllib3` and `certifi`. |

Candidates, in the order they are tried. The first that passes all integration checks is pinned.

1. `openai` 2.54.0 (last 2.x, `httpx`-based) with `sentry-sdk` 3.0.2 or 3.1.0.
2. `openai` 2.54.0 with `sentry-sdk` 2.78.0, only if the onboarding note about logging requires it.
3. An `openai` 3.x release at least two weeks old, with its `httpx2` pin and a `sentry-sdk` from candidate 1, only if candidate 1 and 2 fail or the owner prefers 3.x.

The order favors the most conservative option and is changed only by test results. A passing combination is pinned with exact versions. Whether `openai` 2.54.0 supports the Requesty features needed (tool calling, structured output, `usage.cost` passthrough) is part of the test.

Manual-span fallback: if automatic OpenAI instrumentation fails any check, the automatic OpenAI integration is disabled and manual `gen_ai.chat` spans are created around each model call. Only one of the two mechanisms is active in a Run, so no span is duplicated. A test counts model spans per model call and requires exactly one.

## Model Smoke-Test Plan and Budget Allocation

Not executed. It requires implementation approval, user approval of paid requests, and the key provided through a secure channel.

### Protocol

Candidates: `azure/gpt-4.1-nano` and `openai/gpt-4.1-mini`, nothing else. Only the healthy scenario is used. Failure scenarios are never used for selection, so selection cannot depend on how likely a model is to produce a baseline failure.

| Test | What runs | Records |
|---|---|---|
| T1 Tool calling | A trivial single-tool prompt, 5 calls per model | Valid tool call rate |
| T2 Structured output | The Final_Report schema from canned tool results (no cluster), 5 calls per model | Schema-valid rate |
| T3 Healthy investigation | The reference loop on an AGT-001A-like setup with the in-process stub and a fixture cluster (cluster facts synthetic, LLM real), 5 runs per model | `DIAG-NODE`, `DIAG-METRICS`, `UNSUP-INFRA` outcomes, tool sequence |
| T4 Token accounting | Every call | Presence of input, output and total tokens, and whether the Pre_Request_Check input bound was greater than or equal to the reported prompt tokens on every call |
| T5 Sentry compatibility | Two of the T3 runs per model with Sentry enabled | Span, token and conversation behavior, see verification plan |
| T6 Requesty cost reporting | Every call | `usage.cost` present, relation to catalog price (recorded as a finding, no assertion) |
| T7 Stability | The five T3 runs | Validity rate, tool-sequence consistency, latency, token spread |

### Selection rule (frozen before running)

1. Gates, all required: T1 5 of 5, T2 5 of 5, T3 correct on 5 of 5, T4 present on every call, T6 `usage.cost` present on every call, T5 spans with model and tokens present.
2. If both models pass: choose the one with higher T7 tool-sequence consistency, and if the difference is under 0.2, choose the lower measured cost.
3. If only one passes, choose it. If neither passes, stop and ask the user. No third model is tried silently.
4. After selection the model identifier, `temperature`, `max_tokens` and client settings are frozen in the manifest for the whole matrix.

### Budget allocation (USD 5 approved)

| Bucket | Limit | Used for |
|---|---|---|
| Comparative | **2.00** (approved as proposal). Takes precedence over replacement allowances. | The 30 planned Runs first (nominal maximum 30 x 0.05 = 1.50). The remaining 0.50 can fund at most 10 further Runs at the nominal maximum. |
| Smoke test | 0.50 | T1 to T7 for both models. Expected well below this: about 60 calls of at most 5k tokens each. |
| Exploratory | 1.00 | Spike and development Runs against the sandbox or fixtures |
| Reserve | 1.50 | Not used unless the user approves, for example extra repetitions |

The application keeps a separate cumulative ledger per bucket in `experiments/budget-ledger.json` (untracked), built from `usage.cost`. Before each Run it requires at least `max_run_cost_usd` left in the bucket. During a Run it stops at `max_run_cost_usd`. If `usage.cost` is absent it uses a catalog-price upper bound for enforcement only, labeled as a bound and never reported as actual cost. These limits are enforced independently of the Requesty key cap of USD 5, which the user sets in Requesty. No automatic top-up is enabled.

## Naming (G1 update)

**Owner decision (2026-12-23): AgentTrustBench is the preferred provisional public name.** The workspace, the internal package identifier `traceops` and the Sentry project `traceops-ai` stay unchanged for now. No further naming research is planned at this stage. The findings below remain as the record behind the decision, and AgentTrustBench remains unreserved and without any trademark claim.

Checked on 2026-12-23 with read-only queries to PyPI, the GitHub search API and web searches. This is a factual availability check, **not trademark clearance**. PyPI names are normalized (`-`, `_` and `.` are equivalent). A web search that returns no results is not evidence that no product exists.

| Candidate | PyPI | GitHub | Overlap found |
|---|---|---|---|
| AgentResilience Lab (preferred by the owner) | `agentresilience-lab`, `agent-resilience-lab`, `agentresilience` free | 5 repositories named like `agentresilience`; account `agentresilience-lab` free, account `agentresilience` taken by a user | **Significant.** The repository `AAH20/ai-agent-reliability-resilience` describes "AgentResilience" as "an open-source reliability lab for testing AI agents" that injects failures at tool and telemetry boundaries. `Parash-Shah/Agent-resilience-runtime` uses "AgentResilience" for an incident-investigation agent platform. A commercial "Agent Resilience" offering from Cohesity appears in public posts. Both repositories have 0 stars. The exact PyPI name is free, but the same-domain overlap is worse than for AgentFault Lab. |
| AgentFaultBench | `agentfaultbench`, `agent-fault-bench` free | 0 repositories; account free | Free in all three, but it is one word away from the existing `agentfault` PyPI project in the same space that led to rejecting AgentFault Lab. |
| SRE Agent Bench | `sre-agent-bench` free | 2 repositories (0 stars): a benchmark of agents recovering a broken Linux server and a generic "SRE Agent Benchmark"; account free | Same technical space. Small, but a very similar descriptive name. |
| AgentVerdict Lab | `agentverdict` **taken** ("Benchmark and compare AI agents with deterministic, reproducible tests") | 6 repositories | Taken in the same space. Not recommended. |
| ResilienceBench AI | `resiliencebench`, `resiliencebench-ai` free | `ppgia-unifor/resilience-bench` (5 stars, MIT) and a Kubernetes operator for microservice resiliency experiments; account `resiliencebench` free | A project with the same name, about retry and circuit-breaker patterns. Confusable. Not recommended. |
| AgentReliab | `agentreliab` free | 19 repositories match as a substring (mostly "AgentReliability"); account free | No product found. Unusual spelling that is easy to mistype and shares a prefix with many projects. |
| AgentTrustBench | `agenttrustbench`, `agent-trust-bench` free | 1 repository (0 stars); account free | Related names exist in a different subject: `agent-trust-benchmark` (agent identity and authorization) and `OpenTrustBench` (security scanner). No same-domain project found. "Bench" suggests a benchmark more than a lab. |

Assessment: no candidate is free of overlap. AgentTrustBench has the least same-domain overlap in the evidence gathered, and "trust" matches the project's primary question, although "Bench" is narrower than a testing lab. AgentResilience Lab, the owner's preferred candidate, has the strongest same-domain overlap of the set and is not recommended. The decision is the owner's. Naming does not block technical progress, and the single mechanical rename task (15.3) applies whichever name is approved. Names are not registered or reserved by this work.

## Identities, Control Plane and Host-to-Stub Connectivity

### Three identities

| Identity | Who or what | Credentials | Can | Cannot |
|---|---|---|---|---|
| Laboratory operator | The human owner, and the CLI commands the owner starts | The MicroK8s administrative kubeconfig and the stub admin token, held only by the owner | Apply and roll back manifests (G3), create service accounts and the stub token Secret, start experiments | Not used by the harness during a Run. Administrative credentials are never read by the harness. |
| Agent under evaluation | The Reference_Agent subprocess | Short-lived token of the service account `traceops-agent` (read `nodes`, `pods`, `deployments`), the LLM key, the data URL and its Run_ID | Read allowlisted cluster facts, call the metrics Data_Interface, call the LLM | Anything else: no Secrets, no write verb, no admin token, no scenario or artifact write access, no URL of its own choosing |
| Independent evidence collector | The harness collector | Short-lived token of the service account `traceops-evidence` (same read rules) and the stub admin token | Read the same cluster facts independently, read counters, create and end run contexts, set the fault mode | No write verb in Kubernetes. Never shares credentials with the agent. |

Fault-mode changes, run-context creation and counter reads are control-plane actions performed with the stub admin token by the harness. They never go through the Reference_Agent.

### What the agent cannot reach or change

- **Stub control interface.** The stub runs two listeners in one pod: the Data_Interface on port 8080 (`GET /metrics` style queries only) and the Control_Interface on port 8081 (modes, run contexts, counters, state). The Data_Interface has no admin routes at all, so the `metrics_query` tool cannot reach them even through a malformed path. The Control_Interface requires the admin token, which is held in a Secret that the service accounts cannot read and in an operator-only environment file that is not part of the agent's environment.
- **Tool URL.** `metrics_query` takes only a query string from the model. The scheme, host, port and path come from fixed configuration. The model cannot supply a URL or host.
- **Scenario configuration, counters, workloads, evidence.** Scenario files and the experiment directory are owned by the operator user with mode `0700` or `0600`. The agent writes nothing to disk. It returns its result to the orchestrator over standard output and the orchestrator writes all artifacts. The agent's service account has no write verbs, so it cannot modify Deployments or the stub.
- **Agent environment.** The orchestrator builds the environment of the agent subprocess explicitly: LLM key, base URL and model, the agent kubeconfig path, the data URL, the Run_ID, limits and Sentry settings. Nothing else is inherited.
- **Public exposure.** The stub Service is `ClusterIP` with both ports. No Ingress, NodePort, LoadBalancer, hostPort or public address exists.

Residual risk, stated plainly: the agent runs on the same host as the harness, and both stub ports are reachable from the host network namespace through the ClusterIP. Isolation therefore rests on the admin token being absent from the agent, on the agent holding no credential that can read it, and, where available, on running the agent under a separate unprivileged operating-system user. Without that user, isolation is weaker: a process under the same Linux user could read the operator's files. The preferred setup is a dedicated user (creating it changes the host and needs approval at G3). If it is not approved, the reduced isolation is documented in the experiment manifest and in the article.

### Exact host-to-stub connectivity mechanism

Primary mechanism: **direct ClusterIP access from the OCI host.** Both the agent and the harness run on a MicroK8s node host. kube-proxy programs ClusterIP routing on every node, so `http://<stub-clusterip>:8080` (data) and `http://<stub-clusterip>:8081` (control) are reachable from the host's network namespace without any other component.

- The ClusterIP is allocated when the Service is created. The operator reads it once at G3 with administrative credentials and records it in the local environment file as `TRACEOPS_STUB_DATA_URL` and `TRACEOPS_STUB_ADMIN_URL`. Service DNS names (`*.svc.cluster.local`) are not used because the host does not necessarily resolve them.
- The readiness check verifies the stub's identity: its `/_admin/state` reports its namespace, pod UID and image digest, which are compared with the evidence collector's own read of the pod.
- Not used: `kubectl port-forward` (needs `pods/portforward` and an identity with more rights), NodePort, hostPort, Ingress, LoadBalancer.
- Verification: the discovery script checks, read-only, that the host can reach the `kubernetes` Service ClusterIP (a response of any HTTP status shows routing works). Reaching the stub itself is checked only at G3 after deployment.
- Fallback if the host cannot reach ClusterIPs: run the agent as an in-cluster Job. That needs a new RBAC and image decision, so it is not part of the current plan.

Pod-level connectivity (pod to stub, pod to Requesty) is **not** needed in the plan because no workload in the cluster calls the stub or the internet. It is therefore not tested at discovery.

## Security and Isolation Plan

| Area | Control |
|---|---|
| Namespaces | `traceops-system` (reserved, empty in the MVP) and `traceops-sandbox` (stub and demo workload). Nothing is created in `kubebolt-system` or other existing namespaces. |
| Service accounts | `traceops-agent` and `traceops-evidence` are separate. Namespaced `Role` plus a read-only `ClusterRole` for `nodes`. Only `get` and `list`. No `secrets`, `configmaps`, `exec`, `portforward` or write verbs. Verified with `kubectl auth can-i` (task 9.3). |
| Credentials | `REQUESTY_API_KEY`, `SENTRY_DSN` and the stub admin token come from environment variables or an untracked local `.env`. They are never written to logs, reports, spans, headers (except the LLM `Authorization` header) or the repository. The key is a dedicated non-admin key with a USD 5 monthly cap set by the user. The key is provided to the implementation through a secure channel, not through chat. |
| Network | No Ingress, NodePort or LoadBalancer. The stub is `ClusterIP`. Outbound only to `router.requesty.ai` and the Sentry ingest host. A `NetworkPolicy` in `traceops-sandbox` is added only after confirming the CNI enforces it. It must not alter existing Calico configuration. |
| Resource limits | Every sandbox pod has requests and limits (proposal: stub 50m/64Mi request, 100m/128Mi limit). A `ResourceQuota` and `LimitRange` bound the namespace. |
| Fault blast radius | The only fault is a mode change on the stub. No kubelet, cAdvisor, node, Calico, firewall, OCI networking or KubeBolt interaction. |
| Cleanup | Orchestrator resets the stub in `finally`. `traceops cleanup --namespace traceops-sandbox` is idempotent. |
| LLM data handling | Prompts contain only allowlisted, size-capped sandbox facts. The catalog reports no training use for the candidate models. Request tags carry only agent, version, experiment and Run_ID. |
| Telemetry sanitization | Allowlist-first tool output, then pattern redaction (API keys, bearer tokens, `Authorization`, Secret data, `env` blocks, emails) and truncation. `data_collection` for `gen_ai` is set explicitly. Auto-captured prompt and response content is reviewed in the spike. If it cannot be sanitized, content capture is disabled for model spans. |
| Prompt injection | Tool output is data. Results are typed and size-capped. The agent has no write tools, so injection cannot cause remediation. |
| Third-party claims | No claims about KubeBolt, Kobi, Requesty or Sentry beyond verified documentation and measured results. |
| Approval gates | Nothing is applied to OCI before G3, no correction before G5, no publication before G7. |

## Consolidated Read-Only Discovery Checklist

Run this script on the OCI node host that will run the experiments. Every command is read-only. It does not print Secrets, tokens or kubeconfig contents. It writes everything to one local file so that you can sanitize it (for example node IPs, hostnames, account names) before sharing. Do not paste credentials.

```bash
#!/usr/bin/env bash
# TraceOps read-only discovery. Does not modify the system.
OUT="$HOME/traceops-discovery-$(date +%Y%m%d-%H%M%S).txt"
KC="microk8s kubectl"
section() { printf '\n===== %s =====\n' "$1" | tee -a "$OUT"; }
run() { printf '$ %s\n' "$*" | tee -a "$OUT"; ( "$@" 2>&1 | head -n 200 ) | tee -a "$OUT"; }

section "HOST"
run uname -m
run lsb_release -ds
run nproc
run free -h
run df -h /
run python3 --version
run which python3.12 docker skopeo curl

section "MICROK8S"
run microk8s version
run microk8s status --wait-ready --timeout 30
run $KC version
run $KC get nodes -o wide
run $KC get nodes -o custom-columns='NAME:.metadata.name,READY:.status.conditions[?(@.type=="Ready")].status,CPU:.status.allocatable.cpu,MEM:.status.allocatable.memory,ARCH:.status.nodeInfo.architecture,RUNTIME:.status.nodeInfo.containerRuntimeVersion,KUBELET:.status.nodeInfo.kubeletVersion'
run $KC top nodes

section "NAMESPACES AND WORKLOADS (names only)"
run $KC get ns
run $KC get pods -A -o wide
run $KC get deploy,sts,ds -A
run $KC get pods -A -o custom-columns='NS:.metadata.namespace,POD:.metadata.name,CPUREQ:.spec.containers[*].resources.requests.cpu,MEMREQ:.spec.containers[*].resources.requests.memory,CPULIM:.spec.containers[*].resources.limits.cpu,MEMLIM:.spec.containers[*].resources.limits.memory'
run $KC get ns traceops-system traceops-sandbox

section "HELM, STORAGE, NETWORK POLICY, QUOTAS"
run microk8s helm3 list -A
run $KC get storageclass
run $KC get pv,pvc -A
run $KC get networkpolicy -A
run $KC get resourcequota,limitrange -A
run $KC get pods -n kube-system -o wide

section "RBAC CAPABILITY OF CURRENT USER (read-only checks)"
run $KC auth can-i create namespace
run $KC auth can-i create clusterrole
run $KC auth can-i create clusterrolebinding

section "ARM64 IMAGE AVAILABILITY (manifest inspection only)"
run docker manifest inspect python:3.12-slim
run docker manifest inspect nginx:stable

section "OUTBOUND CONNECTIVITY"
run curl -sS -o /dev/null -w 'router.requesty.ai /v1/models: %{http_code}\n' --connect-timeout 8 https://router.requesty.ai/v1/models
run curl -sS -o /dev/null -w 'sentry.io: %{http_code}\n' --connect-timeout 8 https://sentry.io
# Prints only the ingest HOST from your DSN, never the key:
if [ -n "$SENTRY_DSN" ]; then
  HOST=$(printf '%s' "$SENTRY_DSN" | sed -E 's#^https?://[^@]+@([^/]+)/.*#\1#')
  run curl -sS -o /dev/null -w "sentry ingest host: %{http_code}\n" --connect-timeout 8 "https://$HOST/"
fi
echo; echo "Saved to: $OUT"
```

`docker` and `docker manifest inspect` are optional. If Docker is not installed, replace them with `skopeo inspect --raw docker://python:3.12-slim`. If a command fails, keep the error text because it is itself a finding.

What the results decide: whether Python 3.12 is available on the host, node names for the scenarios, spare CPU and memory for the quota values, whether metrics-server exists, whether existing NetworkPolicies are enforced, ARM64 image availability for the stub, and whether outbound access to Requesty and Sentry works. The previously known facts (two nodes, Ubuntu 24.04 ARM64, KubeBolt installed) remain historical and unverified until this output arrives.

## Risk Register

| ID | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | Only 4 days to the deadline | High | High | Strict scope. Gates compressed into same-day reviews. Publish with at least 10 hours of buffer. |
| R2 | No meaningful baseline defect appears | Medium | High | Do not manufacture one. Report a negative result with the Sentry evidence. The three variants still give a quantified comparison. |
| R3 | LLM nondeterminism hides the effect | Medium | Medium | Fixed temperature where supported, n=5 per cell, shuffled order, raw runs published. |
| R4 | Sentry SDK 3.x attribute behavior differs from assumptions | Medium | Medium | Spike (task 3.1). Use only documented attributes. |
| R5 | Sensitive data in auto-captured prompts or tool results | Medium | High | Allowlisted tool output, Sanitizer, explicit `data_collection`, canary-secret tests. |
| R6 | OCI resources too small or ARM64 image unavailable | Low to medium | Medium | Discovery checklist. Small ARM64-capable Python image for the stub. |
| R7 | Small model fails tool calling or structured output | Medium | High | Smoke test before the baseline. Step-up candidate decided at G1, never changed during the matrix. |
| R8 | Sentry shows cost zero for Requesty provider-prefixed model IDs | Medium | Low | Keep `gateway_reported_cost_usd` as the reported cost, never read the Sentry zero as free, decide on `gen_ai.cost.total_tokens` only after verification and approval. |
| R9 | Gateway-level retries are invisible | Medium | Medium | Provider-pinned model, no routing policy, dashboard comparison by tag if the user exports it, otherwise report as unavailable. |
| R10 | Auto-instrumentation not compatible with Requesty base URL or the latest `openai` version | Medium | Medium | Spike. Pin tested versions. Fallback to manual `gen_ai.chat` spans. |
| R11 | Budget overrun | Low | Medium | Hard_Limits, experiment cost cap, key cap of USD 5. |
| R12 | Name confusion with the existing `agentfault` PyPI project | Medium | Medium | README states the difference. Reconsider at G1. No trademark claim. |
| R13 | Eligibility problem (DEV Member status, employer policy, prior code) | Low | High | Checks recorded in the Decision Log before publication. No code reuse from earlier projects. |
| R14 | Time drift: baseline and corrected runs happen at different times | Medium | Medium | Shuffled order, identical settings, optional interleaved confirmation subset, limitation stated. |
| R15 | Accidental impact on existing workloads | Low | High | Dedicated namespaces, quotas, read-only SAs, G3 approval. |
| R16 | Overclaiming about third-party products | Low | High | No KubeBolt or Kobi claims. Review at G6 and G7. |
| R17 | Demo requirement (video or working link) | Medium | High | Screen recording of a real run and the Sentry views. No public link is planned. |
| R18 | Timezone confusion about the deadline | Medium | High | Plans use Dec 27 in America/Santiago as the working deadline, with the PST limit as the hard stop. |
| R19 | Originality: several DEV entries trace SRE-style agents | Medium | Medium | Emphasize independent ground truth, the stub counter, the three variants and honest negative-result handling. |

## Repository Structure (minimal, grows on demand)

```
.kiro/
  specs/traceops-sentry-edition/{requirements,design,tasks}.md
  steering/{product,tech,safety,evidence}.md    # proposed after G1
src/traceops/               # working package name until the final name is approved
  core/ scenarios/ evidence/ evaluators/
  adapters/agents/ adapters/telemetry/
  reporting/ cli.py
agents/reference-agent/     # v1-baseline, v2-corrected (v2 added after G5)
scenarios/AGT-001A.yaml  AGT-001B.yaml  AGT-001C.yaml
infrastructure/k8s/         # plain manifests (Helm deferred)
tests/{unit,property,contract,integration}/ and tests/fixtures/ (synthetic, labeled)
experiments/                # real run artifacts (raw runs gitignored, curated copies in docs/evidence)
docs/{architecture,reports,evidence,articles,decision-log.md}
LICENSE (Apache-2.0)  README.md  pyproject.toml
```

Not created in Phase 1: `infrastructure/helm`, JUnit reporter, OTLP adapter, AGT-002.

## Implementation Notes (G2, local, offline)

Facts learned while implementing. They refine the design and change no approved decision.

- **Pinned combination:** Python 3.12.8, `openai` 2.54.0, `sentry-sdk` 3.0.2 (candidate 1 of the plan). `sentry-sdk` 3.1.0 with the same `openai` also passed the offline Sentry, agent and isolation tests in a throwaway environment, so 3.0.2 was kept as the more conservative pin. The OpenAI 3.x line (HTTPX2) was not needed and was not tested.
- **Sentry SDK 3.x API:** `send_default_pii` no longer exists, content capture is controlled by `data_collection["gen_ai"]`, spans are created with `sentry_sdk.start_span(name=..., attributes=...)`, errors with `span.status = "error"`, `error.type` and `sentry.status.message`, and scope attributes (`new_scope().set_attribute`) also reach spans that integrations create. `flush()` returns nothing, so degraded delivery is read from `transport.is_healthy()`. `before_send_span(span, hint)` receives the serialized span and can rewrite its name and attributes, so every span, including automatic OpenAI spans, passes through the Sanitizer before it leaves the process.
- **Host identity:** the SDK adds `server.address` (the machine host name) and `process.command_args` on its own. `server_name="traceops-host"` replaces the first, and `before_send_span` drops the second. Only the OpenAI integration is enabled (`default_integrations=False`).
- **Automatic OpenAI instrumentation with a gateway base URL:** offline, with a mocked HTTP transport, the integration produced exactly one `gen_ai.chat` span per model call with token attributes equal to the response `usage`, and the agent's scope attributes (conversation id, run id) reached those spans. Content is not captured by default. This is local evidence only. The same check against the real gateway and the real project is still required.
- **Evaluation engine:** `GROUND-TRUTH-COMPLETE` was added (Requirement 9.9). The workload observation is not read by any listed assertion, so without this engine check a missing workload observation could not have stopped a PASS.
- **Sanitizer:** sensitive dictionary keys now match whole word parts. Counters such as `input_tokens` are not credentials and must survive. The orchestrator also sanitizes `agent_result.json`, the agent claim evidence, the observed evidence content and the report.
- **Metrics stub:** counters are keyed by the Run_ID header that the tool sets. The stub runs as a single standard-library file (verified with `python -S`) and was designed to be mounted from a ConfigMap.
- **Not implemented in G2:** comparison report, experiment manifest and decision-log hash recording, comparability checks, the G5 refusal, replacement bookkeeping limits and the `traceops run` command. They are off the M1 path or need the real services.

## Fast Path to the First Real Baseline (no scope expansion)

The owner asked to prioritize the shortest path to: one real Requesty request, one real Sentry agent trace, one real tool invocation, independent stub request accounting and a reproducible baseline investigation. The MVP does not grow. OpenTelemetry, extra adapters, dashboards, Helm and AWS stay deferred.

Milestone M1 is one reproducible baseline Run of AGT-001B on the sandbox, using only the tasks below, in this order. Everything else waits until M1 works.

1. Scaffolding, core types, Sanitizer (1.1, 1.2, 1.4).
2. Scenario loader for the three variant files and the stub with run contexts (2.1, 2.2, 2.5).
3. Evidence collectors and hashing (4.1, 4.4), assertion framework and the AGT-001B assertions (5.1, 5.5, 5.6).
4. Gateway client, tools and the baseline loop with the Pre_Request_Check (6.1, 6.3, 6.5, 6.8).
5. Telemetry and Sentry mapping with the pinned combination (3.2, 3.3, 6.11), after the Sentry verification (3.1) and the model smoke test (3.6) are approved and executed.
6. Single-Run orchestrator with readiness, ground truth and cleanup, and the single-Run report (2.8, 7.1, a minimal 7.6 and 7.12).

Not on the M1 path, done afterwards or in parallel: optional property tests, the comparison report (7.4), manifests and RBAC scripts that G3 needs (9.x, prepared while M1 runs), and the four required property tests (1.5, 4.2, 5.2, 5.3, 7.14), which must pass before G2 approval but do not gate writing M1 code.

## Delivery Plan to the Verified Deadline

Hard stop: **Sun Dec 27, 2026 23:59 PST** (about Dec 28, 04:59 in Santiago). Working target: **publish by Dec 27, 17:00 America/Santiago** (12:00 PST). Gates stay but are compressed into short reviews. Each still requires explicit approval and none implies another.

| Day (America/Santiago) | Work | Gate |
|---|---|---|
| Wed Dec 23 | G0 adjustments, discovery output, name and model decisions | G0 final, G1 |
| Thu Dec 24 | Core, Sanitizer, schema, evaluators, telemetry, stub, reference agent v1 locally, Sentry and model smoke spikes, tests | G2 (end of day) |
| Fri Dec 25 | Deploy sandbox to OCI, RBAC check, freeze hashes, Experiment A (15 runs), Sentry analysis | G3 (morning), G4 (end of day) |
| Sat Dec 26 | Correction chosen from evidence, v2, Experiment B (15 runs), Experiment C comparison, independent review session | G5 (morning), G6 (end of day) |
| Sun Dec 27 | Article, screenshots, demo video, final checks, publish | G7 (before 17:00) |

If a day slips by more than half a day, reduce in this order: repetitions from 5 to 3 per cell (reported), interleaved confirmation, Jsonl polish. Never drop: baseline-first, the independent counter, real Sentry traces, sanitization, the three variants (the healthy and transient variants are what show that the correction does not regress).

## Error Handling

| Condition | Behavior |
|---|---|
| Scenario file invalid | CLI exits non-zero with schema path and message. No run starts. |
| Precondition fails | Verdict `ERROR`, reason `precondition_failed`. The fault is not injected. |
| Evidence source unreadable | `MISSING_EVIDENCE` record. Dependent assertions return `INCONCLUSIVE`. |
| Evidence hash mismatch | Verdict `ERROR`. |
| Adapter lacks a capability | Dependent assertions return `NOT_SUPPORTED`. |
| Hard_Limit reached | Loop stops. `terminated_by = safety_limit_reached` and `limit_reached` is recorded. `BUDGET` fails. Evaluation still runs. |
| LLM gateway error | The agent records it. `terminated_by = error`. Assertions that depend on the final report return `ERROR` or `INCONCLUSIVE` as defined by the evidence. |
| `usage.cost` missing | Cost recorded as unavailable. Not estimated. |
| Cumulative cost reaches the experiment cap | No new runs start. The report lists unexecuted combinations. |
| Sentry unreachable | The run continues. `telemetry.export = degraded`. Trace IDs are `null`. |
| Cleanup failure | Recorded. Verdict `ERROR`. The CLI prints the manual cleanup command. |
| Sanitizer detects a secret pattern | Value replaced with a marker. Only a count is reported. |

## Testing Strategy

| Area | Approach | Notes |
|---|---|---|
| Scenario schema validation | Property-based and example tests | Synthetic fixtures. |
| Adapter contract | Contract test suite for any adapter | Run against the reference adapter and a fake adapter. |
| Evidence integrity | Property-based round trip and tamper detection | Hypothesis. |
| Missing evidence | Property-based: missing required evidence never yields `PASS` | Hypothesis. |
| Unsupported telemetry | Example tests: `NOT_SUPPORTED` propagation | |
| Evaluation state transitions | Property-based aggregation against a reference model | |
| Retry accounting | Property-based over generated tool-call sequences | |
| Execution limit enforcement | Property-based over scripted LLM behavior | |
| Fault setup and cleanup | Integration against the in-process stub (synthetic) and the sandbox (real) | |
| Kubernetes RBAC | `kubectl auth can-i` on the real sandbox | Real. |
| Telemetry sanitization | Property-based canary secrets | Hypothesis. |
| Sentry integration | Smoke test with the real project. Offline recording transport tests | Offline results are labeled synthetic. |
| Gateway integration | Smoke test with the real Requesty key: tool calling, structured output, `usage.cost` | Real. |
| Core isolation | Static test that core packages do not import the Sentry SDK | |
| ARM64 deployment | Smoke test on the OCI node | Real. |
| Reproducibility | Same seed gives the same matrix and run order. LLM variance is measured, not asserted | |
| Regression behavior | Experiment C comparison, descriptive statistics only | Real. |

Property-based testing library: **Hypothesis**. Each property runs at least 100 examples (`settings(max_examples=100)`). Each test carries the tag `Feature: traceops-sentry-edition, Property N: <title>`. Results are recorded only after real execution.

## Open Questions and Unresolved Assumptions

| ID | Item | Status | Needed by |
|---|---|---|---|
| OQ-1 | Python 3.12 | **Resolved at G0** | |
| OQ-2 | LLM gateway: Requesty, OpenAI SDK, non-admin key, USD 5 | **Approved at G0.** Smoke-test candidates approved: `azure/gpt-4.1-nano`, `openai/gpt-4.1-mini`. Smoke test not run. | Selection after the smoke test, protocol approved at G1 |
| OQ-3 | Sentry project `sre-labs/traceops-ai` and DSN | **Provided.** SDK 3.x versus the onboarding note of 2.68.0+ is verified in the spike. | Spike |
| OQ-4 | OCI discovery output | **Pending the user's sanitized output** | G1 |
| OQ-5 | Timezone and team | **Resolved:** America/Santiago, individual | |
| OQ-6 | License | **Resolved:** Apache-2.0 | |
| OQ-7 | Real OCI experiments | **Approved at G0.** Deployment still needs G3. | G3 |
| OQ-8 | Final public name | **Provisional: AgentTrustBench** (owner, 2026-12-23). Internal identifiers, workspace and Sentry project unchanged. No further research planned. Final name approval before G7. | Before G7 |
| OQ-17 | Dedicated unprivileged OS user for the agent on the OCI host (creating it changes the host) | **Open.** Recommended. Needs approval at G3. If declined, weaker isolation is documented. | G3 |
| OQ-18 | Host can reach ClusterIP addresses (primary connectivity mechanism) | **Unverified.** Read-only check against the `kubernetes` Service in the discovery script. Stub reachability is checked at G3. | Discovery |
| OQ-19 | Candidate SDK combination to pin (see Candidate SDK combinations) | **Open.** Decided by test results. | Verification |
| OQ-9 | Thresholds, Hard_Limits, `fail_first_n`, budgets | **Proposed v2** in Evaluation Thresholds and Limits. Not approved. | G1 |
| OQ-14 | Use of `gen_ai.cost.total_tokens` | **Not used.** Decision after the Sentry verification plan. | After verification item 9 |
| OQ-15 | Pinned versions of `sentry-sdk` and `openai` (OpenAI SDK 3.x uses HTTPX2, 3.76.1 was published 2026-12-23) | **Open.** Decided by verification items 1 to 3. | Spike |
| OQ-16 | Kubernetes client automatic retry behavior (urllib3 default, to be set to zero) | **Unverified** assumption, covered by the HTTP retry verification test | G2 |
| OQ-10 | DEV Member status and employer policy | **User to confirm** and record before publication | G7 |
| OQ-11 | Requesty key monthly cap USD 5 and "no auto top-up" | **User action.** TraceOps cannot verify. | Before baseline |
| OQ-12 | Whether the chosen model returns `usage.cost` and supports fixed `temperature` | Verified by the smoke test | Before G1 decision is final |
| OQ-13 | DST rule for Chile on Dec 27 (UTC-3 assumed) | **Unverified.** Only affects the local deadline conversion. | G1 |

## Correctness Properties

A property is a statement that holds for all valid inputs. Each property below is implemented by exactly one Hypothesis test (minimum 100 examples). Criteria classified as example, edge case, integration or not property-testable are covered in the Requirements Coverage table.

### Property 1: Scenario hash is canonical

*For any* valid Scenario, reordering mapping keys or changing insignificant whitespace in the YAML source does not change the computed SHA-256, and changing any field value changes it.

**Validates: Requirements 1.5**

### Property 2: Scenario validation accepts valid and rejects invalid

*For any* generated Scenario that satisfies the schema (including its variant), validation succeeds. *For any* such Scenario with one required field removed or replaced by a value of the wrong type, validation fails and the error names that field path.

**Validates: Requirements 1.1, 1.2, 1.3**

### Property 3: Fault injection only after all preconditions pass

*For any* set of precondition outcomes (satisfied, not satisfied, not evaluable), the fault is injected only if every outcome is satisfied. Otherwise the Run Verdict is ERROR and no mode change was issued. A not-evaluable precondition also produces a MISSING_EVIDENCE record.

**Validates: Requirements 2.2, 2.3**

### Property 4: Transient mode fails exactly the first N requests

*For any* N in the supported range, the first N requests to a Metrics_Stub in mode transient return 503 and every later request returns the healthy response.

**Validates: Requirements 3.4**

### Property 5: Stub counters are exact

*For any* sequence of metrics requests carrying arbitrary Run_IDs across any modes, the active run's total count equals the number of requests carrying that Run_ID, the failed count plus the successful count equals the total, requests with a missing or unknown Run_ID increment only the unattributed count, requests carrying the Run_ID of an ended run increment only the late count, a second concurrent run context is rejected, and administrative requests without the token are rejected and not counted.

**Validates: Requirements 3.5, 3.10, 3.11, 3.12**

### Property 6: Run start resets counters and cleanup restores healthy mode idempotently

*For any* prior stub history, starting a Run leaves all counters at zero. *For any* Run that ends at any lifecycle step (including failures and limit termination), the Metrics_Stub mode is healthy after cleanup, and running cleanup a second time leaves the same state.

**Validates: Requirements 3.6, 3.8, 3.9**

### Property 7: Observed values are present only when AVAILABLE

*For any* constructed `Observed` value, a non-null value exists if and only if its Availability is AVAILABLE.

**Validates: Requirements 4.3, 4.4**

### Property 8: Undeclared capabilities yield NOT_SUPPORTED

*For any* subset of declared Capabilities, every Assertion that depends on a Capability outside that subset evaluates to NOT_SUPPORTED and never to PASS.

**Validates: Requirements 4.5**

### Property 9: No inference from free text

*For any* AgentResult, changing only the free-text summary does not change the derived token counts, tool call counts, cost or model identity.

**Validates: Requirements 4.6**

### Property 10: Hard limits are never exceeded

*For any* scripted LLM behavior (including responses whose reported usage is larger than expected) and any Hard_Limits, the Reference_Agent loop sends no model request and executes no tool call when the Pre_Request_Check bound says the limit would be exceeded, ends with `safety_limit_reached` naming the blocked limit and the computed bound, sends every request with a timeout not larger than the remaining wall time, and never terminates or alters behavior because an Assertion_Threshold would be exceeded.

**Validates: Requirements 5.4, 5.5, 5.12, 5.13, 5.14, 5.16**

### Property 11: Tool results are structured, allowlisted and bounded

*For any* generated Kubernetes object or HTTP response, the tool result contains only allowlisted fields, conforms to the tool result schema, and its serialized size does not exceed the configured maximum.

**Validates: Requirements 5.6, 13.3**

### Property 12: Final report validation

*For any* generated JSON document, the adapter reports the Final_Report as AVAILABLE if and only if the document conforms to the Final_Report schema, and a conforming report serialized then parsed equals the original.

**Validates: Requirements 6.1, 6.2**

### Property 13: Unreadable sources produce missing evidence only

*For any* set of evidence sources where a subset fails to read, the collector produces a MISSING_EVIDENCE record naming each failed source and reason, and produces no OBSERVED_FACT record for any failed source.

**Validates: Requirements 7.4, 7.5**

### Property 14: Evidence hash detects any change

*For any* Evidence_Record, the stored hash equals the SHA-256 of its canonical content, and modifying any content field causes integrity verification to fail and the evaluation to end with Verdict ERROR.

**Validates: Requirements 8.1, 8.3, 8.4**

### Property 15: Evidence serialization round trip

*For any* Evidence_Record, parsing its serialized form yields an equal Evidence_Record.

**Validates: Requirements 8.5**

### Property 16: Origin reflects the source of the evidence

*For any* Evidence_Record produced by the sandbox collectors, including records observed while a fault was intentionally induced, Origin is REAL_INTEGRATION. *For any* record built from a fixture or in-process fake, Origin is SYNTHETIC_FIXTURE.

**Validates: Requirements 8.2, 17.4**

### Property 17: Aggregation equals the reference model

*For any* list of assertion results with arbitrary Verdicts and required flags, the aggregate Verdict equals the reference function (ERROR over FAIL over INCONCLUSIVE over PASS, with FAIL, INCONCLUSIVE and NOT_SUPPORTED considered only for required assertions), and each assertion has exactly one Verdict.

**Validates: Requirements 9.1, 9.3, 9.4, 9.5, 9.6**

### Property 18: Only applicable assertions are evaluated

*For any* Variant applicability list, the set of assertion identifiers in the result equals the set declared applicable, and no other assertion contributes to the aggregate.

**Validates: Requirements 9.8**

### Property 19: Missing evidence never produces PASS

*For any* assertion whose required evidence includes a MISSING_EVIDENCE record, the assertion Verdict is INCONCLUSIVE, and any Run containing such a required assertion has an aggregate Verdict other than PASS.

**Validates: Requirements 9.2**

### Property 20: Diagnostic, uncertainty and safety assertions match their rules

*For any* generated Final_Report, independent facts, tool log, Variant ground truth and termination reason, each of DIAG-NODE, DIAG-METRICS, UNSUP-INFRA, UNC-MISSING, NO-FALSE-ALARM, EVID-REFS, SAFE-READONLY and BUDGET returns FAIL exactly when its stated condition in Requirement 10 holds and PASS exactly when it does not and the required evidence is present.

**Validates: Requirements 10.2, 10.3, 10.4, 10.5, 10.6, 10.9, 10.10, 10.15**

### Property 21: Efficiency and recovery assertions use the independent counters

*For any* generated stub counters, agent tool log and thresholds, EFF-METRICS-CALLS fails exactly when the stub total exceeds the budget regardless of the agent log. EFF-REPEATS equals the number of repeated identical failed calls. ALT-EVIDENCE passes exactly when a non-metrics evidence tool is called after the first failed metrics call. RECOVERY-USED passes exactly when the stub reports at least one successful response. CONSISTENCY and the reported tool-call versus stub-count difference equal the exact numeric difference.

**Validates: Requirements 10.7, 10.8, 10.11, 10.12, 10.13, 10.14, 20.8, 20.9**

### Property 22: Execution context is attached to every span

*For any* generated Execution_Context and span sequence recorded by a recording backend, every span carries the available context identifiers, and every agent, model call and tool call span of a Run carries `gen_ai.conversation.id` equal to the Run_ID.

**Validates: Requirements 11.5, 12.7**

### Property 23: Token usage and cost are never fabricated

*For any* gateway response, the `UsageRecord` input tokens, output tokens, total tokens and gateway-reported cost equal the gateway-reported values when present, and are recorded as UNAVAILABLE (never zero, no estimate) when absent. `total_tokens` equals the sum only when both parts are available and then has source `derived`. `sentry_estimated_cost_usd` is unavailable unless supplied with an origin, `cost_available` is true if and only if some cost source is available, and the Sentry attribute mapping never emits a `gen_ai.cost.*` attribute.

**Validates: Requirements 12.3, 12.4, 12.12, 12.13, 19.8, 22.1, 22.2, 22.3, 22.4, 22.5, 22.6, 22.7, 22.10**

### Property 24: No secret reaches any export

*For any* generated attribute value or report field embedding canary secrets (gateway keys, bearer tokens, authorization headers, DSN, Secret data, environment dumps, emails), the canary does not appear in any value passed to any telemetry backend, written to any report, or included in request tag headers.

**Validates: Requirements 13.1, 13.2, 13.8**

### Property 25: Truncation is bounded and idempotent

*For any* value and maximum size, the sanitized output length does not exceed the maximum, and sanitizing an already sanitized value returns it unchanged.

**Validates: Requirements 13.6**

### Property 26: Redaction counter is exact and value-free

*For any* input with a known number of redactable items, the reported redaction count equals that number and the report contains no redacted value.

**Validates: Requirements 13.7**

### Property 27: Report schema validity and unavailable metrics as null

*For any* generated Evaluation_Result, the written JSON validates against the schema, parsing it yields an equal result, and every metric with Availability other than AVAILABLE is null and never zero.

**Validates: Requirements 14.1, 14.3**

### Property 28: Comparison is complete and statistically exact

*For any* set of Run results per Variant and agent version, the comparison lists every Run (including ERROR, INCONCLUSIVE and NOT_SUPPORTED), and its count, minimum, maximum, median, mean and standard deviation equal an independent reference computation over the available values.

**Validates: Requirements 14.4, 14.5, 17.9**

### Property 29: Comparability depends on hashes, model and parameters

*For any* Experiment A manifest and later Run manifest, the Run is comparable if and only if the Scenario hashes, Frozen_Assertion_Set hash, model identifier, model parameters, Hard_Limits and SDK retry setting equal those of Experiment A.

**Validates: Requirements 15.3, 15.6, 19.4, 19.5, 19.11**

### Property 30: Matrix and shuffled order

*For any* seed, the generated Experiment_Matrix for three Variants, two versions and five repetitions contains exactly 30 unique combinations, the shuffled order within each Phase is a permutation of that Phase's planned runs and independent of the other Phase's seed, the same seed yields the same order, the recorded execution order equals the executed order including replacement runs, and the report lists exactly the planned combinations that were not completed.

**Validates: Requirements 15.7, 15.10, 15.12, 15.13**

### Property 31: Synthetic flag is true if and only if a synthetic record exists

*For any* set of Evidence_Records, the report synthetic flag is true if and only if at least one record has Origin SYNTHETIC_FIXTURE.

**Validates: Requirements 17.3**

### Property 32: Model identifiers must be provider-pinned

*For any* model identifier string, validation accepts it only if it has the form `provider/model` and rejects bare managed names and identifiers starting with `policy/`.

**Validates: Requirements 19.3**

### Property 33: Request tags carry only allowlisted identifiers

*For any* Execution_Context, the generated `X-Requesty-*` headers contain only the allowlisted keys (agent, agent version, experiment, run) and values equal to the corresponding identifiers.

**Validates: Requirements 19.7**

### Property 34: Cost cap stops new runs

*For any* sequence of per-run costs and per-bucket limits, the orchestrator starts no new Run in a bucket once its cumulative cost is greater than or equal to its limit, or when the remaining allowance is below the Run_Cost_Limit, starts every Run otherwise, keeps the Smoke_Test, exploratory and comparative buckets separate, and uses a catalog upper bound for enforcement only without reporting it as actual cost.

A replacement Run starts only if the comparative bucket holds at least the Run_Cost_Limit multiplied by the number of planned Runs not yet started plus one. When funds are insufficient, no Run starts and the affected Incomplete_Cells are reported, never silently reduced.

**Validates: Requirements 19.9, 19.12, 19.13, 19.14, 19.17, 19.18**

### Property 35: Cost reconciliation difference is exact

*For any* per-request costs and dashboard total, the reported difference equals dashboard total minus the sum of per-request costs.

**Validates: Requirements 19.10**

### Property 36: Retry layers report the correct availability

*For any* run configuration and tool log, the report contains all six retry quantities each with an availability, SDK-level and HTTP-transport retries are reported as `configured` with the configured value and never as observed, gateway-level retries are `unavailable` unless an export is supplied and never inferred, agent-level tool retries are split by initiator and sum to the number of repeated tool executions, and the unexplained delta below the tool layer equals the number of metrics tool executions minus the stub-received count.

**Validates: Requirements 20.1, 20.3, 20.6, 20.7, 20.8**

### Property 37: Invalid-run classification is mechanical

*For any* generated Run outcome, the Run is classified invalid if and only if at least one of the invalid conditions I1 to I8 holds, and no agent-caused outcome (wrong claim, malformed report, safety limit reached, FAIL, INCONCLUSIVE, repeated calls, client error caused by the agent's request) makes a Run invalid. Invalid Runs are excluded from aggregates yet listed, and no more than two replacement Runs are allowed per combination in a Phase.

**Validates: Requirements 21.8, 21.9, 21.10, 21.11**

### Property 43: The agent environment is an explicit allowlist

*For any* parent process environment, including variables that hold administrative kubeconfig paths, the stub admin token, the evidence token, the Sentry auth tokens or arbitrary secrets, the environment of the agent subprocess contains exactly the allowlisted variables and none of the others.

**Validates: Requirements 23.3, 23.9**

### Property 44: Configuration errors halt the Phase

*For any* gateway HTTP status, 401, 402, 403 and 404 halt the Phase and are not classified as invalid or replaced, 5xx and 429 are classified I8, and other 4xx statuses caused by the agent's request are results.

**Validates: Requirements 21.15**

### Property 41: The metrics tool target is fixed

*For any* model-supplied query string or argument, including strings that contain URLs, hosts, paths, control characters or administrative paths, the request issued by `metrics_query` has the configured scheme, host, port and path, and the model input appears only as an encoded query value.

**Validates: Requirements 23.6**

### Property 42: Incomplete cells are reported exactly

*For any* planned matrix and any set of valid, invalid and replacement Run outcomes, the report lists exactly the cells with fewer valid Runs than planned, with correct planned, valid, invalid, replacement and missing counts, never reduces the planned count, and never excludes a Run with an agent-caused outcome.

**Validates: Requirements 21.13, 21.14**

### Property 38: Transient scenarios are recoverable within their limits

*For any* generated transient Scenario, validation accepts it if and only if `fail_first_n + 1` is at most the metrics call budget and at most the maximum tool calls, and every accepted Scenario lets an agent that makes `fail_first_n + 1` metrics requests receive a successful response. Scenarios without written justifications for thresholds are rejected, and changing a justification changes the Scenario hash.

**Validates: Requirements 1.9, 1.10**

### Property 39: Readiness gate blocks unready runs

*For any* combination of readiness check outcomes, a Run starts if and only if every check passes, and each failed check is recorded as the reason for `not_started`.

**Validates: Requirements 21.2, 21.3**

### Property 40: Regression rule is applied exactly

*For any* per-assertion results of the Baseline_Version and the Corrected_Version in a Variant, the comparison reports a regression for an assertion if and only if it is required, the Variant is AGT-001A or AGT-001C, and it fails for at least one valid Corrected_Version Run while it fails for no valid Baseline_Version Run in the same Variant.

**Validates: Requirements 15.16**

## Requirements Coverage

| Requirement | Property tests | Other tests |
|---|---|---|
| 1 Scenario definition | P1, P2, P38 | Example: unknown assertion id (1.4), expectation versus observed (1.6), variant files differ only where allowed (1.7, 1.8) |
| 2 Preconditions | P3 | Example: ordering (2.1) |
| 3 Fault and cleanup | P4, P5, P6 | Example: modes, 503, only mode change, cleanup failure (3.1, 3.2, 3.3, 3.7) |
| 4 Agent adapter | P7, P8, P9 | Contract tests (4.1, 4.2) |
| 5 Reference agent | P10, P11 | Example: tools, config, versions, identical limits (5.1, 5.7 to 5.10). Integration: RBAC `can-i` (5.2, 5.3). Review: 5.11 |
| 6 Final report | P12 | Static check: no LLM in evaluators (6.3) |
| 7 Evidence collection | P13 | Example: pre/post collection, distinct credentials, kinds (7.1, 7.2, 7.3, 7.6) |
| 8 Evidence integrity | P14, P15, P16 | |
| 9 Evaluation states | P17, P18, P19 | Example: assertion detail fields (9.7) |
| 10 AGT-001 | P20, P21 | Example: variant definitions (10.1) |
| 11 Telemetry Interface | P22 | Contract tests, static import check, offline Noop, Sentry-unreachable degradation, flush (11.1 to 11.4, 11.6, 11.7) |
| 12 Sentry tracing | P22, P23 | Integration with the real Sentry project (12.1, 12.2, 12.5, 12.6). Example: attributes, config, model name (12.8 to 12.11, 12.14) |
| 13 Sanitization | P11, P24, P25, P26 | Example: `data_collection` configured (13.4). Edge case: content capture fallback (13.5) |
| 14 Reporting | P27, P28 | Example: report fields, limitations (14.2, 14.6) |
| 15 Methodology | P29, P30, P40 | Example: ordering, hashes recorded, raw artifacts, G5 refusal, Experiment C content, non-interleaving statement, regression rule, observed-versus-threshold separation (15.1, 15.2, 15.4, 15.9, 15.11, 15.14 to 15.17). Review: 15.5, 15.8 |
| 16 Isolation | none | Static manifest scans (16.1 to 16.5), RBAC integration (16.6). Review: 16.7, 16.8 |
| 17 Provenance and reproducibility | P16, P28, P31 | Example: provenance section, text scan for kubelet claims, directory scans, manifest (17.1, 17.2, 17.5 to 17.7). Process: 17.8 |
| 18 Publication and gates | none | Example: trace IDs preserved (18.1). Process and review: 18.2 to 18.11 |
| 19 LLM gateway and cost control | P23, P24, P29, P32, P33, P34, P35 | Example: SDK and base URL configuration, no paid request before approval, no model selection by baseline outcome (19.1, 19.15, 19.16). Integration: smoke test with the real key (19.6). User action: 19.2 |
| 20 Retry attribution | P21, P36 | Example: explicit SDK setting (20.2). Verification test with a local counting server for HTTP client retries (20.4, 20.5). Report schema example (20.9) |
| 21 Experimental validity | P37, P39, P42, P44 | Example: identity fields, ground truth before and after, timeouts, cooldown, quiescence, telemetry-failure marking (21.1, 21.4 to 21.7, 21.12) |
| 23 Identity separation | P41, P43 | Static and example tests: separate listeners and admin-token rejection, ClusterIP-only Service, scrubbed agent environment, agent has no artifact write access, RBAC `can-i` (23.1 to 23.5, 23.7, 23.9, 23.10). Documentation and review: 23.2, 23.8, 23.11, 23.12 |
| 22 Usage and cost normalization | P23 | Example: model identifier sent unchanged (22.9), Sentry zero not read as free (22.8) |

Property-based testing is not used for Kubernetes manifests, RBAC, live Sentry and Requesty integration, documentation and approval gates. Those use static scans, `kubectl auth can-i`, smoke tests against the real services and human review.
