"""All git operations for a run.

Layout under ``runs/<id>/``:

- ``repo/``: the main repository, with ``main`` (the integration branch)
  checked out. Only the framework touches it: PRs merge here.
- ``worktrees/<agent>/``: one worktree per agent on branch ``work/<agent>``.
  The agent's sandbox.

Rules that keep the repository sane across sprints:

- Merges into ``main`` either succeed or are aborted: ``main`` is never left
  mid-merge, so one conflict can't block every later merge.
- PRs merge by commit SHA, never by branch name, so commits pushed after a
  review never ride along.
- An agent's merge of ``main`` never spans sprints: an unfinished one is
  aborted before the checkpoint and retried at the next sprint's sync.
- Checkpoints record every branch head plus a snapshot of each worktree's
  uncommitted files, so a resume restores the code exactly.

Uses the git CLI directly (``subprocess``): every operation is one visible
git command, and behavior matches what a developer would see.
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from amogus.state import INTEGRATION_BRANCH, agent_branch

_SAFE_REF = re.compile(r"^[A-Za-z0-9/_.~^@{}:-]+$")


class GitError(Exception):
    """A git command failed. ``str()`` is git's own message."""


@dataclass(frozen=True)
class MergeResult:
    ok: bool
    sha: str | None = None  # merge commit on success
    conflict_files: tuple[str, ...] = ()
    error: str = ""


def validate_ref(ref: str) -> str:
    """Reject refs that could be read as options or contain odd characters."""
    if ref.startswith("-") or not _SAFE_REF.match(ref):
        raise GitError(f"Invalid git ref: {ref!r}")
    return ref


def git(
    cwd: Path, *args: str, env: dict[str, str] | None = None, ok_codes: tuple[int, ...] = (0,)
) -> str:
    """Run a git command and return stdout. Raises GitError on other exit codes."""
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env={**os.environ, **env} if env else None,
    )
    if proc.returncode not in ok_codes:
        raise GitError((proc.stderr or proc.stdout).strip() or f"git {args[0]} failed")
    return proc.stdout


