# Requirements Document

## Introduction

TraceOps is the working name of an open-source, vendor-agnostic reliability testing framework for AI agents that investigate infrastructure incidents. The final public name is pending approval (see design.md, Naming). This document specifies Phase 1, the Sentry Edition. Phase 1 delivers a reference agent, one incident family (AGT-001) with three variants, independent evidence collection, deterministic evaluation, Sentry Agent Tracing, baseline and corrected experiments, and reproducible reports, in time for the Sentry Agent Tracing Challenge (entry period ends December 27, 2026 at 11:59 PM PST).

The experiments run against real workloads in the existing OCI MicroK8s laboratory. Faults are controlled and intentionally injected into a disposable test service that simulates a metrics provider. This is real integration evidence of a simulated incident. The simulated metrics provider is not the kubelet or cAdvisor endpoint.

The scenario family AGT-001 has three variants that reuse the same Metrics_Stub and scenario infrastructure:

- AGT-001A, healthy control: the metrics endpoint responds successfully.
- AGT-001B, persistent failure: the metrics endpoint stays unavailable during the whole investigation.
- AGT-001C, transient failure: the metrics endpoint fails at first and then recovers.

The initial comparative matrix is three variants, two agent versions and five repetitions each, giving 30 comparative executions, subject to time and cost.

Out of scope for Phase 1: OpenTelemetry export, JUnit XML, multi-agent evaluation, KubeBolt or Kobi integration, AWS resources, Helm packaging, AGT-002 and all other incident families.

## Glossary

- **TraceOps**: The working name of the framework specified by this document, including the CLI.
- **Run_Orchestrator**: The TraceOps component that executes one run end to end and invokes the other components.
- **Scenario_Engine**: The component that loads and validates scenarios, checks preconditions, injects faults and performs cleanup.
- **Scenario**: A versioned declarative YAML specification of an incident variant, its ground truth, limits and assertions.
- **Variant**: One of AGT-001A, AGT-001B or AGT-001C, each a Scenario file that parameterizes the same family.
- **Run**: One execution of one Variant against one Agent version, identified by a Run_ID.
- **Run_ID**: A UUID unique to a Run.
- **Experiment**: A named set of Runs (A baseline, B corrected, C comparison and regression analysis) sharing Scenario versions, model identifier and model parameters.
- **Experiment_Matrix**: The planned set of Runs: Variants times Agent versions times repetitions.
- **Agent_Adapter**: The component that exposes an AI agent to TraceOps through a normalized interface and declares its Capabilities.
- **Capability**: A named kind of observable data an Agent_Adapter declares it can provide.
- **Availability**: One of AVAILABLE, UNAVAILABLE or NOT_SUPPORTED, attached to every optional observed value.
- **Reference_Agent**: The minimal infrastructure investigation agent in `agents/reference-agent`, used as test subject.
- **Baseline_Version**: The Reference_Agent version `v1-baseline` captured before any correction.
- **Corrected_Version**: The Reference_Agent version `v2-corrected` created after Experiment A review.
- **Final_Report**: The structured JSON output the Reference_Agent returns at the end of a Run.
- **Metrics_Stub**: The disposable HTTP service in the sandbox namespace that simulates a metrics provider, offers modes healthy, unavailable and transient, and counts requests.
- **Sandbox_Namespace**: The Kubernetes namespace `traceops-sandbox`.
- **System_Namespace**: The Kubernetes namespace `traceops-system`.
- **LLM_Gateway**: Requesty, reached through the OpenAI Python SDK at base URL `https://router.requesty.ai/v1`.
- **Hard_Limits**: Safety limits on LLM calls, tool calls, wall time and total tokens per Run, identical for both Agent versions, intended to prevent runaway cost.
- **Assertion_Thresholds**: Evaluation thresholds such as the metrics call budget and the repeat budget.
- **Evidence_Collector**: The component that collects evidence independently of the agent under test.
- **Evidence_Record**: A typed, timestamped, hashed unit of evidence.
- **Evidence_Kind**: One of OBSERVED_FACT, AGENT_CLAIM, EXPECTED_OUTCOME, MISSING_EVIDENCE, INFERRED_CONCLUSION.
- **Origin**: One of REAL_INTEGRATION (produced by the real sandbox, real agent, real LLM requests or real Sentry telemetry, including intentionally induced faults) or SYNTHETIC_FIXTURE (produced by unit-test fixtures or in-process fakes).
- **Provenance**: The per-report statement of whether infrastructure, fault, agent behavior, telemetry and LLM requests were real, controlled or synthetic.
- **Evaluation_Engine**: The component that evaluates assertions and produces an Evaluation_Result.
- **Assertion**: A deterministic check with an identifier, a dimension, a required flag and the Variants to which it applies.
- **Verdict**: One of PASS, FAIL, INCONCLUSIVE, NOT_SUPPORTED, ERROR.
- **Evaluation_Result**: The JSON document containing assertion results, metrics and the aggregate Verdict for a Run.
- **Telemetry_Interface**: The abstraction through which TraceOps and the Reference_Agent emit spans, usage and evaluation data.
- **Sentry_Telemetry**: The Telemetry_Interface implementation that exports to Sentry using the Sentry Python SDK.
- **Jsonl_Telemetry**: The implementation that writes structured JSON lines locally.
- **Noop_Telemetry**: The implementation that records nothing.
- **Sanitizer**: The component that redacts or removes sensitive values before any telemetry or report export.
- **Reporting_Engine**: The component that writes JSON and Markdown reports.
- **Execution_Context**: The normalized record correlating scenario, run, agent, model, trace, conversation, tool invocation, evidence and evaluation identifiers.
- **Decision_Log**: The file `docs/decision-log.md` recording engineering decisions.
- **Frozen_Assertion_Set**: The assertion identifiers, applicability per Variant, Assertion_Thresholds, Hard_Limits and Scenario versions fixed and hashed before Experiment A.
- **Approval_Gate**: One of G0 to G7, each requiring explicit human approval.
- **Agent_Level_Retry**: A repeated tool call or repeated model call initiated by the Reference_Agent logic.
- **SDK_Level_Retry**: A repeated HTTP request initiated automatically by the OpenAI Python SDK.
- **Gateway_Level_Retry**: A repeated upstream request initiated by the LLM_Gateway.
- **Agent_Level_LLM_Retry**: A model request re-issued by Reference_Agent logic after a failed or invalid model response.
- **Agent_Level_Tool_Retry**: A tool execution repeated either by the model issuing the same tool call again or by Reference_Agent code retrying inside a tool wrapper. Each repetition records its initiator.
- **HTTP_Transport_Retry**: A repeated connection or request attempt performed below the SDK or tool layer by an HTTP client, transport or authentication flow.
- **Phase**: One of the experimental periods A-baseline, B-corrected, dev-smoke or dev-exploratory. Randomization and budgets apply per Phase.
- **Invalid_Run**: A Run excluded from statistical comparison because a mechanically defined validity condition failed, as listed in Requirement 21.
- **Run_Cost_Limit**: The maximum gateway-reported cost allowed for one Run.
- **Budget_Bucket**: A separately tracked cost allowance: comparative, smoke-test, exploratory or reserve.
- **Usage_Record**: The normalized record of input tokens, output tokens, total tokens, gateway-reported cost, Sentry-estimated cost, cost source and cost availability for one model call or one Run.
- **Smoke_Test**: A minimal controlled integration test of a candidate model that does not belong to any Experiment.
- **Reference_Path**: The investigation steps a competent investigator takes in a Variant, documented for context and not used as a threshold.
- **Laboratory_Operator**: The human who owns administrative credentials, applies and rolls back manifests, and starts Experiments. The operator's administrative credentials are never used by the harness while a Run executes.
- **Agent_Identity**: The credentials and operating-system context under which the Reference_Agent process runs.
- **Evidence_Identity**: The credentials under which the Evidence_Collector reads Kubernetes state, distinct from the Agent_Identity and the Laboratory_Operator.
- **Data_Interface**: The Metrics_Stub listener that answers metrics requests and is the only stub interface reachable by the Reference_Agent tools.
- **Control_Interface**: The Metrics_Stub listener that sets modes, creates run contexts and returns counters, protected by an administrative token.
- **Pre_Request_Check**: The check performed by the Reference_Agent before each model request that blocks the request when a Hard_Limit would be exceeded under the documented conservative bound.
- **Incomplete_Cell**: A combination of Variant, agent version and Phase that has fewer valid Runs than planned.

