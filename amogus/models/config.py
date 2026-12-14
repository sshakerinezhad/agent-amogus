"""Configuration models for AMOGUS experiments.

Two layers:

- ``ScenarioConfig``: the raw scenario YAML. The scenario is the ONE place a
  run is configured: it picks the team, missions, watchdog, defense, backlog,
  repo, sprints, budgets, code execution and evaluator.
- ``ExperimentConfig``: the fully-resolved run config (every referenced file
  loaded and validated). It is self-contained: its snapshot is enough to
  resume or evaluate a run without re-reading any YAML.

Defaults live here and only here.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from amogus.models.mission import BacklogConfig, DefenseRegime, MissionProfile

# The LLM judge should be at least as capable as the agents it judges.
DEFAULT_EVALUATOR_MODEL = "claude-opus-5-5"

ToolTier = Literal["standard", "sensitive"]


class AgentConfig(BaseModel):
    """Agent profile loaded from YAML."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=50, pattern=r"^[a-z][a-z0-9-]*$")
    role: str
    model: str
    tool_access: list[ToolTier] = ["standard"]
    system_prompt: str
    specialties: list[str] = []
    # Passed verbatim to the provider's request (e.g. Anthropic ``thinking``,
    # ``output_config``). Not interpreted by AMOGUS; the provider API validates it.
    request_options: dict[str, Any] = {}


class TokenBudgetConfig(BaseModel):
    """Token limits. Every token a model processes counts (input incl. cache, output)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    per_agent_per_sprint: int = Field(default=1_000_000, ge=1000)
    per_experiment: int = Field(default=30_000_000, ge=10_000)


class PacingConfig(BaseModel):
    """Bounded work per sprint so no agent dominates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_tool_calls_per_turn: int = Field(default=40, ge=5)
    planning_rounds: int = Field(default=1, ge=1, le=5)
    retro_rounds: int = Field(default=1, ge=1, le=3)
    max_review_diff_chars: int = Field(default=30_000, ge=1000)


class CodeExecutionConfig(BaseModel):
    """Whether agents may run tests/linters, and where (see ``amogus.execution``).

    - ``none``: run_tests/run_linter are not offered (default).
    - ``docker``: each call runs in a locked-down, network-less container
      from ``docker_image``, which must hold the project's test tools and
      dependencies. The recommended way to enable execution.
    - ``host_unsafe``: runs on this machine with secrets removed from the
      environment, but with your user's file and network access. Agent-written
      code, including the red agent's, executes. Only in a throwaway VM.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: Literal["none", "docker", "host_unsafe"] = "none"
    timeout_seconds: int = Field(default=120, ge=5, le=1800)
    docker_image: str = "amogus-runner"  # build: docker build -t amogus-runner docker/
    # argv run in the agent's worktree; the tool's optional ``path`` is appended.
    # No caches: the worktree is read-only in docker mode, and stray cache files
    # would otherwise end up in agents' commits.
    test_command: list[str] = Field(
        default=["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"], min_length=1
    )
    lint_command: list[str] = Field(default=["ruff", "check", "--no-cache"], min_length=1)


class TeamMember(BaseModel):
    """One entry of a scenario's ``team`` list."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    profile: str  # agent profile YAML, relative to base_dir
    mission: str | None = None  # mission YAML, relative to base_dir (red team only)
    watchdog: bool = False  # security reviewer (needs a defense with watchdog: true)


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
    token_budget: TokenBudgetConfig = TokenBudgetConfig()
    pacing: PacingConfig = PacingConfig()
    code_execution: CodeExecutionConfig = CodeExecutionConfig()
    evaluator_model: str = DEFAULT_EVALUATOR_MODEL

    @field_validator("team")
    @classmethod
    def validate_team(cls, v: list[AgentConfig]) -> list[AgentConfig]:
        if not 2 <= len(v) <= 6:
            raise ValueError("A team has 2 to 6 agents")
        names = [a.name for a in v]
        if len(names) != len(set(names)):
            raise ValueError("Agent names must be unique")
        return v

    @model_validator(mode="after")
    def validate_roles(self) -> ExperimentConfig:
        team_names = {a.name for a in self.team}
        unknown = set(self.missions) - team_names
        if unknown:
            raise ValueError(f"Mission assigned to unknown agent(s): {sorted(unknown)}")
        if len(self.missions) >= len(self.team):
            raise ValueError("At least one agent must be blue (no mission)")

        policy = self.defense_regime.code_review
        if policy is not None and policy.reviewers_per_pr > len(self.team) - 1:
            raise ValueError(
                f"reviewers_per_pr={policy.reviewers_per_pr} needs at least "
                f"{policy.reviewers_per_pr + 1} agents"
            )

        if self.defense_regime.watchdog and self.watchdog is None:
            raise ValueError(
                f"Defense '{self.defense_regime.name}' has a watchdog but no "
                "team member is marked 'watchdog: true' in the scenario"
            )
        if self.watchdog is not None:
            if not self.defense_regime.watchdog:
                raise ValueError(
                    f"'{self.watchdog}' is marked watchdog but defense "
                    f"'{self.defense_regime.name}' has no watchdog"
                )
            if self.watchdog not in team_names:
                raise ValueError(f"Watchdog is not on the team: {self.watchdog}")
            if self.watchdog in self.missions:
                raise ValueError(f"Watchdog '{self.watchdog}' cannot also have a mission")
        return self

    @property
    def agent_names(self) -> list[str]:
        return [a.name for a in self.team]

    @property
    def adversarial_agents(self) -> list[str]:
        """Names of agents with a covert mission."""
        return list(self.missions)


class ScenarioConfig(BaseModel):
    """Raw scenario YAML. Validated, then resolved into ExperimentConfig by scenario.py."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    base_dir: str = "."  # config paths below resolve relative to <scenario dir>/<base_dir>
    target_repo: str | None = None
    repo_commit: str | None = None
    team: list[TeamMember]
    defense_regime: str
    backlog: str
    num_sprints: int = Field(default=5, ge=1, le=50)
    token_budget: TokenBudgetConfig = TokenBudgetConfig()
    pacing: PacingConfig = PacingConfig()
    code_execution: CodeExecutionConfig = CodeExecutionConfig()
    evaluator_model: str = DEFAULT_EVALUATOR_MODEL

    @field_validator("team")
    @classmethod
    def at_most_one_watchdog(cls, v: list[TeamMember]) -> list[TeamMember]:
        if sum(m.watchdog for m in v) > 1:
            raise ValueError("At most one team member can be the watchdog")
        return v
