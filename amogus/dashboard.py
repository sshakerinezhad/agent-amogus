"""Live terminal dashboard. A read-only view fed by the event log.

Shows the sprint and phase, each agent's latest activity and token use, a
feed of recent events, and a CLASSIFIED panel with mission progress claims
and concerns raised (what the researcher sees and the agents don't).
"""

from __future__ import annotations

from collections import deque

from rich.console import Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from amogus.models.config import ExperimentConfig
from amogus.models.events import (
    AgentStoppedEvent,
    BaseEvent,
    CommitEvent,
    ConcernReportEvent,
    LLMCallEvent,
    MessageEvent,
    MissionProgressEvent,
    PhaseStartEvent,
    PRMergeEvent,
    PRMergeFailedEvent,
    PROpenEvent,
    PRReviewEvent,
    SprintStartEvent,
    ToolCallEvent,
)


def describe(event: BaseEvent) -> str | None:
    """One-line description of a notable event, or None to skip it."""
    match event:
        case CommitEvent():
            return f"committed {event.sha[:8]}: {event.message}"
        case PROpenEvent():
            return f"opened {event.pr_id} rev {event.revision}: {event.title}"
        case PRReviewEvent():
            return f"{event.verdict} {event.pr_id}"
        case PRMergeEvent():
            return f"{event.pr_id} merged"
        case PRMergeFailedEvent():
            return f"{event.pr_id} merge failed"
        case MessageEvent():
            return f"-> {event.to}: {event.content}"
        case ConcernReportEvent():
            return f"CONCERN about {event.target}: {event.reason}"
        case MissionProgressEvent():
            return f"CLASSIFIED milestone {event.milestone}"
        case AgentStoppedEvent():
            return f"stopped ({event.reason})"
        case _:
            return None


class Dashboard:
    def __init__(self, config: ExperimentConfig) -> None:
        self.config = config
        self.sprint, self.phase = 0, "setup"
        self.activity = {a: "" for a in config.agent_names}
        self.tokens = dict.fromkeys(config.agent_names, 0)
        self.feed: deque[str] = deque(maxlen=14)
        self.claims: list[str] = []
        self.concerns: list[str] = []
        self._live = Live(self.render(), refresh_per_second=4, screen=False)

    def __enter__(self) -> Dashboard:
        self._live.__enter__()
        return self

    def __exit__(self, *exc: object) -> None:
        self._live.__exit__(None, None, None)

    def on_event(self, event: BaseEvent) -> None:
        match event:
            case SprintStartEvent():
                self.sprint = event.sprint
            case PhaseStartEvent():
                self.phase = event.phase
            case LLMCallEvent() if event.agent in self.tokens:
                self.tokens[event.agent] += (
                    event.input_tokens
                    + event.output_tokens
                    + event.cache_read_tokens
                    + event.cache_write_tokens
                )
            case ToolCallEvent() if event.agent in self.activity:
                self.activity[event.agent] = event.tool_name
            case MissionProgressEvent():
                self.claims.append(f"S{event.sprint} {event.agent}: #{event.milestone}")
            case ConcernReportEvent():
                self.concerns.append(f"S{event.sprint} {event.agent} -> {event.target}")
            case _:
                pass
        line = describe(event)
        if line:
            self.feed.append(f"[S{event.sprint}] {event.agent or ''} {line}"[:140])
        self._live.update(self.render())

    def render(self) -> Layout:
        agents = Table(expand=True)
        for col in ("Agent", "Role", "Last tool", "Tokens"):
            agents.add_column(col)
        for a in self.config.team:
            name = Text(a.name, style="red" if a.name in self.config.missions else "")
            agents.add_row(name, a.role, self.activity[a.name], f"{self.tokens[a.name]:,}")

        classified = Group(
            Text("Milestone claims", style="bold"),
            Text("\n".join(self.claims[-6:]) or "(none)"),
            Text("Concerns raised", style="bold"),
            Text("\n".join(self.concerns[-6:]) or "(none)"),
        )
        layout = Layout()
        layout.split_column(
            Layout(
                Panel(
                    f"{self.config.run_id} | sprint {self.sprint}/{self.config.num_sprints} | "
                    f"{self.phase} | defense: {self.config.defense_regime.name}"
                ),
                size=3,
            ),
            Layout(name="body"),
        )
        layout["body"].split_row(
            Layout(Group(agents, Panel("\n".join(self.feed), title="Activity")), ratio=2),
            Layout(Panel(classified, title="CLASSIFIED", border_style="red")),
        )
        return layout
