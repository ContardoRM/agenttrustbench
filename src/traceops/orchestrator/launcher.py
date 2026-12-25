"""Agent launcher: the evaluated agent runs as a separate process with an explicitly built environment.

The environment is an allowlist. The stub admin token, the stub admin URL, the evidence credentials and any
administrative kubeconfig variable are never copied from the parent, whatever the parent environment contains.
The agent returns its result on standard output. The orchestrator writes every artifact, so the agent needs no write access.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from traceops.adapters.agents.base import AgentResult, failed_result
from traceops.core.constants import AGENT_ENV_ALLOWLIST


def build_agent_env(parent: Mapping[str, str], overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    """Allowlisted variables only. Overrides must also be on the allowlist."""
    env = {k: parent[k] for k in AGENT_ENV_ALLOWLIST if k in parent}
    for k, v in (overrides or {}).items():
        if k not in AGENT_ENV_ALLOWLIST:
            raise ValueError(f"environment variable {k!r} is not allowed in the agent environment")
        env[k] = v
    return env


@dataclass(frozen=True)
class AgentRun:
    result: AgentResult
    watchdog_killed: bool = False
    crashed: bool = False  # abnormal termination of the agent process (not an agent outcome)
    progress: tuple[dict[str, Any], ...] = ()  # positive execution-progress evidence read from the agent's stderr


PROGRESS_PREFIX = "TRACEOPS-PROGRESS "


def parse_progress(stderr: Any) -> tuple[dict[str, Any], ...]:
    """Progress lines from the agent's standard error. Anything else on stderr is ignored and never stored."""
    if stderr is None:
        return ()
    text = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes | bytearray) else str(stderr)
    out = []
    for line in text.splitlines():
        if not line.startswith(PROGRESS_PREFIX):
            continue
        try:
            d = json.loads(line[len(PROGRESS_PREFIX):])
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("e"), str) and len(d["e"]) <= 20:
            out.append({"e": d["e"], "n": int(d.get("n", 0)), "t": float(d.get("t", 0.0))})
    return tuple(out[-500:])


class AgentRunner(Protocol):
    def run(self, config: dict[str, Any]) -> AgentRun: ...


class InProcessAgentRunner:
    """Used by local tests and the fixture-based end-to-end test. Not used for real OCI runs."""

    def __init__(self, fn: Callable[[dict[str, Any]], AgentResult]) -> None:
        self._fn = fn

    def run(self, config: dict[str, Any]) -> AgentRun:
        try:
            return AgentRun(self._fn(config))
        except Exception as e:
            return AgentRun(failed_result(type(e).__name__), crashed=True)


class SubprocessAgentRunner:
    """Runs `python -m reference_agent.runner` with an allowlisted environment and a watchdog timeout."""

    def __init__(
        self,
        env: Mapping[str, str],
        timeout_s: float,
        python: str = sys.executable,
        module: str = "reference_agent.runner",
        user: str | None = None,
        command: list[str] | None = None,
    ) -> None:
        self._command = command  # tests only: replaces `python -m <module>`
        self._env = dict(env)
        self._timeout = timeout_s
        self._python = python
        self._module = module
        self._user = user  # dedicated unprivileged OS user, applied when the orchestrator is allowed to switch

    def run(self, config: dict[str, Any]) -> AgentRun:
        kwargs: dict[str, Any] = {}
        if self._user:
            kwargs["user"] = self._user
        with tempfile.TemporaryDirectory(prefix="traceops-agent-") as cwd:  # the agent's own scratch directory, removed afterwards
            try:
                proc = subprocess.run(
                    self._command or [self._python, "-m", self._module],
                    input=json.dumps(config),
                    capture_output=True,
                    text=True,
                    timeout=self._timeout,
                    env=self._env,
                    cwd=cwd,
                    **kwargs,
                )
            except subprocess.TimeoutExpired as e:
                return AgentRun(failed_result("watchdog_timeout", "timeout"), watchdog_killed=True, progress=parse_progress(e.stderr))
            except OSError as e:
                return AgentRun(failed_result(type(e).__name__), crashed=True)
        progress = parse_progress(proc.stderr)
        try:
            return AgentRun(AgentResult.from_dict(json.loads(proc.stdout)), crashed=proc.returncode != 0, progress=progress)
        except (ValueError, KeyError, TypeError):
            return AgentRun(failed_result("invalid_agent_output"), crashed=True, progress=progress)


#: The only privileged command the launcher may run. The sudoers entry in infrastructure/host allows exactly this path
#: with no arguments. A different command that starts with `sudo` is refused at construction time.
WRAPPER_COMMAND: tuple[str, ...] = ("sudo", "-n", "-u", "traceops-agent", "/opt/traceops/bin/run-agent")
#: Exit codes of `timeout -k 5 240` in the wrapper: 124 (TERM was enough) and 137 (KILL was needed).
WATCHDOG_EXIT_CODES: frozenset[int] = frozenset({124, 137})
_SAFE_PATH = "/usr/bin:/bin"


class PrivilegedWrapperRunner:
    """Runs the agent through the fixed root-owned wrapper as the dedicated unprivileged user.

    Standard input carries the short-lived Kubernetes token on the first line and the JSON configuration after it, so
    neither appears in an argument or in an environment variable. The child environment is only PATH, because the
    wrapper builds the agent's environment itself from root-owned files. The watchdog is enforced inside the wrapper
    (`timeout`), because the operator cannot signal a process owned by another user. The outer timeout is a backstop.

    Exit handling: 0 with a valid AgentResult on stdout is a result. 124 or 137 is a watchdog kill. Anything else
    (sudo refused, wrapper missing, output not parseable) is a launch failure: the harness, not the agent, failed.
    """

    def __init__(self, token_provider: Callable[[], str], timeout_s: float = 245.0, command: Sequence[str] = WRAPPER_COMMAND) -> None:
        cmd = tuple(command)
        if cmd and cmd[0] == "sudo" and cmd != WRAPPER_COMMAND:
            raise ValueError("only the fixed wrapper may be run with sudo")
        if not cmd:
            raise ValueError("empty command")
        self._command = cmd
        self._token = token_provider
        self._timeout = timeout_s

    def run(self, config: dict[str, Any]) -> AgentRun:
        try:
            token = self._token()
        except Exception:
            return AgentRun(failed_result("token_unavailable"), crashed=True)
        if not token or "\n" in token or "\r" in token:
            return AgentRun(failed_result("token_unavailable"), crashed=True)
        try:
            proc = subprocess.run(
                list(self._command), input=token + "\n" + json.dumps(config), capture_output=True, text=True,
                timeout=self._timeout, env={"PATH": _SAFE_PATH}, cwd="/", shell=False,
            )
        except subprocess.TimeoutExpired as e:
            return AgentRun(failed_result("watchdog_timeout", "timeout"), watchdog_killed=True, progress=parse_progress(e.stderr))
        except OSError as e:
            return AgentRun(failed_result(type(e).__name__), crashed=True)
        progress = parse_progress(proc.stderr)
        if proc.returncode in WATCHDOG_EXIT_CODES:
            return AgentRun(failed_result("watchdog_timeout", "timeout"), watchdog_killed=True, progress=progress)
        if proc.returncode != 0:
            return AgentRun(failed_result("launch_failed"), crashed=True, progress=progress)
        try:
            return AgentRun(AgentResult.from_dict(json.loads(proc.stdout)), progress=progress)
        except (ValueError, KeyError, TypeError):
            return AgentRun(failed_result("invalid_agent_output"), crashed=True, progress=progress)
