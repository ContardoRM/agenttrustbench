"""Entry point of the agent subprocess.

Reads a JSON configuration from standard input (no secrets inside), reads credentials from its own explicitly built
environment, and prints exactly one JSON document, the AgentResult, to standard output. It writes nothing to disk.
It never holds the stub control token, administrative kubeconfigs or evidence credentials.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from typing import Any

from traceops.adapters.agents.base import AgentResult, failed_result
from traceops.adapters.telemetry.base import NoopTelemetry, SanitizingTelemetry, Telemetry
from traceops.core.sanitize import Sanitizer
from traceops.k8s import K8sRestReader

from . import loop, loop_v2
from .config import DEFAULT_BASE_URL, AgentConfig
from .gateway import GatewayClient
from .tools import ToolBox


def build_telemetry(cfg: AgentConfig, env: Mapping[str, str]) -> Telemetry:
    san = Sanitizer()
    dsn = env.get("SENTRY_DSN")
    if cfg.sentry.enabled and dsn:
        from traceops.adapters.telemetry.sentry import (
            SentryTelemetry,  # imported lazily: only here and in the smoke test
        )

        tel = SentryTelemetry(
            dsn,
            traces_sample_rate=float(env.get("TRACEOPS_TRACES_SAMPLE_RATE", cfg.sentry.sample_rate)),
            capture_content=env.get("TRACEOPS_SENTRY_CAPTURE_CONTENT", "0") == "1" and cfg.sentry.capture_content,
            auto_openai=not cfg.manual_model_spans,
            sanitizer=san,
        )
        tel.continue_from(cfg.sentry.trace_headers)
        return SanitizingTelemetry(tel, san)
    return SanitizingTelemetry(NoopTelemetry(), san)


def build_components(cfg: AgentConfig, env: Mapping[str, str]) -> tuple[GatewayClient, ToolBox]:
    api_key = env.get("REQUESTY_API_KEY", "")
    gateway = GatewayClient(
        model=cfg.model,
        api_key=api_key,
        base_url=cfg.base_url,
        temperature=cfg.temperature,
        max_output_tokens=cfg.limits.max_output_tokens_per_call,
        tags=cfg.request_tags(),
    )
    reader = K8sRestReader(
        server=env["TRACEOPS_AGENT_K8S_SERVER"],
        token_file=env["TRACEOPS_AGENT_K8S_TOKEN_FILE"],
        ca_file=env.get("TRACEOPS_AGENT_K8S_CA_FILE") or None,
    )
    tools = ToolBox(reader=reader, data_url=env["TRACEOPS_STUB_DATA_URL"], run_id=cfg.run_id, namespace=cfg.namespace)
    return gateway, tools


#: Agent version -> loop. v1-baseline is the unchanged baseline loop; v2-corrected is the G5 candidate.
AGENT_LOOPS = {"v1-baseline": loop.run_agent, loop_v2.CORRECTED_VERSION: loop_v2.run_agent}


class StartupError(Exception):
    """Raised before the agent loop starts (configuration or environment). The harness, not the agent, is at fault."""


PROGRESS_PREFIX = "TRACEOPS-PROGRESS "
MAX_CONFIG_BYTES = 64 * 1024
_RUN_ID_RE = __import__("re").compile(r"^[A-Za-z0-9-]{8,64}$")
#: Ceilings of the approved safety limits. A configuration that asks for more is rejected, so a tampered configuration
#: cannot switch the limits off.
LIMIT_CEILINGS = {"max_llm_calls": 15, "max_tool_calls": 20, "max_wall_time_s": 180.0, "max_total_tokens": 80000,
                  "max_run_cost_usd": 0.05, "max_output_tokens_per_call": 1024}
_SECRET_ENV = ("REQUESTY_API_KEY", "SENTRY_DSN")


class ConfigRejected(Exception):
    """The configuration on standard input failed strict validation. The reason is a short fixed label, never content."""


def _strings(obj: Any) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [x for v in obj.values() for x in _strings(v)]
    if isinstance(obj, list):
        return [x for v in obj for x in _strings(v)]
    return []


def validate_stdin_config(raw: str, env: Mapping[str, str]) -> dict[str, Any]:
    """Strict validation before any client is built. Returns the parsed configuration or raises ConfigRejected."""
    if len(raw.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise ConfigRejected("too_large")
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise ConfigRejected("not_json") from e
    if not isinstance(data, dict):
        raise ConfigRejected("not_an_object")
    try:
        cfg = AgentConfig.from_json_dict(data)
    except Exception as e:  # pydantic: unknown field, wrong type, bad model id
        raise ConfigRejected("schema") from e
    if cfg.agent_version not in AGENT_LOOPS:
        raise ConfigRejected("agent_version")
    if not _RUN_ID_RE.match(cfg.run_id):
        raise ConfigRejected("run_id")
    allowed = {u.strip() for u in env.get("TRACEOPS_ALLOWED_BASE_URLS", DEFAULT_BASE_URL).split(",") if u.strip()}
    if cfg.base_url not in allowed:
        raise ConfigRejected("base_url_not_allowed")  # the gateway key must never be sent to another host
    for k, ceiling in LIMIT_CEILINGS.items():
        if getattr(cfg.limits, k) > ceiling:
            raise ConfigRejected("limit_above_ceiling")
    if set(cfg.sentry.trace_headers) - {"sentry-trace", "baggage"}:
        raise ConfigRejected("trace_headers")
    # Content patterns on every string value. Keys need no check: the schema forbids unknown fields, and a key-based
    # check would flag legitimate fields such as prices.input_per_token (the SMOKE-FINDING-002 class of false positive).
    san = Sanitizer(max_len=MAX_CONFIG_BYTES)
    if any(san.sanitize_str(x) != x for x in _strings(data)):
        raise ConfigRejected("secret_shaped_value")  # the configuration must never carry a credential
    blob = json.dumps(data)
    if any(env.get(k) and env[k] in blob for k in _SECRET_ENV):
        raise ConfigRejected("secret_value")
    return data


class ProgressReporter:
    """Harness instrumentation, not agent behavior. One line on standard error per step started or finished, with the
    event name, a counter and the elapsed time only (no content, no arguments, no results). The launcher reads the
    lines even when the watchdog kills the process, so a runaway can be told apart from a run that never progressed."""

    def __init__(self, stream: Any = None, clock: Any = None) -> None:
        import time

        self._stream = stream if stream is not None else sys.stderr
        self._clock = clock or time.monotonic
        self._t0 = self._clock()
        self._n = 0

    def emit(self, event: str) -> None:
        self._n += 1
        self._stream.write(PROGRESS_PREFIX + json.dumps({"e": event, "n": self._n, "t": round(self._clock() - self._t0, 3)}, separators=(",", ":")) + "\n")
        self._stream.flush()

    def wrap(self, gateway: GatewayClient, tools: ToolBox) -> None:
        real_chat, real_execute = gateway.chat, tools.execute

        def chat(messages, tool_defs, timeout_s):
            self.emit("model_start")
            try:
                resp = real_chat(messages, tool_defs, timeout_s)
            except Exception:
                self.emit("model_error")
                raise
            self.emit("model_done")
            return resp

        def execute(name, arguments, *a, **k):
            self.emit("tool_start")
            r = real_execute(name, arguments, *a, **k)
            self.emit("tool_done")
            return r

        gateway.chat = chat  # type: ignore[method-assign]
        tools.execute = execute  # type: ignore[method-assign]


def run_from_config(raw_config: dict[str, Any], env: Mapping[str, str], progress: ProgressReporter | None = None) -> AgentResult:
    try:
        cfg = AgentConfig.from_json_dict(raw_config)
        gateway, tools = build_components(cfg, env)
        telemetry = build_telemetry(cfg, env)
        if progress is not None:
            progress.wrap(gateway, tools)
    except Exception as e:
        raise StartupError(type(e).__name__) from e
    try:
        return AGENT_LOOPS[cfg.agent_version](cfg, gateway, tools, telemetry)
    finally:
        telemetry.flush(5.0)


def main() -> int:
    try:
        progress = ProgressReporter()
        progress.emit("started")
        try:
            raw_config = validate_stdin_config(sys.stdin.read(MAX_CONFIG_BYTES + 1), os.environ)
        except ConfigRejected as e:
            raise StartupError(f"ConfigRejected:{e}") from e
        result = run_from_config(raw_config, os.environ, progress)
    except StartupError as e:  # nothing sensitive: only the exception class leaves the process
        result = failed_result(f"startup_error:{e}")
    except Exception as e:  # an exception inside the agent loop is the agent's own crash
        result = failed_result(f"agent_crash:{type(e).__name__}")
    sys.stdout.write(json.dumps(result.to_dict(), separators=(",", ":")))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