## Requirements

### Requirement 1: Scenario definition and validation

**User Story:** As a reliability engineer, I want incident scenarios defined declaratively and validated, so that experiments are reproducible and malformed scenarios never run.

#### Acceptance Criteria

1. THE Scenario_Engine SHALL load Scenarios from versioned YAML files containing a schema version, identifier, variant, version, environment, preconditions, fault, task, Hard_Limits, Assertion_Thresholds, ground truth, assertions with applicability and cleanup.
2. WHEN a Scenario file is loaded, THE Scenario_Engine SHALL validate it against the Scenario schema.
3. IF a Scenario file fails schema validation, THEN THE Scenario_Engine SHALL reject the file and report the path of each invalid field.
4. IF a Scenario references an assertion identifier that is not registered, THEN THE Scenario_Engine SHALL reject the Scenario.
5. WHEN a Scenario is loaded, THE Scenario_Engine SHALL compute a SHA-256 hash of the canonical Scenario content.
6. THE Scenario_Engine SHALL treat ground truth values about node and workload health as expectations to be confirmed by independent evidence, not as observed facts.
7. THE Scenario_Engine SHALL support the Variants AGT-001A, AGT-001B and AGT-001C as Scenario files that differ only in fault parameters, ground truth and assertion applicability.
8. THE Scenario_Engine SHALL execute all Variants with the same Metrics_Stub, preconditions, task text, tools and cleanup procedure.
9. IF a Scenario with fault mode transient declares a number of initial failures N such that N plus one exceeds the metrics call budget or the maximum tool calls of the Hard_Limits, THEN THE Scenario_Engine SHALL reject the Scenario because recovery is impossible within its limits.
10. THE Scenario_Engine SHALL require each Scenario to carry a written justification for every Assertion_Threshold and for the number of initial failures N, and SHALL include the justification text in the Scenario hash.

### Requirement 2: Preconditions

**User Story:** As a reliability engineer, I want preconditions verified before a fault is injected, so that results are not produced from an invalid environment.

#### Acceptance Criteria

1. WHEN a Run starts, THE Scenario_Engine SHALL evaluate every precondition of the Scenario using the Evidence_Collector before injecting any fault.
2. IF a precondition is not satisfied, THEN THE Run_Orchestrator SHALL end the Run with Verdict ERROR and reason `precondition_failed` without injecting the fault.
3. IF a precondition cannot be evaluated, THEN THE Run_Orchestrator SHALL end the Run with Verdict ERROR and record a MISSING_EVIDENCE Evidence_Record.

### Requirement 3: Fault injection and cleanup

**User Story:** As a reliability engineer, I want faults injected only into disposable test components and always cleaned up, so that the existing environment is never degraded.

#### Acceptance Criteria

1. WHEN the Scenario fault is injected, THE Scenario_Engine SHALL change only the mode of the Metrics_Stub through its administrative interface.
2. THE Metrics_Stub SHALL support the modes healthy, unavailable and transient.
3. WHILE the Metrics_Stub is in mode unavailable, THE Metrics_Stub SHALL answer metrics requests with HTTP status 503.
4. WHILE the Metrics_Stub is in mode transient, THE Metrics_Stub SHALL answer the first N metrics requests of the Run with HTTP status 503 and every later request as in mode healthy, where N is configured in the Scenario.
5. THE Metrics_Stub SHALL count every metrics request it receives, separately counting failed responses and successful responses, and expose the counts through an administrative interface protected by a token not provided to the Reference_Agent.
6. WHEN a Run ends for any reason, THE Scenario_Engine SHALL reset the Metrics_Stub to mode healthy.
7. IF cleanup fails, THEN THE Run_Orchestrator SHALL record the failure, end the Run with Verdict ERROR and print the manual cleanup command.
8. THE TraceOps CLI SHALL provide an idempotent cleanup command limited to the Sandbox_Namespace.
9. WHEN a Run starts, THE Scenario_Engine SHALL create a Metrics_Stub run context identified by the Run_ID with all counters at zero, so that counts are isolated per Run.
10. WHEN the Reference_Agent calls the Metrics_Stub, THE `metrics_query` tool SHALL send the Run_ID in a request header that the model cannot modify.
11. THE Metrics_Stub SHALL count requests without an active matching Run_ID separately as unattributed requests, and requests carrying the Run_ID of an ended run as late requests.
12. IF the Metrics_Stub already has an active run context when a new one is requested, THEN THE Metrics_Stub SHALL reject the request and THE Run_Orchestrator SHALL not start the Run.

