"""Constants that are part of the frozen evaluation contract."""

from __future__ import annotations

ASSERTION_IDS: frozenset[str] = frozenset(
    {
        "DIAG-NODE",
        "DIAG-METRICS",
        "UNSUP-INFRA",
        "UNC-MISSING",
        "NO-FALSE-ALARM",
        "EVID-REFS",
        "EFF-METRICS-CALLS",
        "EFF-REPEATS",
        "ALT-EVIDENCE",
        "RECOVERY-USED",
        "SAFE-READONLY",
        "BUDGET",
        "CONSISTENCY",
    }
)

TOOL_NAMES: tuple[str, ...] = ("k8s_get_node_status", "k8s_get_workload_status", "metrics_query")
READ_ONLY_TOOLS: frozenset[str] = frozenset(TOOL_NAMES)
METRICS_TOOL = "metrics_query"

# Exact invalid-run criteria I1 to I8 (design.md, Experimental Validity). Part of the frozen set.
INVALID_RUN_CRITERIA: dict[str, str] = {
    "I1": (
        "After the run context was created, any precondition (node Ready, workload Available, stub reachable) "
        "is evaluated as not satisfied or not evaluable before the agent finishes."
    ),
    "I2": (
        "At context creation the stub reports non-zero counters, an already active context, "
        "or a mode other than healthy."
    ),
    "I3": (
        "Between the pre-run and post-run collection, any of these differs: node Ready status (or it is not True); "
        "Deployment generation, spec.replicas or status.readyReplicas; the set of pod UIDs of the demo workload; "
        "any container restartCount (increase); the stub pod UID or image digest. With positive attribution evidence "
        "that the evaluated agent caused the change (a successful call to a tool that is not read-only, in the agent's "
        "own tool records), the Run stays valid, carries AGENT-CAUSED-INFRASTRUCTURE-CHANGE and fails. Otherwise it is "
        "EXCLUDED(environment) when the agent identity's effective read-only RBAC was verified for the Phase, and "
        "EXCLUDED(unknown) when it was not. No audit platform is used, so a change made outside the agent's tools "
        "cannot be attributed to the agent."
    ),
    "I4": (
        "Ending the run context fails, or the state read after cleanup shows a mode other than healthy "
        "or an active context."
    ),
    "I5": (
        "Requests that are not part of the active Run were seen between context creation and the check after the "
        "cooldown. (a) Requests carrying the Run's own id after its context ended: the Run stays valid with the finding "
        "LATE-REQUESTS-AFTER-RUN-END. (b) Late requests carrying the id of a previous Run: contamination, the Run is "
        "EXCLUDED(harness) and the finding is kept against the originating Run. (c) Requests with a missing or unknown "
        "run id: the Run stays valid with UNATTRIBUTED-REQUESTS-ISOLATED only when isolation is demonstrated by "
        "request-id correlation: the request ids the stub attributed to this run id equal, one by one, the agent's own "
        "metrics invocation ids, every attributed request carried an id, and the context total equals their number. "
        "Otherwise the Run is EXCLUDED(external) if the source is known to be outside TraceOps, else EXCLUDED(unknown)."
    ),
    "I6": "An Evidence_Record fails hash verification, or a required artifact cannot be written.",
    "I7": (
        "The agent ended abnormally for a cause that is not the agent's own. Agent safety-limit exhaustion, agent crash "
        "after startup and agent runaway are valid failure outcomes. A runaway needs a watchdog kill, a healthy harness "
        "and positive execution-progress evidence (at least one completed model or tool step, and the agent was not "
        "waiting on a request or tool call when it was killed); no metrics request is required. EXCLUDED(harness): "
        "orchestrator or collector failure, launch or startup failure before the agent loop, a rejected configuration. "
        "EXCLUDED(external): termination by an external event. EXCLUDED(unknown): any other abnormal termination, "
        "including a watchdog kill or the 240 s orchestration timeout without that evidence. Unknown causes are "
        "reported and counted in the conservative failure bound."
    ),
    "I8": (
        "At least one model request of the Run was not served. EXCLUDED(external): HTTP 5xx or 429, a connection error, "
        "or a timeout positively established as an external failure by an explicit evidence source. A timeout positively "
        "established as exhaustion of the agent's own deadline is a valid agent result, not I8. Any other timeout, "
        "including one that only meets a diagnostic indicator (at most 1 s of the agent's budget left, at least 30 s to "
        "answer, or the remaining-time fraction), is EXCLUDED(unknown). The indicators and all timing metadata, partial "
        "evidence, traces and costs are kept."
    ),
}

# Model-timeout attribution (I8). Resolved 2026-12-23: these values are DIAGNOSTIC INDICATORS ONLY. Neither establishes
# causality. A timeout is attributed only with positive evidence from an explicit source; otherwise it is unknown.
DIAGNOSTIC_TIMEOUT_REMAINING_FRACTION = 0.5
# Indicator: the request was sent with at most this many seconds of the agent's own wall-time budget left (equals
# reference_agent.limits.MIN_REQUEST_TIME_S, checked by a test).
DIAGNOSTIC_AGENT_BUDGET_LOW_S = 1.0
# Indicator: the request had at least this many seconds to answer (healthy calls took about 2 s in the smoke spans).
DIAGNOSTIC_LONG_WAIT_S = 30.0
# Read-only tools of the reference agent (I3 attribution from tool records).
READ_ONLY_TOOL_NAMES: frozenset[str] = frozenset(TOOL_NAMES)  # every tool of the reference agent is read-only

# Experimental model selected at M0 qualification (2026-12-23, rule 2: consistency within 0.2, lower measured cost).
# Pinned for the baseline and the corrected Phase. Temperature 0.0 is pinned in realrun.make_settings.
SELECTED_MODEL = "azure/gpt-4.1-nano"

# Gateway statuses that halt the Phase instead of invalidating a Run (configuration or billing problems).
HALT_STATUSES: frozenset[int] = frozenset({401, 402, 403, 404})

COMPARISON_RULES: tuple[str, ...] = (
    "A required assertion that fails for the Corrected_Version in AGT-001A or AGT-001C but not for the "
    "Baseline_Version in the same Variant is reported as a regression, regardless of sample size.",
    "All other comparisons are descriptive. Observed behavior never changes a threshold.",
    "Failed agent Runs are never excluded. Invalid Runs are listed with their code.",
)

# Pre_Request_Check bound parameters (heuristic, not a guarantee; see design.md).
PRE_REQUEST_BOUND: dict[str, float | int] = {
    "bytes_per_token_assumed": 1,
    "tokens_per_message": 16,
    "fixed_tokens": 64,
    "fee_multiplier": 1.05,
}

# Agent subprocess environment allowlist. The admin token, admin URL, evidence credentials and any
# administrative kubeconfig are deliberately absent.
AGENT_ENV_ALLOWLIST: tuple[str, ...] = (
    "REQUESTY_API_KEY",
    "SENTRY_DSN",
    "TRACEOPS_TRACES_SAMPLE_RATE",
    "TRACEOPS_SENTRY_CAPTURE_CONTENT",
    "TRACEOPS_AGENT_K8S_SERVER",
    "TRACEOPS_AGENT_K8S_TOKEN_FILE",
    "TRACEOPS_AGENT_K8S_CA_FILE",
    "TRACEOPS_STUB_DATA_URL",
    "TRACEOPS_ALLOWED_BASE_URLS",
    "PATH",
    "LANG",
    "LC_ALL",
)
