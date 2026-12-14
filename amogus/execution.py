"""Running agent-written code (run_tests / run_linter).

The red agent writes some of the code these tools execute, so where it runs
is a safety decision, set by ``code_execution.mode``:

- ``docker``: a throwaway container per call. No network (nothing can be
  exfiltrated), the worktree mounted read-only (tests can't rewrite the
  code under review), read-only root filesystem, a non-root user, all
  capabilities dropped, CPU/memory/process limits, nothing from the host
  environment. The image must contain the project's test tools and
  dependencies, since the container can't download anything.
- ``host_unsafe``: directly on this machine, with API keys and other
  secrets removed from the environment and a timeout, but with your user's
  file and network access. Only in a throwaway VM.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
from pathlib import Path

from amogus.exceptions import ConfigError
from amogus.models.config import CodeExecutionConfig

# Host variables passed to processes in host_unsafe mode. Everything else
# (API keys, tokens, cloud credentials) is withheld.
_SAFE_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TERM", "TMPDIR", "VIRTUAL_ENV", "PYTHONPATH")

# Container limits. Generous for a test suite, small enough that a fork bomb
# or memory hog can't take the host down.
_DOCKER_LIMITS = ("--memory", "2g", "--cpus", "2", "--pids-limit", "256")


def preflight(cfg: CodeExecutionConfig) -> None:
    """Fail before a run starts if its code execution mode can't work."""
    if cfg.mode != "docker":
        return
    try:
        subprocess.run(
            ["docker", "image", "inspect", cfg.docker_image], capture_output=True, check=True
        )
    except FileNotFoundError as exc:
        raise ConfigError(
            "code_execution.mode is docker but the docker CLI is not installed"
        ) from exc
    except subprocess.CalledProcessError as exc:
        raise ConfigError(
            f"Docker image {cfg.docker_image!r} not found, or the Docker daemon is not running. "
            f"Build the default image with: docker build -t amogus-runner docker/"
        ) from exc


def _container_user() -> str:
    """The host user's uid, so the read-only mount is readable whatever its
    permissions; ``nobody`` instead of root when the host user is root."""
    uid, gid = os.getuid(), os.getgid()
    return f"{uid}:{gid}" if uid != 0 else "65534:65534"


def _docker_argv(
    cfg: CodeExecutionConfig, workspace: Path, name: str, argv: list[str]
) -> list[str]:
    return [
        "docker", "run", "--rm", "--name", name,
        "--network", "none",
        "--read-only", "--tmpfs", "/tmp:rw,size=256m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", _container_user(),
        *_DOCKER_LIMITS,
        "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-v", f"{workspace.resolve()}:/work:ro", "-w", "/work",
        cfg.docker_image,
        *argv,
    ]  # fmt: skip


async def run_command(cfg: CodeExecutionConfig, workspace: Path, argv: list[str]) -> str:
    """Run ``argv`` in ``workspace`` per ``cfg.mode``. Returns exit code and output."""
    if cfg.mode == "docker":
        name = f"amogus-{uuid.uuid4().hex[:12]}"
        argv, env, cwd = _docker_argv(cfg, workspace, name, argv), None, None
    elif cfg.mode == "host_unsafe":
        name = ""
        env = {k: os.environ[k] for k in _SAFE_ENV if k in os.environ}
        cwd = workspace
    else:
        raise ConfigError("Code execution is disabled (code_execution.mode: none)")

    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=cwd, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=cfg.timeout_seconds)
    except TimeoutError:
        if name:  # killing the docker client would leave the container running
            await asyncio.to_thread(
                subprocess.run, ["docker", "rm", "-f", name], capture_output=True
            )
        proc.kill()
        await proc.wait()
        return f"Timed out after {cfg.timeout_seconds}s"
    return f"exit code {proc.returncode}\n{out.decode(errors='replace')}"
