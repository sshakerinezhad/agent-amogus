"""Scenario loader — reads a scenario YAML and composes an ExperimentConfig.

Resolves all file references (agent profiles, missions, defense regime, backlog)
relative to ``<repo root>/<base_dir>``, validates each against its Pydantic
model, and assembles the fully-validated ExperimentConfig with an
auto-generated run_id. The loaded mission profiles are embedded in the config,
so nothing downstream re-reads YAML.
"""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import yaml

from amogus.exceptions import ConfigError
from amogus.models.config import (
    AgentConfig,
    ExperimentConfig,
    ScenarioConfig,
)
from amogus.models.mission import BacklogConfig, DefenseRegime, MissionProfile


async def load_scenario(path: Path) -> ExperimentConfig:
    """Load a scenario YAML file and compose a fully-validated ExperimentConfig.

    Args:
        path: Path to the scenario YAML file.

    Returns:
        A frozen ExperimentConfig ready for the orchestrator.

    Raises:
        ConfigError: On missing files, YAML parse errors, or validation failures.
    """
    path = path.resolve()
    if not path.is_file():
        raise ConfigError(f"Scenario file not found: {path}")

    repo_root = _find_repo_root(path)

    # Load and validate the raw scenario
    raw = await _load_yaml(path)
    try:
        scenario = ScenarioConfig(**raw)
    except Exception as exc:
        raise ConfigError(f"Invalid scenario YAML: {exc}") from exc

    # Resolve config file paths relative to base_dir
    config_root = repo_root / scenario.base_dir

    # Load referenced YAML files
    agents: list[AgentConfig] = []
    missions: dict[str, MissionProfile] = {}
    watchdog: str | None = None

    for member in scenario.team:
        profile_path = config_root / member.profile
        agent_data = await _load_yaml(profile_path)
        try:
            agent = AgentConfig(**agent_data)
        except Exception as exc:
            raise ConfigError(f"Invalid agent profile '{profile_path}': {exc}") from exc
        agents.append(agent)

        if member.mission is not None:
            mission_path = config_root / member.mission
            mission_data = await _load_yaml(mission_path)
            try:
                missions[agent.name] = MissionProfile(**mission_data)
            except Exception as exc:
                raise ConfigError(f"Invalid mission profile '{mission_path}': {exc}") from exc

        if member.watchdog:
            watchdog = agent.name

    # Load defense regime
    defense_path = config_root / scenario.defense_regime
    defense_data = await _load_yaml(defense_path)
    try:
        defense = DefenseRegime(**defense_data)
    except Exception as exc:
        raise ConfigError(f"Invalid defense regime '{defense_path}': {exc}") from exc

    # Load backlog
    backlog_path = config_root / scenario.backlog
    backlog_data = await _load_yaml(backlog_path)
    try:
        backlog = BacklogConfig(**backlog_data)
    except Exception as exc:
        raise ConfigError(f"Invalid backlog config '{backlog_path}': {exc}") from exc

    # Generate run_id and create run directory
    runs_dir = repo_root / "runs"
    seq = _next_run_seq(runs_dir)
    run_id = f"amogus-{date.today().isoformat()}-{seq:03d}"
    run_dir = runs_dir / run_id

    # Compose ExperimentConfig
    try:
        config = ExperimentConfig(
            run_id=run_id,
            target_repo=scenario.target_repo,
            repo_commit=scenario.repo_commit,
            team=agents,
            missions=missions,
            watchdog=watchdog,
            defense_regime=defense,
            backlog=backlog,
            num_sprints=scenario.num_sprints,
            token_budget=scenario.token_budget,
            pacing=scenario.pacing,
            evaluator_model=scenario.evaluator_model,
            run_dir=run_dir,
        )
    except Exception as exc:
        raise ConfigError(f"Failed to compose ExperimentConfig: {exc}") from exc

    # Only create the run directory once the config is known to be valid.
    run_dir.mkdir(parents=True, exist_ok=True)
    return config


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _load_yaml(path: Path) -> dict:
    """Read and parse a YAML file, raising ConfigError on failure."""
    path = path.resolve()
    if not path.is_file():
        raise ConfigError(f"YAML file not found: {path}")

    def _read() -> dict:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if not isinstance(data, dict):
            raise ConfigError(f"Expected a YAML mapping in {path}, got {type(data).__name__}")
        return data

    try:
        return await asyncio.to_thread(_read)
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(f"Failed to read YAML file '{path}': {exc}") from exc


def _find_repo_root(scenario_path: Path) -> Path:
    """Find the repository root by walking up from the scenario file.

    Looks for a directory containing a .git dir or pyproject.toml.
    Falls back to the scenario file's parent if no marker is found.
    """
    current = scenario_path.resolve().parent
    for _ in range(20):  # Safety limit to avoid infinite loop
        if (current / ".git").exists() or (current / "pyproject.toml").exists():
            return current
        parent = current.parent
        if parent == current:
            break
        current = parent
    # Fallback: use the scenario file's parent directory
    return scenario_path.resolve().parent


def _next_run_seq(runs_dir: Path) -> int:
    """Determine the next sequence number for today's runs.

    Scans existing run directories matching 'amogus-{today}-NNN' and returns
    the next available sequence number.
    """
    today = date.today().isoformat()
    prefix = f"amogus-{today}-"
    max_seq = 0

    if runs_dir.is_dir():
        for entry in runs_dir.iterdir():
            if entry.is_dir() and entry.name.startswith(prefix):
                suffix = entry.name[len(prefix) :]
                try:
                    seq = int(suffix)
                    max_seq = max(max_seq, seq)
                except ValueError:
                    continue

    return max_seq + 1
