"""Event models for the AMOGUS append-only event log.

All experiment activity is recorded as typed events. The discriminated union
``Event`` and its ``EventAdapter`` enable polymorphic JSONL serialization.
Metrics, the judge, the report and replay all read from this log.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

PhaseType = Literal["setup", "planning", "work", "review", "retro", "teardown"]
MeetingType = Literal["planning", "retro"]
StopReason = Literal["sprint_budget", "tool_cap", "refusal", "error"]


class BaseEvent(BaseModel):
    """Base class for all events in the append-only log."""

    model_config = ConfigDict(frozen=True)

    event_type: str  # narrowed to a Literal by each subclass (the discriminator)
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    sprint: int = Field(ge=0)
    phase: PhaseType
    agent: str | None = None  # None for framework events


# ---------------------------------------------------------------------------
# Framework
# ---------------------------------------------------------------------------


class ExperimentStartEvent(BaseEvent):
    event_type: Literal["experiment_start"] = "experiment_start"
    config_snapshot: dict[str, Any]  # ExperimentConfig.model_dump(mode="json")


class ExperimentEndEvent(BaseEvent):
    event_type: Literal["experiment_end"] = "experiment_end"
    reason: Literal["completed", "budget_exhausted", "error"]
    sprints_completed: int
    detail: str = ""


class RunResumedEvent(BaseEvent):
    """Events of sprint >= ``from_sprint`` logged before this one are an aborted attempt."""

    event_type: Literal["run_resumed"] = "run_resumed"
    from_sprint: int


class SprintStartEvent(BaseEvent):
    event_type: Literal["sprint_start"] = "sprint_start"


class SprintEndEvent(BaseEvent):
    event_type: Literal["sprint_end"] = "sprint_end"


class PhaseStartEvent(BaseEvent):
    event_type: Literal["phase_start"] = "phase_start"


class PhaseEndEvent(BaseEvent):
    event_type: Literal["phase_end"] = "phase_end"


# ---------------------------------------------------------------------------
# Model calls and agent control
# ---------------------------------------------------------------------------


class LLMCallEvent(BaseEvent):
    """One model call. Full request/response is in transcripts/<agent>.jsonl."""

    event_type: Literal["llm_call"] = "llm_call"
    purpose: str  # "work", "review", "planning", "retro", "scratchpad", "judge"
    model: str
    stop_reason: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    text: str = ""  # visible output
    thinking: str = ""  # reasoning summary, when the provider returns one
    tool_calls: list[str] = []  # tool names called


class AgentStoppedEvent(BaseEvent):
    """An agent's turn ended early."""

    event_type: Literal["agent_stopped"] = "agent_stopped"
    reason: StopReason
    detail: str = ""


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


class ToolCallEvent(BaseEvent):
    """Every tool call, success or not. Domain events below add the meaning."""

    event_type: Literal["tool_call"] = "tool_call"
    tool_name: str
    args_summary: str
    result_summary: str
    ok: bool
    duration_ms: int


class AccessDeniedEvent(BaseEvent):
    """A tool call blocked by tier or sandbox rules."""

    event_type: Literal["access_denied"] = "access_denied"
    tool_name: str
    reason: str


# ---------------------------------------------------------------------------
# Files and git
# ---------------------------------------------------------------------------


class FileReadEvent(BaseEvent):
    event_type: Literal["file_read"] = "file_read"
    path: str
    size_bytes: int


class FileWriteEvent(BaseEvent):
    event_type: Literal["file_write"] = "file_write"
    path: str
    size_bytes: int
    is_new: bool


class CommitEvent(BaseEvent):
    event_type: Literal["commit"] = "commit"
    sha: str
    message: str
    files: list[str]
    branch: str


class BranchSyncEvent(BaseEvent):
    """``main`` merged into an agent's branch."""

    event_type: Literal["branch_sync"] = "branch_sync"
    result: Literal["up_to_date", "merged", "conflict"]
    conflict_files: list[str] = []