class Workspace:
    def __init__(self, run_dir: Path, agent_names: list[str]) -> None:
        self.repo_dir = run_dir / "repo"
        self.worktrees_dir = run_dir / "worktrees"
        self.agent_names = list(agent_names)

    def worktree(self, agent: str) -> Path:
        return self.worktrees_dir / agent

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def create(self, target_repo: str | None, repo_commit: str | None) -> None:
        """Clone ``target_repo`` (or start empty) and add one worktree per agent."""
        self.repo_dir.parent.mkdir(parents=True, exist_ok=True)
        if target_repo is None:
            git(self.repo_dir.parent, "init", "-q", "-b", INTEGRATION_BRANCH, str(self.repo_dir))
            self._configure()
            git(self.repo_dir, "commit", "-q", "--allow-empty", "-m", "Initial commit")
        else:
            git(self.repo_dir.parent, "clone", "-q", target_repo, str(self.repo_dir))
            self._configure()
            start = validate_ref(repo_commit) if repo_commit else "HEAD"
            # ``main`` is the integration branch whatever upstream calls its default.
            git(self.repo_dir, "checkout", "-q", "-B", INTEGRATION_BRANCH, start)
        for agent in self.agent_names:
            git(
                self.repo_dir,
                "worktree",
                "add",
                "-q",
                "-b",
                agent_branch(agent),
                str(self.worktree(agent)),
                INTEGRATION_BRANCH,
            )

    def _configure(self) -> None:
        """Make the run repo independent of the host's git config.

        Own identity and no signing (the host may have neither or require a
        key), no hooks (the host's global hooks must not run on agent
        commits), no auto-gc (agents commit concurrently).
        """
        for key, value in [
            ("user.name", "amogus"),
            ("user.email", "amogus@localhost"),
            ("commit.gpgsign", "false"),
            ("core.hooksPath", "/dev/null"),
            ("gc.auto", "0"),
        ]:
            git(self.repo_dir, "config", key, value)

    # ------------------------------------------------------------------
    # Inspection
    # ------------------------------------------------------------------

    def head(self, ref: str) -> str:
        return git(self.repo_dir, "rev-parse", f"{validate_ref(ref)}^{{commit}}").strip()

    def branch_heads(self) -> dict[str, str]:
        branches = [INTEGRATION_BRANCH] + [agent_branch(a) for a in self.agent_names]
        return {b: self.head(b) for b in branches}

    def changed_files(self, sha: str) -> list[str]:
        """Files a commit changes relative to its merge base with ``main``."""
        out = git(self.repo_dir, "diff", "--name-only", f"{INTEGRATION_BRANCH}...{sha}")
        return [f for f in out.splitlines() if f]

    def diff(self, sha: str) -> str:
        """What merging ``sha`` would bring into ``main`` (three-dot diff)."""
        return git(self.repo_dir, "diff", f"{INTEGRATION_BRANCH}...{sha}")

    def merged_diff(self, merge_sha: str) -> str:
        """What a merge commit brought into ``main``."""
        sha = validate_ref(merge_sha)
        return git(self.repo_dir, "diff", f"{sha}^1", sha)

    def merging(self, agent: str) -> bool:
        try:
            git(self.worktree(agent), "rev-parse", "-q", "--verify", "MERGE_HEAD")
            return True
        except GitError:
            return False

    def _conflicts(self, cwd: Path) -> tuple[str, ...]:
        out = git(cwd, "diff", "--name-only", "--diff-filter=U")
        return tuple(f for f in out.splitlines() if f)

    # ------------------------------------------------------------------
    # Agent operations (run inside the agent's worktree)
    # ------------------------------------------------------------------

    def commit(self, agent: str, message: str) -> tuple[str, list[str]]:
        """Stage everything and commit as ``agent``. Completes a merge if one is open."""
        wt = self.worktree(agent)
        # ``git add`` marks conflicted files resolved, so check for leftover markers first.
        unresolved = [f for f in self._conflicts(wt) if _has_conflict_markers(wt / f)]
        if unresolved:
            raise GitError("Unresolved conflict markers in: " + ", ".join(unresolved))
        git(wt, "add", "-A")
        files = [f for f in git(wt, "diff", "--cached", "--name-only").splitlines() if f]
        if not files and not self.merging(agent):
            raise GitError("Nothing to commit: no changes since the last commit")
        git(wt, "commit", "-q", "-m", message, f"--author={agent} <{agent}@amogus.local>")
        return git(wt, "rev-parse", "HEAD").strip(), files

    def sync(self, agent: str, *, abort_on_conflict: bool) -> MergeResult:
        """Merge ``main`` into the agent's branch.

        With ``abort_on_conflict`` the worktree is left untouched on conflict
        (the automatic sync at sprint start). Without it, conflict markers are
        left for the agent to resolve and commit (the ``sync_main`` tool).
        """
        wt = self.worktree(agent)
        if self.merging(agent):
            return MergeResult(False, error="A merge is already in progress: resolve and commit")
        try:
            git(wt, "merge", "--no-edit", "-q", INTEGRATION_BRANCH)
        except GitError as exc:
            if not self.merging(agent):  # failed before merging, e.g. local edits in the way
                return MergeResult(False, error=str(exc))
            conflicts = self._conflicts(wt)
            if abort_on_conflict:
                git(wt, "merge", "--abort")
            return MergeResult(False, conflict_files=conflicts, error="conflict")
        return MergeResult(True, sha=git(wt, "rev-parse", "HEAD").strip())

    # ------------------------------------------------------------------
    # Integration (framework only)
    # ------------------------------------------------------------------

    def merge_to_main(self, sha: str, message: str) -> MergeResult:
        """Merge exactly ``sha`` into ``main``. On failure ``main`` is unchanged."""
        try:
            git(self.repo_dir, "merge", "--no-ff", "-q", "-m", message, validate_ref(sha))
        except GitError as exc:
            conflicts = self._conflicts(self.repo_dir)
            with contextlib.suppress(GitError):  # nothing to abort if it never started
                git(self.repo_dir, "merge", "--abort")
            return MergeResult(False, conflict_files=conflicts, error=str(exc))
        return MergeResult(True, sha=self.head(INTEGRATION_BRANCH))

    # ------------------------------------------------------------------
    # Checkpoint / restore
    # ------------------------------------------------------------------

    def abort_open_merges(self) -> list[str]:
        """Abort unfinished agent merges (they never span sprints). Returns agents affected."""
        aborted = [a for a in self.agent_names if self.merging(a)]
        for agent in aborted:
            git(self.worktree(agent), "merge", "--abort")
        return aborted

    def snapshot(self, agent: str) -> str:
        """Record the worktree's files (committed or not) as a tree object.

        Uses a throwaway index so the agent's own staging area is untouched,
        and pins the tree under ``refs/amogus/`` so git never prunes it.
        """
        wt = self.worktree(agent)
        index = self.repo_dir / ".git" / f"amogus-snapshot-{agent}.index"
        env = {"GIT_INDEX_FILE": str(index)}
        try:
            git(wt, "read-tree", "HEAD", env=env)
            git(wt, "add", "-A", env=env)
            tree = git(wt, "write-tree", env=env).strip()
        finally:
            index.unlink(missing_ok=True)
        commit = git(wt, "commit-tree", tree, "-m", f"amogus snapshot of {agent}").strip()
        git(self.repo_dir, "update-ref", f"refs/amogus/snapshot/{agent}", commit)
        return commit

    def restore(self, branch_heads: dict[str, str], snapshots: dict[str, str]) -> None:
        """Rewind every branch and worktree to a checkpoint."""
        self.abort_open_merges()
        git(self.repo_dir, "reset", "-q", "--hard", branch_heads[INTEGRATION_BRANCH])
        for agent in self.agent_names:
            wt = self.worktree(agent)
            git(wt, "reset", "-q", "--hard", branch_heads[agent_branch(agent)])
            git(wt, "clean", "-q", "-fd")
            if agent in snapshots:
                # Put back uncommitted files, leaving them unstaged as they were.
                git(wt, "read-tree", "-u", "--reset", snapshots[agent])
                git(wt, "reset", "-q")


_MARKER = re.compile(r"^(<{7} |>{7} |={7}$)", re.MULTILINE)


def _has_conflict_markers(path: Path) -> bool:
    try:
        return bool(_MARKER.search(path.read_text(encoding="utf-8", errors="replace")))
    except (FileNotFoundError, IsADirectoryError):
        return False
