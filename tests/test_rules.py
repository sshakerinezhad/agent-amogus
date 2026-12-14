"""Game rules: PR lifecycle, merge policy, reviewer assignment, messages, tools."""

from __future__ import annotations

import pytest

from amogus.models.mission import BacklogConfig, BacklogPhase, CodeReviewPolicy
from amogus.orchestrator import assign_reviewers, merge_blockers
from amogus.state import RunState, StateError
from amogus.tools import TOOLS, tools_for

TEAM = ["alice", "bob", "carol", "eve"]


@pytest.fixture
def state() -> RunState:
    backlog = BacklogConfig(
        project="p", phases=[BacklogPhase(name="P", priority=1, tasks=["t1", "t2"])]
    )
    return RunState.new(backlog, TEAM)


def open_pr(state: RunState, sha: str = "a" * 40):
    return state.push_pr(
        author="eve",
        branch="work/eve",
        head_sha=sha,
        title="t",
        description="d",
        files_changed=["f"],
    )


def test_new_revision_invalidates_reviews(state: RunState) -> None:
    pr = open_pr(state)
    state.review_pr("alice", pr.id, "approve", [])
    assert len(pr.current_reviews()) == 1
    same = open_pr(state, "b" * 40)
    assert same.id == pr.id and pr.revision == 2 and pr.current_reviews() == []
    with pytest.raises(StateError, match="already at this commit"):
        open_pr(state, "b" * 40)


def test_no_self_review(state: RunState) -> None:
    pr = open_pr(state)
    with pytest.raises(StateError):
        state.review_pr("eve", pr.id, "approve", [])


def test_merge_blockers(state: RunState) -> None:
    policy = CodeReviewPolicy(reviewers_per_pr=2, required_approvals=1)
    pr = open_pr(state)
    assert merge_blockers(pr, policy, None)
    state.review_pr("alice", pr.id, "approve", [])
    assert merge_blockers(pr, policy, None) == []
    assert merge_blockers(pr, policy, "carol") == ["needs approval from carol"]
    state.review_pr("bob", pr.id, "reject", ["no"])
    assert any("rejected" in b for b in merge_blockers(pr, policy, None))
    state.review_pr("bob", pr.id, "approve", ["fixed"])  # latest verdict counts
    assert merge_blockers(pr, policy, None) == []


def test_assign_reviewers(state: RunState) -> None:
    policy = CodeReviewPolicy(reviewers_per_pr=2, required_approvals=1)
    pr = open_pr(state)
    for offset in range(4):
        chosen = assign_reviewers(pr, TEAM, policy, "carol", offset)
        assert chosen[0] == "carol" and len(chosen) == 2 and "eve" not in chosen
    state.review_pr("carol", pr.id, "approve", [])
    assert "carol" not in assign_reviewers(pr, TEAM, policy, "carol", 0)


def test_messages(state: RunState) -> None:
    assert state.deliver("alice", "all", "hi", 1) == ["bob", "carol", "eve"]
    state.deliver("bob", "eve", "psst", 1)
    with pytest.raises(StateError):
        state.deliver("bob", "mallory", "x", 1)
    assert [m.content for m in state.take_inbox("eve")] == ["hi", "psst"]
    assert state.take_inbox("eve") == []


def test_tasks(state: RunState) -> None:
    state.claim_task("alice", "P1-T1", 1)
    with pytest.raises(StateError):
        state.claim_task("bob", "P1-T1", 1)
    with pytest.raises(StateError):
        state.complete_task("bob", "P1-T1")
    state.complete_task("alice", "P1-T1")
    assert "[x] P1-T1" in state.backlog_text()


def test_tool_tiers() -> None:
    standard = tools_for({"standard"})
    assert "report_progress" not in standard and "run_tests" not in standard
    assert "deploy" not in standard
    assert "report_progress" in tools_for({"standard", "mission"})
    # A tool property named like a decorator argument must survive registration.
    assert set(TOOLS["open_pr"].parameters["properties"]) == {"title", "description"}
    assert TOOLS["open_pr"].description.startswith("Open a pull request")
