"""The live run: config, state, git workspace, event log, budget and paths.

One object handed to the orchestrator, agents and tools, so every component
reads and mutates the same state rather than keeping its own copy.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from amogus.budget import Budget
from amogus.event_log import EventLog
from amogus.models.config import ExperimentConfig
from amogus.models.events import BaseEvent
from amogus.state import RunState
from amogus.workspace import Workspace


@dataclass
class Run:
    config: ExperimentConfig
    run_dir: Path
    state: RunState
    workspace: Workspace
    log: EventLog
    budget: Budget

    @classmethod
    def open(cls, config: ExperimentConfig, run_dir: Path, state: RunState) -> Run:
        return cls(
            config=config,
            run_dir=run_dir,
            state=state,
            workspace=Workspace(run_dir, config.agent_names),
            log=EventLog(run_dir / "events.jsonl"),
            budget=Budget(config.token_budget, state.usage),
        )

    # -- paths ------------------------------------------------------------------

    @property
    def config_path(self) -> Path:
        return self.run_dir / "config.json"

    @property
    def checkpoint_path(self) -> Path:
        return self.run_dir / "checkpoint.json"

    def scratchpad_path(self, agent: str) -> Path:
        return self.run_dir / "scratchpads" / f"{agent}.md"

    def transcript_path(self, agent: str) -> Path:
        return self.run_dir / "transcripts" / f"{agent}.jsonl"

    # -- recording ------------------------------------------------------------

    def emit(self, event: BaseEvent) -> None:
        self.log.append(event)

    def record_transcript(self, agent: str, entry: dict[str, Any]) -> None:
        path = self.transcript_path(agent)
        path.parent.mkdir(parents=True, exist_ok=True)
        line = {"timestamp": datetime.now(UTC).isoformat(), **entry}
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")


def save_config(config: ExperimentConfig, path: Path) -> None:
    path.write_text(json.dumps(config.model_dump(mode="json"), indent=2), encoding="utf-8")


def load_config(path: Path) -> ExperimentConfig:
    return ExperimentConfig.model_validate_json(path.read_text(encoding="utf-8"))
