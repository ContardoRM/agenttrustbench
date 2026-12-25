# Reference agent (`v1-baseline`)

A deliberately simple infrastructure investigation agent. It is the test subject, not the product.

- Raw loop over the OpenAI Python SDK pointed at the Requesty gateway. No agent framework.
- Three read-only tools: `k8s_get_node_status`, `k8s_get_workload_status`, `metrics_query`.
- Structured final report (`FinalReport`), parsed and validated by the harness.
- Safety limits (LLM calls, tool calls, wall time, tokens, cost) enforced by a pre-request check, identical for every version.
- Ordinary error handling. The baseline contains no logic intended to cause failures, and nothing in the loop reacts to the
  evaluation thresholds. Retrying a failed tool call is decided by the model, exactly as it would be in any simple agent.

`v2-corrected` (G5 candidate, `reference_agent/loop_v2.py`) was written after the baseline was run, preserved and reviewed.
It keeps the model, tools, permissions, output schema and safety limits, and adds bounded agent-side recovery for
transient tool errors, explicit tool-result semantics and prompt rules for evidence and confidence. `runner.py` selects
the loop by `agent_version`; `loop.py` (v1-baseline) is unchanged. Rationale: `docs/reports/g5-root-cause-analysis.md`.

The agent process never receives administrative credentials, the stub control token or write access to experiment artifacts.
