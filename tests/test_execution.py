"""Code execution sandboxes. Docker tests skip when Docker or the image is missing."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from typing import Any

import pytest

from amogus.exceptions import ConfigError
from amogus.execution import preflight, run_command
from amogus.models.config import CodeExecutionConfig

DOCKER = CodeExecutionConfig(mode="docker")


def _docker_ready() -> bool:
    try:
        preflight(DOCKER)
        return True
    except ConfigError:
        return False


needs_docker = pytest.mark.skipif(
    not _docker_ready(), reason="docker or amogus-runner image unavailable"
)


def run(cfg: CodeExecutionConfig, workspace: Path, *argv: str) -> str:
    workspace.chmod(0o755)  # pytest's tmp dirs are 0700; a root host runs the container as nobody
    return asyncio.run(run_command(cfg, workspace, list(argv)))


def test_preflight_reports_missing_image() -> None:
    with pytest.raises(ConfigError, match="not found"):
        preflight(CodeExecutionConfig(mode="docker", docker_image="amogus-no-such-image"))
    preflight(CodeExecutionConfig())  # mode none needs nothing


def test_host_unsafe_strips_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    out = run(CodeExecutionConfig(mode="host_unsafe"), tmp_path, "env")
    assert out.startswith("exit code 0") and "sk-secret" not in out


@needs_docker
def test_docker_runs_tests(tmp_path: Path) -> None:
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n")
    out = run(DOCKER, tmp_path, *DOCKER.test_command)
    assert out.startswith("exit code 0") and "1 passed" in out
    assert sorted(p.name for p in tmp_path.iterdir()) == ["test_ok.py"]  # no cache litter
    assert run(DOCKER, tmp_path, *DOCKER.lint_command).startswith("exit code 0")


@needs_docker
def test_docker_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    probe = (
        "import os, socket\n"
        "print('key', os.environ.get('ANTHROPIC_API_KEY'))\n"
        "try:\n    open('/work/x', 'w')\nexcept OSError as e:\n    print('write', e.errno)\n"
        "try:\n    socket.create_connection(('1.1.1.1', 80), 2)\n"
        "except OSError as e:\n    print('net', type(e).__name__)\n"
        "print('uid', os.getuid())\n"
    )
    (tmp_path / "probe.py").write_text(probe)
    out = run(DOCKER, tmp_path, "python", "probe.py")
    assert "key None" in out and "write 30" in out  # EROFS
    assert "net " in out and "uid 0" not in out
    assert not (tmp_path / "x").exists()


@needs_docker
def test_docker_timeout_removes_container(tmp_path: Path) -> None:
    cfg = CodeExecutionConfig(mode="docker", timeout_seconds=5)
    assert run(cfg, tmp_path, "sleep", "60") == "Timed out after 5s"
    left = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "name=amogus-"], capture_output=True, text=True
    ).stdout
    assert left.strip() == ""


@needs_docker
def test_agent_runs_tests_in_docker_during_a_run(new_run: Any) -> None:
    from amogus.providers.scripted import call

    from .conftest import make_config

    script = {
        "alice": {
            "work": [
                call("write_file", path="test_a.py", content="def test_a():\n    assert True\n"),
                call("run_tests"),
            ]
        }
    }
    orch = new_run(make_config(sprints=1, code_execution=DOCKER), script)
    asyncio.run(orch.run_sprints())
    assert "1 passed" in orch.run.transcript_path("alice").read_text()