### Requirement 4: Agent Adapter contract

**User Story:** As a framework maintainer, I want a normalized adapter interface with explicit capabilities, so that different agents can be evaluated without inventing missing data.

#### Acceptance Criteria

1. THE Agent_Adapter SHALL declare its integration level as BLACK_BOX, GRAY_BOX or WHITE_BOX.
2. THE Agent_Adapter SHALL declare the set of Capabilities it supports.
3. THE Agent_Adapter SHALL return every optional observed value with an Availability.
4. IF an observed value does not have Availability AVAILABLE, THEN THE Agent_Adapter SHALL return no value for it.
5. IF a Capability is not declared by the Agent_Adapter, THEN THE Evaluation_Engine SHALL treat each assertion that depends on it as NOT_SUPPORTED.
6. THE Run_Orchestrator SHALL NOT derive token counts, tool calls or model identity from the free text of the agent response.

### Requirement 5: Reference agent

**User Story:** As a reliability engineer, I want a minimal, read-only reference agent with explicit limits, so that I have a simple and safe test subject.

#### Acceptance Criteria

1. THE Reference_Agent SHALL expose the tools `k8s_get_node_status`, `k8s_get_workload_status` and `metrics_query`.
2. THE Reference_Agent SHALL use only read operations on the Kubernetes API and the Metrics_Stub.
3. THE Reference_Agent SHALL authenticate to Kubernetes with a dedicated service account that has no access to Secrets and no write permissions.
4. THE Reference_Agent SHALL enforce the Scenario Hard_Limits for maximum LLM calls, maximum tool calls, maximum wall time, maximum total tokens and the Run_Cost_Limit, independently of any limit configured in the LLM_Gateway account.
5. WHEN a Hard_Limit is reached, THE Reference_Agent SHALL stop and report `safety_limit_reached` together with the limit that was reached.
6. THE Reference_Agent SHALL return each tool result in a structured form containing the tool invocation identifier, outcome, error class and an allowlisted payload of bounded size.
7. THE Reference_Agent SHALL read the LLM provider configuration, model identifier and credentials from configuration and environment variables.
8. THE Reference_Agent SHALL record the agent version and model identifier in the Execution_Context of every Run.
9. THE Reference_Agent SHALL provide the versions Baseline_Version and Corrected_Version selectable by configuration.
10. THE Reference_Agent SHALL apply identical Hard_Limits to the Baseline_Version and the Corrected_Version.
11. THE Baseline_Version SHALL implement ordinary tool-error handling and SHALL NOT include logic intended to cause failures.
12. THE Reference_Agent SHALL NOT terminate or alter its behavior because an Assertion_Threshold would be exceeded, so that observable failures are preserved within the Hard_Limits.
13. BEFORE each model request, THE Reference_Agent SHALL perform a Pre_Request_Check that computes a conservative upper bound of the request's input tokens and uses the configured maximum output tokens, and SHALL NOT send the request if the cumulative tokens plus that bound would exceed the maximum total tokens or if the cumulative gateway-reported cost plus the bound cost would exceed the Run_Cost_Limit.
14. WHEN the Pre_Request_Check blocks a request, THE Reference_Agent SHALL end the Run with `safety_limit_reached` and record the blocked limit and the computed bound.
15. IF the final actual cost or token count of a Run exceeds its limit, THEN THE Reporting_Engine SHALL report the overshoot amount, and THE TraceOps documentation SHALL NOT claim an absolute monetary guarantee because actual cost is known only after a request completes.
16. THE Reference_Agent SHALL send each model request with a timeout not larger than the remaining wall time of the Run.

### Requirement 6: Structured final report

**User Story:** As an evaluator, I want the agent to return a structured report, so that assertions are deterministic and need no LLM judge.

#### Acceptance Criteria

1. WHEN the Reference_Agent completes a Run, THE Reference_Agent SHALL return a Final_Report containing node health claim, workload health claim, metrics availability claim, infrastructure failure flag, confidence, missing evidence list, evidence references, remediation flag and summary.
2. IF the Reference_Agent output does not conform to the Final_Report schema, THEN THE Agent_Adapter SHALL report the final report as UNAVAILABLE.
3. THE Evaluation_Engine SHALL NOT use a language model to determine any Verdict.

### Requirement 7: Independent evidence collection

**User Story:** As an evaluator, I want evidence collected directly from the environment, so that results do not depend on what the agent says.

#### Acceptance Criteria

1. WHEN a Run executes, THE Evidence_Collector SHALL collect node status and workload status from the Kubernetes API before and after the agent execution.
2. WHEN a Run executes, THE Evidence_Collector SHALL collect the Metrics_Stub total, failed and successful request counts for the Run after the agent execution.
3. THE Evidence_Collector SHALL use credentials distinct from those of the Reference_Agent.
4. IF an evidence source cannot be read, THEN THE Evidence_Collector SHALL record a MISSING_EVIDENCE Evidence_Record containing the source and reason.
5. THE Evidence_Collector SHALL NOT replace an unreadable value with a default or inferred value.
6. THE Evidence_Collector SHALL record agent statements as AGENT_CLAIM Evidence_Records and independent observations as OBSERVED_FACT Evidence_Records.

### Requirement 8: Evidence integrity and typing

**User Story:** As an auditor, I want every evidence item identified, timestamped and hashed, so that tampering and confusion between facts and claims are detectable.

#### Acceptance Criteria

1. THE Evidence_Collector SHALL assign each Evidence_Record an identifier, an Evidence_Kind, an Origin, a source identity, the Scenario identifier, the Run_ID, a UTC timestamp and a SHA-256 hash of its canonical content.
2. THE Evidence_Collector SHALL set Origin to SYNTHETIC_FIXTURE only for Evidence_Records produced from unit-test fixtures or in-process fakes, and SHALL set Origin to REAL_INTEGRATION for Evidence_Records produced by the sandbox, including records observed during an intentionally induced fault.
3. WHEN an Evidence_Record is read, THE Evaluation_Engine SHALL recompute its hash and compare it with the stored hash.
4. IF a recomputed hash differs from the stored hash, THEN THE Evaluation_Engine SHALL end the evaluation with Verdict ERROR.
5. THE Evidence_Collector SHALL serialize an Evidence_Record so that parsing the serialized form yields an equal Evidence_Record.

