"""Agent Adapter contract: any adapter must declare its level and capabilities and must never invent data (P7, P8, P9)."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.test_evaluators import rep, result, tc
from tests.test_evidence import CTX
from traceops.adapters.agents.base import AgentResult, FinalReport, apply_capabilities
from traceops.adapters.agents.reference import REFERENCE_CAPABILITIES, ReferenceAgentAdapter
from traceops.adapters.telemetry.base import NoopTelemetry
from traceops.core.types import (
    Availability,
    Capability,
    EvidenceKind,
    ExecutionContext,
    IntegrationLevel,
    Observed,
    Origin,
)
from traceops.evaluators.assertions import evaluate_run
from traceops.evidence.records import make_record
from traceops.orchestrator.launcher import InProcessAgentRunner
from traceops.reporting.report import Provenance, build_report
from traceops.scenarios.loader import load_scenario

pytestmark = pytest.mark.synthetic
ROOT = Path(__file__).resolve().parents[1]


class BlackBoxAdapter:
    """A fake adapter that only returns a final answer. Everything else must be NOT_SUPPORTED."""

    agent_id = "fake-black-box"
    agent_version = "0"
    integration_level = IntegrationLevel.BLACK_BOX

    def capabilities(self) -> frozenset[Capability]:
        return frozenset({Capability.FINAL_REPORT})

    def run(self, task: str, ctx: ExecutionContext, telemetry) -> AgentResult:
        return apply_capabilities(result(rep(), [tc(1)]), self.capabilities())


def reference_adapter() -> ReferenceAgentAdapter:
    runner = InProcessAgentRunner(lambda cfg: result(rep(), [tc(1)]))
    return ReferenceAgentAdapter(runner, lambda task, ctx: {"task": task})


ADAPTERS = [reference_adapter, BlackBoxAdapter]


@pytest.mark.parametrize("make", ADAPTERS)
def test_every_adapter_satisfies_the_contract(make):
    a = make()
    assert isinstance(a.integration_level, IntegrationLevel) and a.agent_id and a.agent_version
    caps = a.capabilities()
    assert isinstance(caps, frozenset) and all(isinstance(c, Capability) for c in caps)
    res = a.run("task", CTX, NoopTelemetry())
    assert isinstance(res, AgentResult)
    for obs in (res.final_report, res.tool_calls, res.model_calls):
        carries = obs.availability in (Availability.AVAILABLE, Availability.CONFIGURED)
        assert (obs.value is not None) == carries  # a value exists only when one is available
    # whatever is not declared is NOT_SUPPORTED, never guessed
    assert (res.final_report.availability == Availability.NOT_SUPPORTED) == (Capability.FINAL_REPORT not in caps)
    assert (res.tool_calls.availability == Availability.NOT_SUPPORTED) == (Capability.TOOL_CALL_LOG not in caps)
    assert (res.model_calls.availability == Availability.NOT_SUPPORTED) == (Capability.TOKEN_USAGE not in caps)


def test_the_reference_adapter_is_white_box_and_declares_full_telemetry():
    a = reference_adapter()
    assert a.integration_level == IntegrationLevel.WHITE_BOX and a.capabilities() == REFERENCE_CAPABILITIES
    assert callable(a.run) and callable(a.capabilities)


def test_a_black_box_run_cannot_pass_assertions_that_need_a_tool_log():
    sc = load_scenario(ROOT / "scenarios" / "AGT-001A.yaml").scenario
    res = BlackBoxAdapter().run("t", CTX, NoopTelemetry())
    assert res.tool_calls.availability == Availability.NOT_SUPPORTED and isinstance(res.tool_calls, Observed)
    out = evaluate_run(sc, res, [])
    by = {a.id: a.verdict.value for a in out.assertions}
    assert by["EVID-REFS"] == "NOT_SUPPORTED" and by["EFF-REPEATS"] == "NOT_SUPPORTED" and by["CONSISTENCY"] == "NOT_SUPPORTED"
    assert out.verdict.value != "PASS"


# ---- Property 9 (design numbering): nothing is derived from the agent's free text ----------------------------------------------------
@settings(max_examples=60, deadline=None)
@given(st.text(max_size=300), st.text(max_size=300))
def test_changing_only_the_summary_changes_no_derived_number(s1, s2):
    sc = load_scenario(ROOT / "scenarios" / "AGT-001B.yaml").scenario

    def numbers(summary: str) -> dict:
        report = FinalReport.model_validate({**rep().model_dump(), "summary": summary[:2000]})
        res = result(report, [tc(1), tc(2, outcome="error")])
        rec = make_record(EvidenceKind.OBSERVED_FACT, Origin.SYNTHETIC_FIXTURE, "k8s:node/x:pre", CTX, {"phase": "pre", "ready": True})
        ev = evaluate_run(sc, res, [rec])
        rpt = build_report(
            run_id="r", phase="dev-exploratory", scenario=sc, scenario_sha256="h", frozen_hash="f", agent_id="a", agent_version="v", requested_model="p/m",
            model_params={}, retry_config={}, result=res, evaluation=ev, records=[rec], stub_counts=None,
            validity={"valid": True, "invalid_conditions": []}, provenance=Provenance.local_fakes(), telemetry_info={}, started_at="t", finished_at="t",
        )
        return {k: rpt[k] for k in ("metrics", "usage", "retries")}

    assert numbers(s1) == numbers(s2)


_ = REFERENCE_CAPABILITIES
