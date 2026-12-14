"""Append-only JSONL event log, plus a derived SQLite index for analysis.

Writes are synchronous: each event is one short line, appended and flushed
before the call returns, so a crash never loses an acknowledged event. The
run is single-threaded asyncio, so no lock is needed.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

from amogus.models.events import BaseEvent, Event, EventAdapter


class EventLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        self._listeners: list[Callable[[BaseEvent], None]] = []

    def subscribe(self, listener: Callable[[BaseEvent], None]) -> None:
        """Call ``listener`` with every event appended from now on (e.g. the dashboard)."""
        self._listeners.append(listener)

    def append(self, event: BaseEvent) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(event.model_dump_json() + "\n")
        for listener in self._listeners:
            listener(event)


def read_events(path: Path) -> list[Event]:
    """Every event in the log, in order (including rolled-back attempts)."""
    with path.open(encoding="utf-8") as fh:
        return [EventAdapter.validate_json(line) for line in fh if line.strip()]


def build_sqlite_index(jsonl_path: Path, sqlite_path: Path) -> None:
    """(Re)build ``events`` table: one row per event, full JSON in ``data``.

    For ad-hoc SQL over a run, e.g.
    ``SELECT agent, count(*) FROM events WHERE event_type='commit' GROUP BY agent``.
    """
    sqlite_path.unlink(missing_ok=True)
    conn = sqlite3.connect(sqlite_path)
    try:
        conn.execute(
            "CREATE TABLE events (event_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, "
            "timestamp TEXT NOT NULL, sprint INTEGER NOT NULL, phase TEXT NOT NULL, "
            "agent TEXT, data JSON NOT NULL)"
        )
        for col in ("event_type", "sprint", "agent"):
            conn.execute(f"CREATE INDEX idx_{col} ON events ({col})")
        conn.executemany(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                (
                    e.event_id,
                    e.event_type,
                    e.timestamp.isoformat(),
                    e.sprint,
                    e.phase,
                    e.agent,
                    e.model_dump_json(),
                )
                for e in read_events(jsonl_path)
            ),
        )
        conn.commit()
    finally:
        conn.close()