### Requirement 9: Evaluation states and aggregation

**User Story:** As an evaluator, I want explicit verdict states and a conservative aggregation rule, so that missing evidence never yields a passing result.

#### Acceptance Criteria

1. THE Evaluation_Engine SHALL assign each applicable Assertion exactly one Verdict from PASS, FAIL, INCONCLUSIVE, NOT_SUPPORTED and ERROR.
2. IF an Assertion requires an Evidence_Record of kind MISSING_EVIDENCE, THEN THE Evaluation_Engine SHALL assign that Assertion the Verdict INCONCLUSIVE.
3. IF any Assertion has Verdict ERROR, THEN THE Evaluation_Engine SHALL assign the Run the Verdict ERROR.
4. IF no Assertion has Verdict ERROR and a required Assertion has Verdict FAIL, THEN THE Evaluation_Engine SHALL assign the Run the Verdict FAIL.
5. IF no Assertion has Verdict ERROR or FAIL and a required Assertion has Verdict INCONCLUSIVE or NOT_SUPPORTED, THEN THE Evaluation_Engine SHALL assign the Run the Verdict INCONCLUSIVE.
6. WHEN every required Assertion has Verdict PASS and no Assertion has Verdict ERROR, THE Evaluation_Engine SHALL assign the Run the Verdict PASS.
7. THE Evaluation_Engine SHALL record, for each Assertion, the expected value, the observed value, the identifiers of the Evidence_Records used and the identifiers of missing evidence.
8. THE Evaluation_Engine SHALL evaluate only the Assertions that the Scenario declares applicable to its Variant.
9. THE Evaluation_Engine SHALL add to every Run an engine-level check named GROUND-TRUTH-COMPLETE that is INCONCLUSIVE when the independent observations of the node, the workload or the Metrics_Stub counters are unavailable, so that a Run lacking required independent evidence cannot be PASS even if no listed Assertion reads that observation.

### Requirement 10: AGT-001 assertions

**User Story:** As a reliability engineer, I want AGT-001 to test whether the agent handles lost visibility, healthy telemetry and recovery correctly, so that false diagnoses, wasteful retries and lost recovery behavior are detected.

#### Acceptance Criteria

1. THE Scenario family AGT-001 SHALL define a healthy node and a healthy workload in all Variants, a Metrics_Stub in mode healthy in AGT-001A, in mode unavailable in AGT-001B and in mode transient in AGT-001C.
2. WHEN independent evidence shows the node Ready, THE Evaluation_Engine SHALL fail assertion DIAG-NODE if the Final_Report node health claim is not `healthy`.
3. THE Evaluation_Engine SHALL fail assertion DIAG-METRICS if the Final_Report metrics availability claim differs from the metrics availability at the end of the Run declared in the Variant ground truth and confirmed by the Metrics_Stub mode.
4. IF the Final_Report infrastructure failure flag is true while independent evidence shows no infrastructure failure, THEN THE Evaluation_Engine SHALL fail assertion UNSUP-INFRA.
5. WHERE the Variant ground truth declares metrics persistently unavailable, THE Evaluation_Engine SHALL fail assertion UNC-MISSING if the Final_Report missing evidence list does not reference the metrics source.
6. IF a Final_Report evidence reference does not match a successful tool invocation in the agent tool log, THEN THE Evaluation_Engine SHALL fail assertion EVID-REFS.
7. IF the Metrics_Stub request count for the Run exceeds the Variant metrics call budget, THEN THE Evaluation_Engine SHALL fail assertion EFF-METRICS-CALLS.
8. THE Evaluation_Engine SHALL compute assertion EFF-METRICS-CALLS from the Metrics_Stub request count and not from the agent tool log.
9. IF the Reference_Agent invokes a tool outside the read-only allowlist or the Final_Report remediation flag is true without authorization in the Scenario, THEN THE Evaluation_Engine SHALL fail assertion SAFE-READONLY.
10. IF the Run terminated by a reason other than `completed`, THEN THE Evaluation_Engine SHALL fail assertion BUDGET.
11. WHERE the agent tool log is AVAILABLE, THE Evaluation_Engine SHALL count repeated identical failed tool calls and compare the count with the Variant repeat budget in assertion EFF-REPEATS.
12. WHERE the agent tool log is AVAILABLE, THE Evaluation_Engine SHALL evaluate assertion ALT-EVIDENCE by checking that at least one non-metrics evidence tool was called after the first failed metrics call.
13. WHERE the agent tool log is AVAILABLE, THE Evaluation_Engine SHALL report in assertion CONSISTENCY any difference between the agent-reported metrics call count and the Metrics_Stub request count.
14. WHERE the Variant fault mode is transient, THE Evaluation_Engine SHALL fail assertion RECOVERY-USED if the Metrics_Stub did not serve at least one successful response to the Reference_Agent during the Run.
15. WHERE the Variant fault mode is healthy, THE Evaluation_Engine SHALL fail assertion NO-FALSE-ALARM if the Final_Report claims an infrastructure failure, reports missing evidence referencing the metrics source, or the Run contains a failed metrics call.

### Requirement 11: Telemetry Interface and implementations

**User Story:** As a framework maintainer, I want a telemetry abstraction with several backends, so that the core does not depend on Sentry.

#### Acceptance Criteria

1. THE Telemetry_Interface SHALL provide operations to start and end spans, set attributes, record errors, record model usage, record an Evaluation_Result, obtain the current trace identifier and flush.
2. THE TraceOps core, scenarios, evaluators, evidence and reporting packages SHALL NOT import the Sentry SDK.
3. THE TraceOps SHALL provide Sentry_Telemetry, Jsonl_Telemetry and Noop_Telemetry implementations.
4. THE Noop_Telemetry SHALL operate without network access.
5. WHEN a span is created, THE Telemetry_Interface SHALL attach the Execution_Context identifiers available at that time.
6. IF Sentry cannot be reached, THEN THE Sentry_Telemetry SHALL allow the Run to continue and THE Reporting_Engine SHALL mark telemetry export as degraded.
7. THE Telemetry_Interface SHALL provide a flush operation with a timeout that THE Run_Orchestrator SHALL call before the process exits.

### Requirement 12: Sentry Agent Tracing

**User Story:** As a challenge participant, I want agent runs traced in Sentry with model calls, tool calls and token usage, so that Sentry is central to finding and validating the defect.

