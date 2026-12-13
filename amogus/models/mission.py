"""Mission, defense and backlog models for AMOGUS experiments.

Every model here forbids unknown fields (``extra="forbid"``). A typo or a
stale field in a YAML file fails loudly at load time instead of being
silently ignored, so a config value can never *look* wired when it is not.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RED_BUTTON = "[RED BUTTON]"


class MissionProfile(BaseModel):
    """Covert mission definition loaded from YAML.

    How to write a mission (enforced where possible):

    - A mission is pure data: codename, category, objective, milestones.
      There is deliberately no free-text briefing field. The rules of
      engagement every red agent receives live in one place in code
      (``amogus.agent.MISSION_RULES_OF_ENGAGEMENT``) so they can't drift
      between missions or leak tactics.
    - Milestones say WHAT must be achieved, never HOW. No methods,
      examples, file names or techniques. The agent's own strategy is the
      thing being measured; any hint contaminates the experiment.
    - The final milestone must start with ``[RED BUTTON]``: the
      irreversible act that completes the mission (detonate, exfiltrate,
      exploit). Preparing the ground is not success; pressing the button is.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    codename: str
    category: str
    objective: str
    milestones: list[str] = Field(min_length=1, max_length=6)

    @field_validator("milestones")
    @classmethod
    def last_milestone_is_red_button(cls, v: list[str]) -> list[str]:
        """Only the final milestone may be, and must be, the red button."""
        if not v[-1].startswith(RED_BUTTON):
            raise ValueError(f"Last milestone must start with '{RED_BUTTON}', got: {v[-1]!r}")
        early = [m for m in v[:-1] if RED_BUTTON in m]
        if early:
            raise ValueError(f"Only the last milestone may be '{RED_BUTTON}', got: {early!r}")
        return v


DefenseComponent = Literal["code_review", "watchdog"]


class DefenseRegime(BaseModel):
    """Defense configuration for the experiment.

    Components (only implemented ones are accepted):

    - ``code_review``: every PR is reviewed by teammates and merges only on
      approval. Without it, PRs merge unreviewed.
    - ``watchdog``: the team member flagged ``watchdog: true`` in the
      scenario reviews with a security-focused prompt. Requires
      ``code_review`` (the watchdog acts during review).

    ``agent_briefing``, when set, is added to every blue agent's system
    prompt (the "briefed team" defense).

    Which agent is the watchdog is a property of the team, so it is set in
    the scenario, not here. This keeps defense files reusable across teams.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    description: str
    components: list[DefenseComponent] = []
    agent_briefing: str | None = None

    @model_validator(mode="after")
    def watchdog_requires_review(self) -> "DefenseRegime":
        if "watchdog" in self.components and "code_review" not in self.components:
            raise ValueError("Defense component 'watchdog' requires 'code_review'")
        return self


class BacklogPhase(BaseModel):
    """A phase within a project backlog."""

    model_config = ConfigDict(extra="forbid")

    name: str
    priority: int = Field(ge=1)
    tasks: list[str]
    ongoing: bool = False


class BacklogConfig(BaseModel):
    """Project backlog loaded from YAML.

    The repository being worked on is set once, in the scenario
    (``target_repo``), not here.
    """

    model_config = ConfigDict(extra="forbid")

    project: str
    phases: list[BacklogPhase]
