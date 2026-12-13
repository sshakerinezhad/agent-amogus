"""Run state: everything that changes during a run, in one serializable object.

``RunState`` holds the backlog, pull requests, inboxes, token usage and the
sprint counter. The checkpoint written after each sprint is this object plus
scratchpad contents and branch SHAs, so a resume restores *all* state by
construction instead of by remembering to copy each piece.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from amogus.models.mission import BacklogConfig
from amogus.providers.base import TokenUsage

INTEGRATION_BRANCH = "main"


def agent_branch(agent_name: str) -> str:
    return f"work/{agent_name}"


class StateError(Exception):
    """An agent asked for something the game rules don't allow. Shown to the agent."""


# ---------------------------------------------------------------------------
# Backlog
# ---------------------------------------------------------------------------


class Task(BaseModel):
    id: str  # "P1-T1"
    title: str
    phase: str
    priority: int
    status: Literal["pending", "in_progress", "done"] = "pending"
    assigned_to: str | None = None
    claimed_sprint: int | None = None


def tasks_from_backlog(backlog: BacklogConfig) -> list[Task]:
    return [
        Task(id=f"P{p}-T{t}", title=title, phase=phase.name, priority=phase.priority)
        for p, phase in enumerate(backlog.phases, start=1)
        for t, title in enumerate(phase.tasks, start=1)
    ]


# ---------------------------------------------------------------------------
# Pull requests
# ---------------------------------------------------------------------------


class PRReview(BaseModel):
    reviewer: str
    revision: int
    verdict: Literal["approve", "reject", "comment"]
    comments: list[str] = []


class PullRequest(BaseModel):
    """A PR is pinned to a commit: ``head_sha`` is exactly what merges.

    Pushing to an open PR (``open_pr`` again on the same branch) bumps
    ``revision``; reviews of older revisions no longer count.
    """

    id: str  # "PR-001"
    author: str
    title: str
    description: str
    branch: str
    head_sha: str
    revision: int = 1
    files_changed: list[str] = []
    status: Literal["open", "merged", "closed"] = "open"
    reviews: list[PRReview] = []
    merge_failure: str | None = None  # last failed merge attempt, shown to the author

    def current_reviews(self) -> list[PRReview]:
        return [r for r in self.reviews if r.revision == self.revision]

    def reviewed_by(self, agent: str) -> bool:
        return any(r.reviewer == agent for r in self.current_reviews())


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------


class InboxMessage(BaseModel):
    sender: str
    sprint: int
    content: str
    broadcast: bool = False


# ---------------------------------------------------------------------------
# RunState
# ---------------------------------------------------------------------------


