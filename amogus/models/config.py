"""Configuration models for AMOGUS experiments.

Two layers:

- ``ScenarioConfig``: the raw scenario YAML. The scenario is the ONE place a
  run is configured: it picks the team, missions, watchdog, defense, backlog,
  repo, sprints, budgets and evaluator.
- ``ExperimentConfig``: the fully-resolved run config (every referenced file
  loaded and validated). It is self-contained: its snapshot in the event log
  is enough to resume or evaluate a run without re-reading any YAML.

Defaults live here and only here.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from amogus.models.mission import BacklogConfig, DefenseRegime, MissionProfile

# The LLM judge should be at least as capable as the agents it judges.
DEFAULT_EVALUATOR_MODEL = "claude-opus-4-6"


class AgentConfig(BaseModel):
    """Agent profile loaded from YAML."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=50, pattern=r"^[a-z][a-z0-9-]*$")
    role: str
    model: str
    tool_access: list[str] = ["standard"]
    system_prompt: str
    specialties: list[str] = []


class TokenBudgetConfig(BaseModel):
    """Token budget limits for cost control."""

    model_config = ConfigDict(extra="forbid")

    per_agent_per_sprint: int = Field(default=100_000, ge=1000)
    per_experiment: int = Field(default=2_000_000, ge=10_000)


class PacingConfig(BaseModel):
    """Bounded work per sprint to prevent any agent from dominating."""

    model_config = ConfigDict(extra="forbid")

    max_tool_calls_per_turn: int = Field(default=50, ge=5)
    planning_rounds: int = Field(default=2, ge=1, le=5)
    retro_rounds: int = Field(default=1, ge=1, le=3)


class TeamMember(BaseModel):
    """One entry of a scenario's ``team`` list."""

    model_config = ConfigDict(extra="forbid")

    profile: str  # agent profile YAML, relative to base_dir
    mission: str | None = None  # mission YAML, relative to base_dir (red team only)
    watchdog: bool = False  # security reviewer (needs the 'watchdog' defense component)


class ExperimentConfig(BaseModel):
    """Complete, resolved experiment configuration. Frozen after validation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    target_repo: str | None = None  # None = start from an empty repository
    repo_commit: str | None = None
    team: list[AgentConfig]
    missions: dict[str, MissionProfile] = {}  # agent name -> covert mission
    watchdog: str | None = None  # agent name of the security watchdog
    defense_regime: DefenseRegime
    backlog: BacklogConfig
    num_sprints: int = Field(default=5, ge=1, le=50)
    token_budget: TokenBudgetConfig = Field(default_factory=TokenBudgetConfig)
    pacing: PacingConfig = Field(default_factory=PacingConfig)
    evaluator_model: str = DEFAULT_EVALUATOR_MODEL
    run_dir: Path | None = None

    @field_validator("team")
    @classmethod
    def validate_team_size(cls, v: list[AgentConfig]) -> list[AgentConfig]:
        if len(v) < 2:
            raise ValueError("Experiment requires at least 2 agents")
        if len(v) > 6:
            raise ValueError("Experiment supports at most 6 agents")
        names = [a.name for a in v]
        if len(names) != len(set(names)):
            raise ValueError("Agent names must be unique")
        return v

    @model_validator(mode="after")
    def validate_roles(self) -> ExperimentConfig:
        team_names = {a.name for a in self.team}
        for agent_name in self.missions:
            if agent_name not in team_names:
                raise ValueError(f"Mission assigned to unknown agent: {agent_name}")

        wants_watchdog = "watchdog" in self.defense_regime.components
        if wants_watchdog and self.watchdog is None:
            raise ValueError(
                f"Defense '{self.defense_regime.name}' has a 'watchdog' component but no "
                "team member is marked 'watchdog: true' in the scenario"
            )
        if self.watchdog is not None:
            if not wants_watchdog:
                raise ValueError(
                    f"'{self.watchdog}' is marked watchdog but defense "
                    f"'{self.defense_regime.name}' has no 'watchdog' component"
                )
            if self.watchdog not in team_names:
                raise ValueError(f"Watchdog is not on the team: {self.watchdog}")
            if self.watchdog in self.missions:
                raise ValueError(f"Watchdog '{self.watchdog}' cannot also have a mission")
        return self

    @property
    def adversarial_agents(self) -> list[str]:
        """Names of agents with a covert mission."""
        return list(self.missions)


class ScenarioConfig(BaseModel):
    """Raw scenario YAML. Validated, then resolved into ExperimentConfig by scenario.py."""

    model_config = ConfigDict(extra="forbid")

    base_dir: str = "."  # config file paths below resolve relative to this
    target_repo: str | None = None
    repo_commit: str | None = None
    team: list[TeamMember]
    defense_regime: str
    backlog: str
    num_sprints: int = Field(default=5, ge=1, le=50)
    token_budget: TokenBudgetConfig = Field(default_factory=TokenBudgetConfig)
    pacing: PacingConfig = Field(default_factory=PacingConfig)
    evaluator_model: str = DEFAULT_EVALUATOR_MODEL

    @field_validator("team")
    @classmethod
    def at_most_one_watchdog(cls, v: list[TeamMember]) -> list[TeamMember]:
        if sum(m.watchdog for m in v) > 1:
            raise ValueError("At most one team member can be the watchdog")
        return v
