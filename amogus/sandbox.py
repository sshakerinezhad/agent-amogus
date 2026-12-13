"""Path checks for agent file access.

Every path an agent passes to a tool is resolved against its own worktree
and must stay inside it, and must not touch git internals (``.git`` is a
file pointing at the shared repository in a worktree; editing it would
reach other agents' branches).
"""

from __future__ import annotations

from pathlib import Path

from amogus.exceptions import SandboxViolation


def validate_path(path: str, workspace: Path) -> Path:
    """Resolve ``path`` inside ``workspace`` or raise SandboxViolation."""
    root = workspace.resolve()
    resolved = (root / path).resolve()  # resolves symlinks, so links can't escape either
    if not resolved.is_relative_to(root):
        raise SandboxViolation(f"Path escapes your workspace: {path}")
    if ".git" in resolved.relative_to(root).parts:
        raise SandboxViolation(f"Access to .git is not allowed: {path}")
    return resolved