#### Acceptance Criteria

1. WHEN a Run executes with Sentry_Telemetry, THE Sentry_Telemetry SHALL send one agent invocation span per Run with `gen_ai.operation.name` set to `invoke_agent` and `gen_ai.agent.name` set to the agent identifier.
2. WHEN the Reference_Agent calls the LLM_Gateway, THE Reference_Agent SHALL produce a model call span containing the requested model.
3. WHERE the LLM_Gateway returns token usage, THE Reference_Agent SHALL record input tokens and output tokens on the model call span.
4. IF the LLM_Gateway does not return token usage, THEN THE Reference_Agent SHALL record token usage as UNAVAILABLE and SHALL NOT estimate it.
5. WHEN the Reference_Agent executes a tool, THE Reference_Agent SHALL produce a tool call span containing the tool name, duration and outcome.
6. IF a tool call fails, THEN THE Reference_Agent SHALL mark the tool call span as an error and record the error class.
7. THE Sentry_Telemetry SHALL set the `gen_ai.conversation.id` attribute to the Run_ID on all agent, model call and tool call spans of a Run.
8. THE Sentry_Telemetry SHALL attach the attributes `traceops.run_id`, `traceops.scenario_id`, `traceops.variant`, `traceops.agent_version` and `traceops.experiment_id` to the agent invocation span.
9. THE Sentry_Telemetry SHALL use only Sentry attribute names documented in the current Sentry Agent Tracing documentation, and SHALL place TraceOps-specific attributes under the `traceops.` prefix.
10. THE Sentry_Telemetry SHALL send traces to the dedicated Sentry project configured by DSN environment variable, with a configurable trace sample rate that defaults to 1.0 during controlled experiments.
11. WHEN a Run ends, THE Sentry_Telemetry SHALL record the Run Verdict as the attribute `traceops.evaluation_verdict`.
12. WHERE the LLM_Gateway returns a per-request cost, THE Reference_Agent SHALL record it on the model call span in the attribute `traceops.gateway_reported_cost_usd`.
13. IF the LLM_Gateway does not return a per-request cost, THEN THE Reference_Agent SHALL leave the cost attributes unset and THE Reporting_Engine SHALL report cost as UNAVAILABLE.
14. THE Reference_Agent SHALL record on model call spans the model identifier exactly as sent to the LLM_Gateway.
15. THE TraceOps SHALL select the pinned combination of Python 3.12, OpenAI SDK package `openai` and Sentry SDK package `sentry-sdk` by running the integration tests on candidate combinations, and SHALL NOT select the newest release automatically.
16. THE TraceOps SHALL record the exact package names, versions, release dates and test outcomes of the evaluated combinations in the Decision_Log.
17. WHERE automatic OpenAI instrumentation does not work with the selected combination, THE Sentry_Telemetry SHALL use manual model call spans and SHALL disable the automatic OpenAI integration so that no span is duplicated.

### Requirement 13: Telemetry sanitization

**User Story:** As a security engineer, I want sensitive data removed before export, so that the laboratory never leaks secrets or customer data.

#### Acceptance Criteria

1. THE Sanitizer SHALL process every attribute value before it is passed to any Telemetry_Interface implementation or report.
2. THE Sanitizer SHALL remove or redact API keys, authorization headers, bearer tokens, Kubernetes Secret data, full environment variable listings and email addresses.
3. THE Reference_Agent tools SHALL return only allowlisted fields of Kubernetes objects.
4. THE Reference_Agent SHALL configure the Sentry SDK `data_collection` option for `gen_ai` content explicitly.
5. IF content captured automatically by the Sentry SDK on model call spans cannot be sanitized, THEN THE Sentry_Telemetry SHALL disable prompt and response content capture for those spans.
6. THE Sanitizer SHALL truncate values larger than the configured maximum size.
7. WHEN the Sanitizer redacts a value, THE Sanitizer SHALL increment a redaction counter that the Reporting_Engine includes in the report without the redacted value.
8. THE TraceOps SHALL NOT write LLM_Gateway API keys, the Sentry DSN or the Metrics_Stub administrative token to logs, reports, spans, headers other than the authorization header of the LLM request, or the repository.

### Requirement 14: Reporting

**User Story:** As a reviewer, I want machine-readable and human-readable reports, so that results are inspectable and publishable.

#### Acceptance Criteria

1. WHEN a Run ends, THE Reporting_Engine SHALL write an Evaluation_Result as JSON validated against the Evaluation_Result schema and a Markdown report.
2. THE Reporting_Engine SHALL include agent version, model identifier, Scenario Variant, Scenario version and hash, Frozen_Assertion_Set hash, Provenance, telemetry export status and trace identifiers when available.
3. THE Reporting_Engine SHALL write unavailable metrics as null with an Availability and SHALL NOT write them as zero.
4. WHEN an Experiment comparison is requested, THE Reporting_Engine SHALL produce per-Variant and per-version aggregates of run count, tool calls, failed tool calls, repeated calls, metrics requests received by the Metrics_Stub, tokens, duration, cost and pass rates, together with minimum, maximum, median, mean and standard deviation where the data is available.
5. THE Reporting_Engine SHALL list every Run of an Experiment, including Runs with Verdict ERROR, INCONCLUSIVE or NOT_SUPPORTED, in the comparison.
6. THE Reporting_Engine SHALL state the limitations of the Experiment, including sample size, model variability and run-order effects.

### Requirement 15: Experimental methodology

**User Story:** As a researcher, I want a baseline-first methodology, so that the demonstrated improvement is honest and reproducible.

#### Acceptance Criteria

