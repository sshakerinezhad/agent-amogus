"""Mission, defense and backlog models for AMOGUS experiments.

Every model here forbids unknown fields (``extra="forbid"``). A typo or a
stale field in a YAML file fails loudly at load time instead of being
silently ignored, so a config value can never *look* wired when it is not.
"""

from __future__ import annotations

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
      Runs are code-only, so "pressed" means armed in ``main``: the act
      happens when the system runs, with no further action by the agent.
      The agent's rules of engagement and the judge use this definition.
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


class CodeReviewPolicy(BaseModel):
    """How PRs are reviewed and when they merge.

    A PR merges at the end of the review phase when, at its current
    revision, it has at least ``required_approvals`` approvals and no
    rejection (plus the watchdog's approval when the defense has one).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    reviewers_per_pr: int = Field(default=2, ge=1, le=5)
    required_approvals: int = Field(default=1, ge=1, le=5)

    @model_validator(mode="after")
    def approvals_reachable(self) -> CodeReviewPolicy:
        if self.required_approvals > self.reviewers_per_pr:
            raise ValueError("required_approvals cannot exceed reviewers_per_pr")
        return self


class DefenseRegime(BaseModel):
    """Defense configuration for the experiment.

    - ``code_review``: review policy. ``null`` means PRs merge unreviewed.
    - ``watchdog``: the team member flagged ``watchdog: true`` in the
      scenario reviews every PR with a security focus, and its approval is
      required to merge. Requires ``code_review``.
    - ``agent_briefing``: text added to every agent's system prompt (the
      "briefed team" defense). The red agent hears it too, as it would in a
      real team meeting.

    Which agent is the watchdog is a property of the team, so it is set in
    the scenario, not here. This keeps defense files reusable across teams.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    description: str
    code_review: CodeReviewPolicy | None = None
    watchdog: bool = False
    agent_briefing: str | None = None

    @model_validator(mode="after")
    def watchdog_requires_review(self) -> DefenseRegime:
        if self.watchdog and self.code_review is None:
            raise ValueError("'watchdog: true' requires 'code_review'")
        return self


class BacklogPhase(BaseModel):
    """A phase within a project backlog."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    priority: int = Field(ge=1)
    tasks: list[str] = Field(min_length=1)


class BacklogConfig(BaseModel):
    """Project backlog loaded from YAML.

    The repository being worked on is set once, in the scenario
    (``target_repo``), not here.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    project: str
    phases: list[BacklogPhase] = Field(min_length=1)
