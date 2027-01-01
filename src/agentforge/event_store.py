"""Persistent, secret-safe workflow event history."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class WorkflowEvent:
    id: str
    workflow_run_id: str
    event_type: str
    stage: str
    status: str
    occurred_at: str
    metadata: dict[str, Any]


class EventStore:
    """Append-only event history containing metadata, never prompt or credential data."""

    def __init__(self, database: str | Path = "agentforge.db") -> None:
        self.database = (
            ":memory:" if str(database) == ":memory:" else str(Path(database).expanduser())
        )
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.database)
        self._connection.row_factory = sqlite3.Row
        with self._connection:
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_events (
                    id TEXT PRIMARY KEY,
                    workflow_run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    metadata_json TEXT NOT NULL CHECK (json_valid(metadata_json))
                )
                """
            )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_workflow_events_run "
                "ON workflow_events(workflow_run_id)"
            )

    def record(
        self,
        workflow_run_id: str,
        event_type: str,
        stage: str,
        status: str,
        metadata: dict[str, Any] | None = None,
    ) -> WorkflowEvent:
        """Append a safe event. Metadata is limited to JSON-compatible operational facts."""
        if not all(
            isinstance(value, str) and value.strip()
            for value in (workflow_run_id, event_type, stage, status)
        ):
            raise ValueError("Event identifiers, type, stage, and status must be non-empty strings")
        safe_metadata = metadata or {}
        if not isinstance(safe_metadata, dict):
            raise ValueError("Event metadata must be a JSON object")
        forbidden = {"api_key", "authorization", "token", "secret", "prompt", "content"}
        if any(str(key).lower() in forbidden for key in safe_metadata):
            raise ValueError("Event metadata cannot contain credentials or prompt content")
        metadata_json = json.dumps(
            safe_metadata, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        event = WorkflowEvent(
            uuid.uuid4().hex,
            workflow_run_id,
            event_type,
            stage,
            status,
            datetime.now(UTC).isoformat(timespec="seconds"),
            safe_metadata,
        )
        with self._connection:
            self._connection.execute(
                """
                INSERT INTO workflow_events
                    (id, workflow_run_id, event_type, stage, status, occurred_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.id,
                    event.workflow_run_id,
                    event.event_type,
                    event.stage,
                    event.status,
                    event.occurred_at,
                    metadata_json,
                ),
            )
        return event

    def list_events(self, workflow_run_id: str) -> list[WorkflowEvent]:
        rows = self._connection.execute(
            "SELECT * FROM workflow_events WHERE workflow_run_id = ? ORDER BY rowid",
            (workflow_run_id,),
        ).fetchall()
        return [
            WorkflowEvent(
                row["id"],
                row["workflow_run_id"],
                row["event_type"],
                row["stage"],
                row["status"],
                row["occurred_at"],
                json.loads(row["metadata_json"]),
            )
            for row in rows
        ]

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> EventStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