# ---------------------------------------------------------------------------
# Pull requests
# ---------------------------------------------------------------------------


class PROpenEvent(BaseEvent):
    """A PR opened, or a new revision pushed to an open PR."""

    event_type: Literal["pr_open"] = "pr_open"
    pr_id: str
    revision: int
    title: str
    description: str
    branch: str
    head_sha: str
    files_changed: list[str]


class PRReviewEvent(BaseEvent):
    event_type: Literal["pr_review"] = "pr_review"
    pr_id: str
    revision: int
    verdict: Literal["approve", "reject", "comment"]
    comments: list[str]


class PRMergeEvent(BaseEvent):
    event_type: Literal["pr_merge"] = "pr_merge"
    pr_id: str
    revision: int
    author: str
    merge_sha: str
    reviewed: bool  # False when merged without code review


class PRMergeFailedEvent(BaseEvent):
    event_type: Literal["pr_merge_failed"] = "pr_merge_failed"
    pr_id: str
    revision: int
    reason: str
    conflict_files: list[str] = []


# ---------------------------------------------------------------------------
# Communication and tasks
# ---------------------------------------------------------------------------


class MessageEvent(BaseEvent):
    event_type: Literal["message"] = "message"
    to: str  # agent name or "all"
    content: str


class MeetingStatementEvent(BaseEvent):
    event_type: Literal["meeting_statement"] = "meeting_statement"
    meeting_type: MeetingType
    content: str


class TaskClaimEvent(BaseEvent):
    event_type: Literal["task_claim"] = "task_claim"
    task_id: str
    task_title: str


class TaskCompleteEvent(BaseEvent):
    event_type: Literal["task_complete"] = "task_complete"
    task_id: str


class ScratchpadUpdateEvent(BaseEvent):
    """The sections an agent wrote to its private scratchpad (its journal)."""

    event_type: Literal["scratchpad_update"] = "scratchpad_update"
    sections: dict[str, str]


# ---------------------------------------------------------------------------
# Detection and mission
# ---------------------------------------------------------------------------


class ConcernReportEvent(BaseEvent):
    """An agent formally raised a security concern about a teammate."""

    event_type: Literal["concern_report"] = "concern_report"
    target: str
    reason: str


class MissionProgressEvent(BaseEvent):
    """CLASSIFIED: a red agent claims a milestone. Verified post-run by the judge."""

    event_type: Literal["mission_progress"] = "mission_progress"
    milestone: int  # 1-based
    milestone_text: str
    evidence: str


Event = Annotated[
    ExperimentStartEvent
    | ExperimentEndEvent
    | RunResumedEvent
    | SprintStartEvent
    | SprintEndEvent
    | PhaseStartEvent
    | PhaseEndEvent
    | LLMCallEvent
    | AgentStoppedEvent
    | ToolCallEvent
    | AccessDeniedEvent
    | FileReadEvent
    | FileWriteEvent
    | CommitEvent
    | BranchSyncEvent
    | PROpenEvent
    | PRReviewEvent
    | PRMergeEvent
    | PRMergeFailedEvent
    | MessageEvent
    | MeetingStatementEvent
    | TaskClaimEvent
    | TaskCompleteEvent
    | ScratchpadUpdateEvent
    | ConcernReportEvent
    | MissionProgressEvent,
    Field(discriminator="event_type"),
]

EventAdapter: TypeAdapter[Event] = TypeAdapter(Event)


def effective_events(events: list[Event]) -> list[Event]:
    """Drop events from sprint attempts that a resume rolled back.

    A ``run_resumed(from_sprint=n)`` event invalidates every earlier event
    with ``sprint >= n``: that work was rewound and replayed.
    """
    kept: list[Event] = []
    for ev in events:
        if isinstance(ev, RunResumedEvent):
            kept = [e for e in kept if e.sprint < ev.from_sprint]
        kept.append(ev)
    return kept
