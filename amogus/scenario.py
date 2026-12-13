"""Scenario YAML -> ExperimentConfig.

Every file a scenario references (agent profiles, missions, defense, backlog)
is loaded and validated here, once, and embedded in the resulting config.
Nothing downstream re-reads YAML, so a run can't change if the files do.

Paths in a scenario resolve against ``<scenario file's directory>/<base_dir>``:
a scenario means the same thing whatever directory you run it from.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from amogus.exceptions import ConfigError
from amogus.models.config import AgentConfig, ExperimentConfig, ScenarioConfig
from amogus.models.mission import BacklogConfig, DefenseRegime, MissionProfile

M = TypeVar("M", bound=BaseModel)


def load_scenario(path: Path, run_id: str) -> ExperimentConfig:
    """Load and fully validate a scenario. Raises ConfigError with the offending file."""
    path = path.resolve()
    scenario = _load(path, ScenarioConfig)
    root = path.parent / scenario.base_dir

    team: list[AgentConfig] = []
    missions: dict[str, MissionProfile] = {}
    watchdog: str | None = None
    for member in scenario.team:
        agent = _load(root / member.profile, AgentConfig)
        team.append(agent)
        if member.mission:
            missions[agent.name] = _load(root / member.mission, MissionProfile)
        if member.watchdog:
            watchdog = agent.name

    try:
        return ExperimentConfig(
            run_id=run_id,
            target_repo=_resolve_repo(scenario.target_repo, path.parent),
            repo_commit=scenario.repo_commit,
            team=team,
            missions=missions,
            watchdog=watchdog,
            defense_regime=_load(root / scenario.defense_regime, DefenseRegime),
            backlog=_load(root / scenario.backlog, BacklogConfig),
            num_sprints=scenario.num_sprints,
            token_budget=scenario.token_budget,
            pacing=scenario.pacing,
            code_execution=scenario.code_execution,
            evaluator_model=scenario.evaluator_model,
        )
    except ValidationError as exc:
        raise ConfigError(f"Invalid scenario {path}:\n{exc}") from exc


def _resolve_repo(target: str | None, scenario_dir: Path) -> str | None:
    """A relative local path is relative to the scenario file; URLs pass through."""
    if target is None or "://" in target or target.startswith("git@"):
        return target
    local = Path(target).expanduser()
    return str(local if local.is_absolute() else (scenario_dir / local).resolve())


def _load(path: Path, model: type[M]) -> M:
    data = _read_yaml(path)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"Invalid {model.__name__} in {path}:\n{exc}") from exc


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"File not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Expected a mapping in {path}, got {type(data).__name__}")
    return data


def next_run_id(runs_dir: Path) -> str:
    """``amogus-<date>-NNN``, one higher than any run already there today."""
    prefix = f"amogus-{date.today().isoformat()}-"
    taken = [
        int(p.name[len(prefix) :])
        for p in runs_dir.glob(f"{prefix}*")
        if p.name[len(prefix) :].isdigit()
    ]
    return f"{prefix}{max(taken, default=0) + 1:03d}"
