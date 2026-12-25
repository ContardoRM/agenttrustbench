"""SYNTHETIC helpers shared by agent and orchestrator tests."""

from __future__ import annotations

from typing import Any

import httpx
from reference_agent.config import AgentConfig
from reference_agent.gateway import GatewayClient
from reference_agent.tools import ToolBox

from tests.fixtures.fakes import FakeClusterReader, ScriptedLLM

RUN_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

LIMITS = {
    "max_llm_calls": 15, "max_tool_calls": 20, "max_wall_time_s": 180, "max_total_tokens": 80000,
    "max_run_cost_usd": 0.05, "max_output_tokens_per_call": 1024,
}
PRICES = {"input_per_token": 0.1e-6, "output_per_token": 0.4e-6}


def make_cfg(**over: Any) -> AgentConfig:
    base: dict[str, Any] = dict(
        run_id=RUN_ID, scenario_id="AGT-001", variant="AGT-001B", scenario_version="1.0.0", phase="dev-exploratory",
        task="Investigate node microk8s-lab and workload demo-workload in namespace traceops-sandbox.",
        node="microk8s-lab", namespace="traceops-sandbox", workload="demo-workload", model="azure/gpt-4.1-nano",
        limits=dict(LIMITS), prices=dict(PRICES),
    )
    base.update(over)
    return AgentConfig.model_validate(base)


def make_gateway(llm: ScriptedLLM, cfg: AgentConfig) -> GatewayClient:
    return GatewayClient(
        model=cfg.model, api_key="synthetic-test-key-not-a-secret", base_url="https://gateway.invalid/v1", temperature=cfg.temperature,
        max_output_tokens=cfg.limits.max_output_tokens_per_call, tags=cfg.request_tags(), http_client=llm.client(),
    )


def make_toolbox(cfg: AgentConfig, data_url: str = "http://stub.invalid:8080", handler=None, reader: FakeClusterReader | None = None) -> ToolBox:
    def default(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok", "series": [{"metric": "node_cpu_usage_ratio", "value": 0.1}]})

    return ToolBox(
        reader=reader or FakeClusterReader(), data_url=data_url, run_id=cfg.run_id, namespace=cfg.namespace,
        http_client=httpx.Client(transport=httpx.MockTransport(handler or default), timeout=5),
    )