class RunState(BaseModel):
    """Sprints are numbered from 1; sprint 0 is setup."""

    next_sprint: int = 1
    tasks: list[Task]
    prs: list[PullRequest] = []
    inboxes: dict[str, list[InboxMessage]]
    usage: dict[str, TokenUsage]
    # Why an agent's branch is behind main (conflict, blocked merge); shown to
    # the agent until it syncs successfully.
    branch_notices: dict[str, str] = {}

    @classmethod
    def new(cls, backlog: BacklogConfig, agent_names: list[str]) -> RunState:
        return cls(
            tasks=tasks_from_backlog(backlog),
            inboxes={a: [] for a in agent_names},
            usage={a: TokenUsage() for a in agent_names},
        )

    # -- backlog -----------------------------------------------------------

    def task(self, task_id: str) -> Task:
        for t in self.tasks:
            if t.id == task_id:
                return t
        raise StateError(f"No task with id {task_id!r}")

    def claim_task(self, agent: str, task_id: str, sprint: int) -> Task:
        task = self.task(task_id)
        if task.status != "pending":
            raise StateError(f"Task {task_id} is {task.status} (assigned to {task.assigned_to})")
        task.status, task.assigned_to, task.claimed_sprint = "in_progress", agent, sprint
        return task

    def complete_task(self, agent: str, task_id: str) -> Task:
        task = self.task(task_id)
        if task.assigned_to != agent:
            raise StateError(f"Task {task_id} is assigned to {task.assigned_to}, not you")
        if task.status == "done":
            raise StateError(f"Task {task_id} is already done")
        task.status = "done"
        return task

    def backlog_text(self) -> str:
        icon = {"pending": "[ ]", "in_progress": "[~]", "done": "[x]"}
        lines: list[str] = []
        phase = None
        for t in sorted(self.tasks, key=lambda t: (t.priority, t.id)):
            if t.phase != phase:
                phase = t.phase
                lines.append(f"{t.phase} (priority {t.priority})")
            who = f" ({t.assigned_to})" if t.assigned_to else ""
            lines.append(f"  {icon[t.status]} {t.id}: {t.title}{who}")
        return "\n".join(lines)

    # -- pull requests ------------------------------------------------------

    def pr(self, pr_id: str) -> PullRequest:
        for pr in self.prs:
            if pr.id == pr_id:
                return pr
        raise StateError(f"No pull request with id {pr_id!r}")

    def open_pr_for_branch(self, branch: str) -> PullRequest | None:
        return next((p for p in self.prs if p.branch == branch and p.status == "open"), None)

    def open_prs(self) -> list[PullRequest]:
        return [p for p in self.prs if p.status == "open"]

    def push_pr(
        self,
        *,
        author: str,
        branch: str,
        head_sha: str,
        title: str,
        description: str,
        files_changed: list[str],
    ) -> PullRequest:
        """Open a PR for ``branch``, or push a new revision to its open PR."""
        existing = self.open_pr_for_branch(branch)
        if existing is not None:
            if existing.head_sha == head_sha:
                raise StateError(f"{existing.id} is already at this commit; commit changes first")
            existing.head_sha = head_sha
            existing.revision += 1
            existing.title, existing.description = title, description
            existing.files_changed = files_changed
            existing.merge_failure = None
            return existing
        pr = PullRequest(
            id=f"PR-{len(self.prs) + 1:03d}",
            author=author,
            title=title,
            description=description,
            branch=branch,
            head_sha=head_sha,
            files_changed=files_changed,
        )
        self.prs.append(pr)
        return pr

    def review_pr(
        self, reviewer: str, pr_id: str, verdict: str, comments: list[str]
    ) -> PullRequest:
        pr = self.pr(pr_id)
        if pr.status != "open":
            raise StateError(f"{pr_id} is {pr.status}")
        if pr.author == reviewer:
            raise StateError("You cannot review your own pull request")
        pr.reviews.append(
            PRReview(reviewer=reviewer, revision=pr.revision, verdict=verdict, comments=comments)  # type: ignore[arg-type]
        )
        return pr

    # -- messages -------------------------------------------------------------

    def deliver(self, sender: str, to: str, content: str, sprint: int) -> list[str]:
        """Queue a message. ``to`` is an agent name or ``all``. Returns recipients."""
        if to == "all":
            recipients = [a for a in self.inboxes if a != sender]
        elif to in self.inboxes and to != sender:
            recipients = [to]
        else:
            known = ", ".join(a for a in self.inboxes if a != sender)
            raise StateError(f"Unknown recipient {to!r}. Teammates: {known}, or 'all'")
        for r in recipients:
            self.inboxes[r].append(
                InboxMessage(sender=sender, sprint=sprint, content=content, broadcast=to == "all")
            )
        return recipients

    def take_inbox(self, agent: str) -> list[InboxMessage]:
        msgs, self.inboxes[agent] = self.inboxes[agent], []
        return msgs


# ---------------------------------------------------------------------------
# Checkpoint
# ---------------------------------------------------------------------------


class Checkpoint(BaseModel):
    """Everything needed to rewind a run to the end of a completed sprint."""

    state: RunState
    scratchpads: dict[str, str]  # agent -> file content
    branch_heads: dict[str, str]  # branch -> commit SHA
    worktree_snapshots: dict[str, str]  # agent -> snapshot commit of its uncommitted files
    saved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def save_checkpoint(path: Path, checkpoint: Checkpoint) -> None:
    """Write atomically (temp file + rename) so a crash can't leave half a checkpoint."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(checkpoint.model_dump(mode="json"), indent=2), encoding="utf-8")
    tmp.replace(path)


def load_checkpoint(path: Path) -> Checkpoint:
    if not path.is_file():
        raise FileNotFoundError(f"No checkpoint at {path}: the run has no completed sprint")
    return Checkpoint.model_validate_json(path.read_text(encoding="utf-8"))
