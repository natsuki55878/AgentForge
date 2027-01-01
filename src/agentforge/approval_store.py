"""Persistent human approval requests for proposed actions."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

APPROVAL_STATUSES = frozenset({"pending", "approved", "rejected"})


class ApprovalError(RuntimeError):
    """Base class for approval workflow failures."""


class ApprovalNotFoundError(ApprovalError):
    """Raised when an approval request does not exist."""


class ApprovalDecisionError(ApprovalError):
    """Raised when a request cannot receive the requested decision."""


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    """An immutable proposal and its current human decision."""

    id: str
    action: str
    description: str
    payload_json: str
    status: str
    created_at: str
    decided_at: str | None
    decision_note: str | None

    @property
    def payload(self) -> dict[str, Any]:
        """Return a decoded copy of the recorded action payload."""
        return json.loads(self.payload_json)


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class ApprovalStore:
    """Persist approval requests; decisions are one-way and never execute actions."""

    def __init__(self, database: str | Path = "agentforge.db") -> None:
        self.database = (
            ":memory:" if str(database) == ":memory:" else str(Path(database).expanduser())
        )
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.database)
        self._connection.row_factory = sqlite3.Row
        self._initialize()

    def _initialize(self) -> None:
        with self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS approval_requests (
                    id TEXT PRIMARY KEY,
                    action TEXT NOT NULL CHECK (length(trim(action)) > 0),
                    description TEXT NOT NULL CHECK (length(trim(description)) > 0),
                    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
                    status TEXT NOT NULL CHECK (
                        status IN ('pending', 'approved', 'rejected')
                    ),
                    created_at TEXT NOT NULL,
                    decided_at TEXT,
                    decision_note TEXT,
                    CHECK (
                        (status = 'pending' AND decided_at IS NULL)
                        OR (status <> 'pending' AND decided_at IS NOT NULL)
                    )
                );
                """
            )

    @staticmethod
    def _from_row(row: sqlite3.Row) -> ApprovalRequest:
        return ApprovalRequest(
            id=row["id"],
            action=row["action"],
            description=row["description"],
            payload_json=row["payload_json"],
            status=row["status"],
            created_at=row["created_at"],
            decided_at=row["decided_at"],
            decision_note=row["decision_note"],
        )

    def create_request(
        self, action: str, description: str, payload: dict[str, Any] | None = None
    ) -> ApprovalRequest:
        """Record an exact proposal in the pending state."""
        if not isinstance(action, str) or not action.strip():
            raise ValueError("Action must be a non-empty string")
        if not isinstance(description, str) or not description.strip():
            raise ValueError("Description must be a non-empty string")
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            raise ValueError("Payload must be a JSON object")
        try:
            payload_json = json.dumps(
                payload, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("Payload must contain only valid JSON values") from exc

        request_id = uuid.uuid4().hex
        with self._connection:
            self._connection.execute(
                """
                INSERT INTO approval_requests
                    (id, action, description, payload_json, status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (request_id, action.strip(), description.strip(), payload_json, _timestamp()),
            )
        return self.get_request(request_id)

    def get_request(self, request_id: str) -> ApprovalRequest:
        """Retrieve one approval request by its unique ID."""
        row = self._connection.execute(
            "SELECT * FROM approval_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if row is None:
            raise ApprovalNotFoundError(f"Approval request not found: {request_id}")
        return self._from_row(row)

    def list_requests(self, status: str | None = None) -> list[ApprovalRequest]:
        """List requests in creation order, optionally filtered by status."""
        if status is not None and status not in APPROVAL_STATUSES:
            raise ValueError(f"Unsupported approval status: {status}")
        if status is None:
            rows = self._connection.execute(
                "SELECT * FROM approval_requests ORDER BY rowid"
            ).fetchall()
        else:
            rows = self._connection.execute(
                "SELECT * FROM approval_requests WHERE status = ? ORDER BY rowid",
                (status,),
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def _decide(
        self, request_id: str, status: str, note: str | None
    ) -> ApprovalRequest:
        if note is not None and not isinstance(note, str):
            raise ValueError("Decision note must be a string")
        request = self.get_request(request_id)
        if request.status != "pending":
            raise ApprovalDecisionError(
                f"Approval request {request_id} is already {request.status}"
            )
        decided_at = _timestamp()
        with self._connection:
            cursor = self._connection.execute(
                """
                UPDATE approval_requests
                SET status = ?, decided_at = ?, decision_note = ?
                WHERE id = ? AND status = 'pending'
                """,
                (status, decided_at, note, request_id),
            )
        if cursor.rowcount != 1:
            raise ApprovalDecisionError(f"Approval request {request_id} is no longer pending")
        return self.get_request(request_id)

    def approve(self, request_id: str, note: str | None = None) -> ApprovalRequest:
        """Approve a pending proposal. This records authorization only."""
        return self._decide(request_id, "approved", note)

    def reject(self, request_id: str, note: str | None = None) -> ApprovalRequest:
        """Reject a pending proposal."""
        return self._decide(request_id, "rejected", note)

    def is_approved(self, request_id: str) -> bool:
        """Return true only when this exact request has been approved."""
        return self.get_request(request_id).status == "approved"

    def require_approved(self, request_id: str) -> ApprovalRequest:
        """Return an approved request or raise rather than allowing it through."""
        request = self.get_request(request_id)
        if request.status != "approved":
            raise ApprovalDecisionError(
                f"Approval required for request {request_id}; current status: {request.status}"
            )
        return request

    def close(self) -> None:
        """Close the underlying database connection."""
        self._connection.close()

    def __enter__(self) -> ApprovalStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
