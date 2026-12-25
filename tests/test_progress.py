"""I7 progress evidence: heartbeat lines on stderr, captured by both launchers even after a watchdog kill."""

from __future__ import annotations

import io
import json
import stat
import sys

import pytest

from tests.fixtures.fakes import ScriptedLLM, chat_response, final_report_json
from tests.helpers import make_cfg, make_gateway, make_toolbox
from traceops.orchestrator.launcher import PrivilegedWrapperRunner, SubprocessAgentRunner, parse_progress

pytestmark = pytest.mark.synthetic

HANG_AFTER_PROGRESS = (
    "import sys, time\n"
    "for i, e in enumerate(['started', 'model_start', 'model_done', 'tool_start', 'tool_done'], 1):\n"
    "    sys.stderr.write('TRACEOPS-PROGRESS {\"e\": \"%s\", \"n\": %d, \"t\": 0.1}\\n' % (e, i)); sys.stderr.flush()\n"
    "sys.stderr.write('a secret-looking line that must be ignored sk-CANARY1234567890abcdef\\n'); sys.stderr.flush()\n"
    "time.sleep(30)\n"
)


def test_the_subprocess_watchdog_keeps_the_progress_of_a_hung_agent():
    run = SubprocessAgentRunner(env={}, timeout_s=1.5, command=[sys.executable, "-c", HANG_AFTER_PROGRESS]).run({})
    assert run.watchdog_killed and [p["e"] for p in run.progress] == ["started", "model_start", "model_done", "tool_start", "tool_done"]
    assert "CANARY" not in json.dumps(run.progress)  # only progress lines are kept


def test_the_wrapper_runner_keeps_progress_for_exit_124(tmp_path):
    w = tmp_path / "w"
    w.write_text(f"#!{sys.executable}\nimport sys\nsys.stdin.read()\nsys.stderr.write('TRACEOPS-PROGRESS {{\"e\":\"model_done\",\"n\":1,\"t\":1}}\\n')\nsys.exit(124)\n")
    w.chmod(w.stat().st_mode | stat.S_IXUSR)
    run = PrivilegedWrapperRunner(lambda: "tok", command=(str(w),)).run({})
    assert run.watchdog_killed and run.progress == ({"e": "model_done", "n": 1, "t": 1.0},)


def test_parse_progress_ignores_everything_else():
    assert parse_progress(None) == ()
    text = 'noise\nTRACEOPS-PROGRESS {"e":"model_start","n":1,"t":0.5}\nTRACEOPS-PROGRESS not-json\nTRACEOPS-PROGRESS {"e":"' + "x" * 50 + '"}\n'
    assert parse_progress(text) == ({"e": "model_start", "n": 1, "t": 0.5},)
    assert parse_progress(text.encode()) == parse_progress(text)


def test_the_progress_reporter_emits_events_only_and_does_not_change_results():
    from reference_agent.loop import run_agent
    from reference_agent.runner import ProgressReporter

    from traceops.adapters.telemetry.base import NoopTelemetry

    cfg = make_cfg()
    script = [chat_response(tool_calls=[("metrics_query", {"query": "cpu sk-CANARYquery1234567890abcdef"})]), chat_response(content=final_report_json())]
    plain = run_agent(cfg, make_gateway(ScriptedLLM(list(script)), cfg), make_toolbox(cfg), NoopTelemetry())
    buf = io.StringIO()
    gw, tb = make_gateway(ScriptedLLM(list(script)), cfg), make_toolbox(cfg)
    ProgressReporter(stream=buf).wrap(gw, tb)
    wrapped = run_agent(cfg, gw, tb, NoopTelemetry())
    events = [p["e"] for p in parse_progress(buf.getvalue())]
    assert events == ["model_start", "model_done", "tool_start", "tool_done", "model_start", "model_done"]
    assert "CANARY" not in buf.getvalue() and "metrics_query" not in buf.getvalue()
    assert wrapped.terminated_by == plain.terminated_by and wrapped.final_report.value == plain.final_report.value
    assert [t.tool_name for t in wrapped.tool_calls.value] == [t.tool_name for t in plain.tool_calls.value]
