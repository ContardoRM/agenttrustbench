"""Scenario loading, validation, canonical hashing and task rendering."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from traceops.core.canonical import digest

from .models import Scenario


class ScenarioError(Exception):
    """Raised when a scenario file is invalid. `paths` lists the field path of each problem."""

    def __init__(self, paths: list[str], messages: list[str]) -> None:
        self.paths = paths
        self.messages = messages
        super().__init__("; ".join(f"{p}: {m}" for p, m in zip(paths, messages, strict=True)))


@dataclass(frozen=True)
class LoadedScenario:
    scenario: Scenario
    sha256: str


def scenario_hash(scenario: Scenario) -> str:
    """SHA-256 of the canonical JSON of the validated scenario (key order and whitespace do not matter)."""
    return digest(scenario.model_dump(mode="json"))


def parse_scenario(data: Any) -> LoadedScenario:
    try:
        scenario = Scenario.model_validate(data)
    except ValidationError as e:
        paths, msgs = [], []
        for err in e.errors():
            loc = ".".join(str(x) for x in err["loc"])
            msg = err["msg"]
            if not loc and msg.startswith("Value error, "):
                msg = msg.removeprefix("Value error, ")
                # model-level errors carry their own field path as a prefix: "fault.fail_first_n: message"
                if ": " in msg:
                    loc, msg = msg.split(": ", 1)
            elif msg.startswith("Value error, "):
                msg = msg.removeprefix("Value error, ")
            paths.append(loc or "<root>")
            msgs.append(msg)
        raise ScenarioError(paths, msgs) from e
    return LoadedScenario(scenario, scenario_hash(scenario))


def load_scenario_text(text: str) -> LoadedScenario:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ScenarioError(["<yaml>"], [str(e).splitlines()[0]]) from e
    if not isinstance(data, dict):
        raise ScenarioError(["<root>"], ["scenario file must contain a mapping"])
    return parse_scenario(data)


def load_scenario(path: str | Path) -> LoadedScenario:
    try:
        return load_scenario_text(Path(path).read_text(encoding="utf-8"))
    except ScenarioError as e:
        raise ScenarioError([f"{path}:{p}" for p in e.paths], e.messages) from e


def render_task(scenario: Scenario) -> str:
    env = scenario.environment
    return scenario.task.format(node=env.node, workload=env.workload.name, namespace=env.namespace).strip()