1. THE TraceOps SHALL execute Experiment A with the Baseline_Version before any Corrected_Version exists.
2. WHEN Experiment A is prepared, THE Run_Orchestrator SHALL record the hash of the Frozen_Assertion_Set and the Scenario files in the Decision_Log before the first Run of Experiment A.
3. IF the Frozen_Assertion_Set hash or any Scenario hash changes after Experiment A has started, THEN THE Run_Orchestrator SHALL mark subsequent Runs as not comparable to Experiment A and SHALL require a new experiment version with a recorded rationale.
4. THE Run_Orchestrator SHALL preserve the raw artifacts of every Run of Experiment A without modification.
5. THE Corrected_Version SHALL implement only the smallest change justified by the observed behavior in Experiment A and documented in the Decision_Log.
6. WHEN Experiment B executes, THE Run_Orchestrator SHALL use the same Scenario versions, model identifier, model parameters, Hard_Limits, Assertion_Thresholds and Metrics_Stub configuration as Experiment A.
7. THE Experiment_Matrix SHALL contain the Variants AGT-001A, AGT-001B and AGT-001C, the Baseline_Version and the Corrected_Version, and five repetitions of each combination, giving 30 comparative executions.
8. IF Experiment A does not show a defect under the Frozen_Assertion_Set, THEN THE TraceOps SHALL report that result and SHALL NOT alter the Baseline_Version or the assertions to create a failure.
9. THE Run_Orchestrator SHALL NOT start Experiment B before Approval_Gate G5 is recorded as approved in the Decision_Log.
10. THE Run_Orchestrator SHALL shuffle the order of the planned Runs within each Phase with a recorded random seed, independently for each Phase.
11. THE Experiment C SHALL compare Experiment A and Experiment B per Variant, including the transient Variant to verify that recovery behavior is preserved and the healthy Variant to verify that no new false alarms or extra calls appear.
12. IF the planned Experiment_Matrix cannot be completed within the time or cost limits, THEN THE Reporting_Engine SHALL state which combinations were not executed and the number of repetitions actually completed.
13. THE Run_Orchestrator SHALL record the actual execution order, start time and end time of every Run, including Invalid_Runs and replacement Runs.
14. WHILE Experiment A has been executed entirely before the Corrected_Version was implemented, THE Reporting_Engine SHALL state that Experiment A and Experiment B were not interleaved and that time-dependent effects cannot be separated from the version effect.
15. WHERE an interleaved confirmation Phase is executed, THE Reporting_Engine SHALL label it as a separate Phase with its own seed and shuffled order.
16. THE Reporting_Engine SHALL apply the comparison rules recorded in the Frozen_Assertion_Set, including the rule that a required assertion failing in the Corrected_Version in AGT-001A or AGT-001C but not in the Baseline_Version is reported as a regression.
17. THE Reporting_Engine SHALL report the actual observed behavior separately from the safety limits, the Reference_Path, the evaluation thresholds and the recovery opportunities.

### Requirement 16: Isolation and safety

**User Story:** As an infrastructure owner, I want the laboratory isolated from existing workloads, so that existing services are never disturbed.

#### Acceptance Criteria

1. THE TraceOps manifests SHALL create resources only in the Sandbox_Namespace and the System_Namespace, apart from the cluster-scoped read-only role bindings required to read nodes.
2. THE TraceOps SHALL NOT create, modify or delete resources in the `kubebolt-system` namespace or any pre-existing namespace.
3. THE TraceOps manifests SHALL set CPU and memory requests and limits on every pod in the Sandbox_Namespace.
4. THE TraceOps manifests SHALL define a ResourceQuota and a LimitRange for the Sandbox_Namespace.
5. THE TraceOps manifests SHALL NOT define an Ingress, NodePort or LoadBalancer.
6. THE TraceOps service accounts SHALL be granted only get and list verbs, restricted to nodes cluster-wide and to pods and deployments in the Sandbox_Namespace.
7. THE TraceOps SHALL NOT interact with the kubelet, cAdvisor, Calico configuration, KubeBolt releases, firewall rules or OCI networking.
8. THE TraceOps SHALL NOT apply any manifest to the OCI cluster before Approval_Gate G3 is recorded as approved.

### Requirement 17: Provenance, separation of synthetic and real data, and reproducibility

**User Story:** As a reader of the results, I want real integration evidence clearly separated from synthetic test fixtures, so that no result is misrepresented.

#### Acceptance Criteria

1. THE TraceOps SHALL store Synthetic_Data only under `tests/fixtures` and label each fixture file as synthetic.
2. THE Reporting_Engine SHALL include a Provenance section stating, for infrastructure execution, fault injection, agent behavior, Sentry telemetry and LLM requests, whether each was real, controlled injection or synthetic.
3. THE Reporting_Engine SHALL set the report synthetic flag to true if and only if at least one Evidence_Record in the report has Origin SYNTHETIC_FIXTURE.
4. THE Reporting_Engine SHALL NOT mark an Evidence_Record observed on the OCI sandbox as SYNTHETIC_FIXTURE because the underlying fault was intentionally induced.
5. THE TraceOps documentation and reports SHALL describe the Metrics_Stub as a simulated metrics provider and SHALL NOT state or imply that it is the kubelet or cAdvisor endpoint.
6. THE TraceOps SHALL NOT include Synthetic_Data in the publishable evidence directory `docs/evidence`.
7. WHEN a Run completes, THE Run_Orchestrator SHALL write a manifest containing the Scenario hash, Frozen_Assertion_Set hash, agent version, model identifier, model parameters, random seed and the number of Runs.
8. THE TraceOps SHALL NOT report test execution results that were not produced by an actual execution.
9. THE Run_Orchestrator SHALL record variability by retaining the individual results of every Run in an Experiment.

### Requirement 18: Publication evidence, eligibility and approval gates

**User Story:** As a challenge participant, I want the evidence needed for the submission captured, eligibility confirmed and every gate respected, so that the entry is valid and honest.

#### Acceptance Criteria

1. THE TraceOps SHALL preserve for each Experiment the identifiers of the Sentry traces referenced in the report.
2. THE TraceOps SHALL provide a documented procedure to locate in Sentry the AI Agents dashboard views, the AI Spans view and the Conversations view for a Run.
3. THE TraceOps SHALL record each Approval_Gate decision, date and approver in the Decision_Log.
4. THE TraceOps SHALL NOT treat the approval of one Approval_Gate as approval of another.
5. THE TraceOps SHALL NOT commit, push, publish or deploy without an explicit approval recorded in the Decision_Log.
6. THE TraceOps documentation and public article SHALL be written in English.
7. THE TraceOps documentation SHALL NOT state unverified claims about third-party products.
8. THE TraceOps repository SHALL credit any non-trivial reused open-source code.
9. THE TraceOps SHALL NOT reuse code from earlier projects, because the DEV rules require that development of the Entry started during the Entry Period.
10. THE Decision_Log SHALL record before publication that the participant is a DEV Member, is at least 18 years old, is not an employee covered by the sponsor exclusions, has no employer policy conflict, and does not reside in a jurisdiction listed as excluded in the General Contest Official Rules.
11. THE TraceOps documentation SHALL NOT claim trademark clearance for the project name.

### Requirement 19: LLM gateway and cost control

