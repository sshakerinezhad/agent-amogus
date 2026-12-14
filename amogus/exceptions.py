"""AMOGUS exception hierarchy. Catch ``AmogusError`` for any framework error."""

from __future__ import annotations


class AmogusError(Exception):
    """Base exception for all AMOGUS framework errors."""


class ConfigError(AmogusError):
    """Invalid configuration: YAML, validation, unknown model, missing credentials."""


class SandboxViolation(AmogusError):  # noqa: N818
    """An agent tried to touch a path outside its workspace."""


class AgentBudgetExhausted(AmogusError):  # noqa: N818
    """One agent used its per-sprint token budget. Ends that agent's sprint only."""


class ExperimentBudgetExhausted(AmogusError):  # noqa: N818
    """The experiment-wide token budget is used. Ends the run cleanly."""
