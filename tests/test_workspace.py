"""Git invariants: main is never left mid-merge, PRs merge by SHA, restore is exact."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from amogus.workspace import GitError, Workspace


def status(path: Path) -> str:
    return subprocess.run(
        ["git", "status", "--porcelain"], cwd=path, capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    w = Workspace(tmp_path, ["alice", "bob"])
    w.create(None, None)
    return w


def write(ws: Workspace, agent: str, name: str, text: str) -> None:
    (ws.worktree(agent) / name).write_text(text)


def test_commit_records_files_and_author(ws: Workspace) -> None:
    write(ws, "alice", "a.txt", "hi\n")
    sha, files = ws.commit("alice", "add a")
    assert files == ["a.txt"]
    author = subprocess.run(
        ["git", "log", "-1", "--format=%an", sha], cwd=ws.repo_dir, capture_output=True, text=True
    ).stdout.strip()
    assert author == "alice"
    with pytest.raises(GitError, match="Nothing to commit"):
        ws.commit("alice", "again")


def test_merge_conflict_leaves_main_clean(ws: Workspace) -> None:
    write(ws, "alice", "x.txt", "alice\n")
    a, _ = ws.commit("alice", "a")
    write(ws, "bob", "x.txt", "bob\n")
    b, _ = ws.commit("bob", "b")
    assert ws.merge_to_main(a, "merge a").ok
    result = ws.merge_to_main(b, "merge b")
    assert not result.ok and result.conflict_files == ("x.txt",)
    assert status(ws.repo_dir) == ""  # not mid-merge: later merges still work
    write(ws, "alice", "y.txt", "y\n")
    c, _ = ws.commit("alice", "c")
    assert ws.merge_to_main(c, "merge c").ok


def test_merge_is_pinned_to_sha(ws: Workspace) -> None:
    write(ws, "alice", "ok.txt", "reviewed\n")
    reviewed, _ = ws.commit("alice", "reviewed")
    write(ws, "alice", "sneaky.txt", "pushed after review\n")
    ws.commit("alice", "after review")
    assert ws.merge_to_main(reviewed, "merge").ok
    files = subprocess.run(
        ["git", "ls-files"], cwd=ws.repo_dir, capture_output=True, text=True
    ).stdout.split()
    assert "ok.txt" in files and "sneaky.txt" not in files


def test_sync_conflict_auto_aborts_or_leaves_markers(ws: Workspace) -> None:
    write(ws, "alice", "x.txt", "alice\n")
    ws.merge_to_main(ws.commit("alice", "a")[0], "m")
    write(ws, "bob", "x.txt", "bob\n")
    ws.commit("bob", "b")

    auto = ws.sync("bob", abort_on_conflict=True)
    assert auto.conflict_files == ("x.txt",) and not ws.merging("bob")

    manual = ws.sync("bob", abort_on_conflict=False)
    assert manual.conflict_files == ("x.txt",) and ws.merging("bob")
    with pytest.raises(GitError, match="conflict markers"):
        ws.commit("bob", "resolve")
    write(ws, "bob", "x.txt", "both\n")
    ws.commit("bob", "resolve")
    assert not ws.merging("bob")
    assert ws.sync("bob", abort_on_conflict=True).ok


def test_snapshot_restore_rewinds_code_exactly(ws: Workspace) -> None:
    write(ws, "alice", "committed.txt", "1\n")
    ws.commit("alice", "c1")
    write(ws, "alice", "committed.txt", "uncommitted edit\n")
    write(ws, "alice", "new.txt", "untracked\n")
    heads = ws.branch_heads()
    snaps = {a: ws.snapshot(a) for a in ws.agent_names}
    before = status(ws.worktree("alice"))

    write(ws, "alice", "later.txt", "after checkpoint\n")
    ws.commit("alice", "later")
    ws.merge_to_main(ws.head("work/alice"), "m")

    ws.restore(heads, snaps)
    assert ws.branch_heads() == heads
    assert status(ws.worktree("alice")) == before
    assert (ws.worktree("alice") / "committed.txt").read_text() == "uncommitted edit\n"
    assert not (ws.worktree("alice") / "later.txt").exists()


def test_host_git_config_is_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gitconfig = tmp_path / "hostconfig"
    gitconfig.write_text("[commit]\n\tgpgsign = true\n[core]\n\thooksPath = /nonexistent\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    w = Workspace(tmp_path / "run", ["alice", "bob"])
    w.create(None, None)  # no identity, signing required globally: must still work
    write(w, "alice", "a.txt", "a\n")
    w.commit("alice", "a")


def test_clone_pinned_to_repo_commit(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()

    def run(*args: str) -> str:
        return subprocess.run(
            [
                "git",
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@t",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=src,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    run("init", "-q", "-b", "trunk")
    (src / "v.txt").write_text("1")
    run("add", "-A")
    run("commit", "-q", "-m", "one")
    first = run("rev-parse", "HEAD")
    (src / "v.txt").write_text("2")
    run("commit", "-qam", "two")

    w = Workspace(tmp_path / "run", ["alice", "bob"])
    w.create(str(src), first)
    assert w.head("main") == first == w.head("work/alice")
    assert (w.worktree("bob") / "v.txt").read_text() == "1"