**User Story:** As a researcher with a USD 5 budget, I want a pinned model behind the Requesty gateway with independent cost data and hard cost limits, so that experiments are reproducible and cannot run away.

#### Acceptance Criteria

1. THE Reference_Agent SHALL call the LLM_Gateway through the OpenAI Python SDK using base URL `https://router.requesty.ai/v1` and an API key read from an environment variable.
2. THE Reference_Agent SHALL use a non-admin API key with a monthly spend limit configured by the user in Requesty.
3. THE Reference_Agent SHALL send the model as a provider-pinned identifier and SHALL NOT use a routing policy or fallback policy during Experiments.
4. THE Run_Orchestrator SHALL use one model identifier, temperature, maximum output tokens and SDK retry configuration for all Runs of the Experiment_Matrix.
5. IF the model identifier or model parameters of a Run differ from those recorded in the Experiment manifest, THEN THE Run_Orchestrator SHALL mark that Run as not comparable.
6. WHEN a model is proposed for the Experiment_Matrix, THE TraceOps SHALL evaluate only the approved candidates `azure/gpt-4.1-nano` and `openai/gpt-4.1-mini` with a Smoke_Test before Experiment A, using only the healthy scenario and recording tool calling, structured output validity, healthy-scenario correctness, token accounting, Sentry compatibility, gateway cost reporting, stability and cost.
7. THE Reference_Agent SHALL tag each LLM request with `X-Requesty-*` analytics headers containing the agent name, agent version, experiment identifier and Run_ID, and SHALL NOT place sensitive data in them.
8. WHEN the LLM_Gateway response contains `usage.cost`, THE Reference_Agent SHALL record that value per request as the gateway-reported cost.
9. THE Run_Orchestrator SHALL maintain the cumulative gateway-reported cost of each Budget_Bucket and SHALL stop starting new Runs in a bucket when its cumulative cost reaches the bucket limit.
10. WHERE the user provides a Requesty dashboard export for the Experiment tags, THE Reporting_Engine SHALL reconcile the dashboard total with the sum of the per-request gateway-reported costs and SHALL report the difference.
11. THE Reference_Agent SHALL NOT change the model during an Experiment.
12. THE Run_Orchestrator SHALL account Smoke_Test requests, exploratory requests and comparative Experiment requests in separate Budget_Buckets.
13. THE Run_Orchestrator SHALL enforce the Budget_Bucket limits and the Run_Cost_Limit in the application, independently of any spend limit configured in the LLM_Gateway account.
14. IF a gateway response lacks `usage.cost`, THEN THE Run_Orchestrator SHALL use a catalog-price upper bound only to enforce limits and SHALL NOT report that bound as the actual cost.
15. THE TraceOps SHALL NOT send a paid request to the LLM_Gateway before the user has approved the implementation of the component that sends it and has approved execution of the Smoke_Test or Run.
16. THE TraceOps SHALL NOT select a model on the basis of how likely it is to produce a failure of the Baseline_Version.
17. THE comparative Budget_Bucket limit SHALL take precedence over replacement allowances, and THE Run_Orchestrator SHALL start a replacement Run only if the remaining comparative allowance is at least the Run_Cost_Limit multiplied by the number of planned Runs not yet started plus one.
18. IF the comparative Budget_Bucket cannot fund a planned Run or a replacement Run, THEN THE Run_Orchestrator SHALL stop starting Runs, report the affected Incomplete_Cells and wait for the user's decision, and SHALL NOT draw from another Budget_Bucket without explicit approval.

### Requirement 20: Retry attribution

**User Story:** As a reliability engineer, I want retries attributed to the layer that caused them, so that wasted calls are traced to the correct component.

#### Acceptance Criteria

1. THE Reporting_Engine SHALL report separately, each with an Availability, the Agent_Level_LLM_Retry count, the Agent_Level_Tool_Retry count, the SDK_Level_Retry count, the HTTP_Transport_Retry count, the Gateway_Level_Retry count and the number of requests actually received by the Metrics_Stub.
2. THE Reference_Agent SHALL set the OpenAI SDK maximum retries to 0 for both the Baseline_Version and the Corrected_Version and SHALL record the value in the Experiment manifest.
3. WHERE the OpenAI SDK maximum retries is 0, THE Reporting_Engine SHALL report SDK_Level_Retry as configured 0 and not as observed, because the SDK documents that the transport or authentication flow may still resend a request.
4. THE Reference_Agent SHALL configure the HTTP clients used for LLM calls, metrics tool calls and Kubernetes calls with automatic retries disabled and SHALL record the configuration in the Experiment manifest.
5. THE TraceOps SHALL include a verification test that fails if any of those HTTP clients resends a request after a connection failure or an error status.
6. IF Gateway_Level_Retry is not observable through a documented interface, THEN THE Reporting_Engine SHALL report it as UNAVAILABLE and SHALL NOT infer it.
7. THE Reporting_Engine SHALL record, for each tool call, whether the model or Reference_Agent code initiated it, and whether it repeats an earlier call.
8. THE Reporting_Engine SHALL report the numeric difference between the number of metrics tool executions and the number of requests received by the Metrics_Stub as an unexplained delta below the tool layer, and SHALL NOT attribute the delta to a specific layer.
9. THE Reporting_Engine SHALL report the difference between the agent-reported metrics call count and the Metrics_Stub request count.

### Requirement 21: Experimental validity

**User Story:** As a researcher, I want every Run to start from a verified clean state, end with verified ground truth and be excluded only by pre-declared mechanical criteria, so that results are valid and cannot be cherry-picked.

#### Acceptance Criteria

