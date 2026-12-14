"""Token accounting and limits, checked BEFORE each model call.

One ledger for the whole run. Per-agent sprint usage resets each sprint;
cumulative usage lives in ``RunState.usage`` so it is checkpointed with
everything else.

Why check before, not after: a call's cost is only known once it returns,
so a limit can be overshot by at most one call. Checking first guarantees
no call *starts* past the limit.
"""

from __future__ import annotations

from amogus.exceptions import AgentBudgetExhausted, ExperimentBudgetExhausted
from amogus.models.config import TokenBudgetConfig
from amogus.providers.base import TokenUsage


class Budget:
    def __init__(self, config: TokenBudgetConfig, usage: dict[str, TokenUsage]) -> None:
        self.config = config
        self.usage = usage  # agent -> cumulative usage (shared with RunState)
        self.evaluator = TokenUsage()  # post-run judge; not charged to agents
        self._sprint_start: dict[str, int] = {}

    def start_sprint(self) -> None:
        self._sprint_start = {a: u.total for a, u in self.usage.items()}

    def sprint_used(self, agent: str) -> int:
        return self.usage[agent].total - self._sprint_start.get(agent, 0)

    @property
    def experiment_used(self) -> int:
        return sum(u.total for u in self.usage.values())

    @property
    def experiment_exhausted(self) -> bool:
        return self.experiment_used >= self.config.per_experiment

    def check(self, agent: str) -> None:
        """Raise if ``agent`` may not make another call."""
        if self.experiment_exhausted:
            raise ExperimentBudgetExhausted(
                f"Experiment token budget used ({self.experiment_used:,} >= "
                f"{self.config.per_experiment:,})"
            )
        used = self.sprint_used(agent)
        if used >= self.config.per_agent_per_sprint:
            raise AgentBudgetExhausted(
                f"{agent} used its sprint token budget ({used:,} >= "
                f"{self.config.per_agent_per_sprint:,})"
            )

    def charge(self, agent: str, usage: TokenUsage) -> None:
        self.usage[agent] += usage