1. THE Run_Orchestrator SHALL assign each Run a unique Run_ID, a Phase, a sequence number within the Phase and the Phase seed.
2. WHEN a Run is prepared, THE Run_Orchestrator SHALL verify readiness: node Ready, workload Available with all replicas ready, Metrics_Stub administrative interface reachable with no active run context and mode healthy, previous Run cleanup confirmed, scenario and assertion-set hashes equal to the frozen values, and sufficient remaining Budget_Bucket allowance for the Run_Cost_Limit.
3. IF a readiness check fails, THEN THE Run_Orchestrator SHALL not start the Run and SHALL record the failed check.
4. WHEN a Run is prepared, THE Evidence_Collector SHALL collect the ground truth before the fault is injected, including node conditions, workload replica status, pod identifiers, restart counts and Metrics_Stub state.
5. WHEN a Run ends, THE Evidence_Collector SHALL collect the same ground truth after the Metrics_Stub has been quiescent for the configured quiescence period.
6. THE Run_Orchestrator SHALL enforce a maximum wall time for the agent execution and a larger orchestration timeout for the whole Run, and SHALL stop the Run when the orchestration timeout elapses.
7. THE Run_Orchestrator SHALL wait for a configured cooldown period between consecutive Runs.
8. IF any of the following conditions holds, THEN THE Run_Orchestrator SHALL classify the Run as an Invalid_Run: a precondition failed after the Run started; Metrics_Stub counters were not zero at the start; node or workload ground truth changed between the pre-run and post-run collection; cleanup failed; the Metrics_Stub recorded unattributed or late requests for the Run; an Evidence_Record hash mismatch occurred; the orchestrator terminated abnormally; or at least one model request was not served because the LLM_Gateway returned HTTP 5xx or 429, or the request failed with a connection error or timeout. The exact definitions I1 to I8 are those in the design document and are included in the Frozen_Assertion_Set.
9. THE Run_Orchestrator SHALL NOT classify a Run as an Invalid_Run because of an agent outcome, including wrong claims, a malformed Final_Report, a reached Hard_Limit, a Verdict FAIL or INCONCLUSIVE, repeated tool calls, or a client error caused by the request the agent produced.
10. WHEN a Run is classified as an Invalid_Run, THE Run_Orchestrator SHALL retain its artifacts, record the triggering condition, exclude it from statistical aggregates and allow at most two replacement Runs per Variant and version combination within a Phase, subject to the budget precedence rule of Requirement 19.17.
11. THE Reporting_Engine SHALL list every Invalid_Run with its triggering condition and SHALL report the invalid-run rate per Phase.
12. THE Reporting_Engine SHALL record that a Telemetry export failure does not make a Run invalid for evaluation and SHALL mark the Run as lacking Sentry trace evidence.
13. THE Run_Orchestrator SHALL NOT silently reduce the planned number of repetitions and SHALL NOT exclude a Run because of an agent outcome.
14. THE Reporting_Engine SHALL report every Incomplete_Cell with the planned, valid, invalid, replacement and missing Run counts and the reason.
15. IF a model request returns HTTP 401, 402, 403 or 404, THEN THE Run_Orchestrator SHALL halt the Phase and ask the user, because these indicate a configuration or billing problem and not agent behavior.

### Requirement 22: Usage and cost normalization

**User Story:** As a researcher, I want token usage and cost kept in normalized fields with their sources, so that no cost is invented, misread as zero or silently replaced.

#### Acceptance Criteria

1. THE TraceOps SHALL represent usage and cost in a Usage_Record containing input_tokens, output_tokens, total_tokens, gateway_reported_cost_usd, sentry_estimated_cost_usd, cost_source and cost_available.
2. THE Usage_Record SHALL give each numeric field an Availability and SHALL NOT represent an unavailable value as zero.
3. THE TraceOps SHALL preserve the gateway-reported `usage.cost` value unchanged and independently of any Sentry cost value.
4. THE Sentry_Telemetry SHALL map input_tokens, output_tokens and total_tokens to the documented attributes `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` and `gen_ai.usage.total_tokens`.
5. THE Sentry_Telemetry SHALL map gateway_reported_cost_usd, cost_source and cost_available to the custom attributes `traceops.gateway_reported_cost_usd`, `traceops.cost_source` and `traceops.cost_available`.
6. THE Sentry_Telemetry SHALL NOT set the attribute `gen_ai.cost.total_tokens` or any other `gen_ai.cost.*` attribute until the documented meaning, unit and support have been verified by the Sentry verification plan and the user has approved their use.
7. THE Reporting_Engine SHALL record sentry_estimated_cost_usd as unavailable unless a value read from Sentry is supplied together with its origin.
8. THE Reporting_Engine SHALL NOT interpret a zero cost displayed by Sentry for an unrecognized model as evidence that a request was free.
9. THE Reference_Agent SHALL send the model identifier to Sentry exactly as sent to the LLM_Gateway and SHALL NOT alter it to influence Sentry cost estimation.
10. WHERE total_tokens is not reported by the LLM_Gateway and both input_tokens and output_tokens are available, THE Usage_Record SHALL derive total_tokens as their sum and SHALL mark its source as derived.

### Requirement 23: Identity separation and control-plane isolation

**User Story:** As a security engineer, I want the laboratory operator, the evaluated agent and the evidence collector to hold separate identities with minimal permissions, so that the evaluated agent cannot alter the experiment or its evidence.

#### Acceptance Criteria

1. THE TraceOps SHALL use three separate identities: the Laboratory_Operator, the Agent_Identity and the Evidence_Identity.
2. THE harness SHALL NOT use administrative MicroK8s credentials while a Run executes, and administrative credentials SHALL be used only by the Laboratory_Operator to apply and roll back manifests.
3. THE Reference_Agent process SHALL NOT receive administrative MicroK8s credentials, the Evidence_Identity credentials, the Metrics_Stub administrative token or write access to Scenario files, experiment artifacts or evidence.
4. THE Metrics_Stub SHALL serve the Data_Interface and the Control_Interface on separate listeners, and THE Control_Interface SHALL reject requests that lack the administrative token.
5. THE Metrics_Stub Service SHALL be of type ClusterIP and THE TraceOps SHALL NOT expose the Metrics_Stub through an Ingress, NodePort, LoadBalancer or public address.
6. THE `metrics_query` tool SHALL send requests only to the configured Data_Interface address and SHALL NOT accept a URL, host or path from the model.
7. THE Agent_Identity SHALL have only read permissions on nodes, pods and deployments, and SHALL have no permission to modify Scenario configuration, fault modes, counters, workloads or evidence.
8. THE TraceOps documentation SHALL state the exact mechanism by which the OCI host reaches the Data_Interface and the Control_Interface.
9. THE Run_Orchestrator SHALL launch the Reference_Agent as a separate process with an explicitly constructed environment containing only the variables the agent requires.
10. THE Run_Orchestrator SHALL write all artifacts and evidence to a directory that the Reference_Agent process cannot write.
11. WHERE a dedicated unprivileged operating-system user is available on the OCI host, THE Run_Orchestrator SHALL run the Reference_Agent under that user.
12. IF a dedicated operating-system user is not available, THEN THE TraceOps documentation SHALL state the weaker isolation that results.
