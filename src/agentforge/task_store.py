"""SQLite-backed task state and dependency management."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

TASK_STATUSES = frozenset({"pending", "in_progress", "completed", "blocked", "failed"})


class TaskStoreError(RuntimeError):
    """Base class for task-store failures."""


class TaskNotFoundError(TaskStoreError):
    """Raised when a requested task does not exist."""


class DependencyError(TaskStoreError):
    """Raised when a task dependency is invalid."""


@dataclass(frozen=True, slots=True)
class Task:
    """A task record with its direct dependency IDs."""

    id: str
    title: str
    description: str
    status: str
    created_at: str
    updated_at: str
    dependencies: tuple[str, ...] = ()


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class TaskStore:
    """Persist tasks and their dependency graph in a SQLite database."""

    def __init__(self, database: str | Path = "agentforge.db") -> None:
        self.database = (
            ":memory:" if str(database) == ":memory:" else str(Path(database).expanduser())
        )
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.database)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._initialize()

    def _initialize(self) -> None:
        with self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL CHECK (
                        status IN ('pending', 'in_progress', 'completed', 'blocked', 'failed')
                    ),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_dependencies (
                    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    dependency_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    PRIMARY KEY (task_id, dependency_id),
                    CHECK (task_id <> dependency_id)
                );
                CREATE INDEX IF NOT EXISTS idx_task_dependencies_dependency
                    ON task_dependencies(dependency_id);
                """
            )

    def create_task(self, title: str, description: str = "") -> Task:
        """Create and return a pending task."""
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Task title must be a non-empty string")
        if not isinstance(description, str):
            raise ValueError("Task description must be a string")
        task_id = uuid.uuid4().hex
        now = _timestamp()
        with self._connection:
            self._connection.execute(
                """
                INSERT INTO tasks (id, title, description, status, created_at, updated_at)
                VALUES (?, ?, ?, 'pending', ?, ?)
                """,
                (task_id, title.strip(), description, now, now),
            )
        return self.get_task(task_id)

    def get_task(self, task_id: str) -> Task:
        """Return one task, including its direct dependencies."""
        row = self._connection.execute(
            "SELECT * FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if row is None:
            raise TaskNotFoundError(f"Task not found: {task_id}")
        dependencies = self._connection.execute(
            "SELECT dependency_id FROM task_dependencies WHERE task_id = ? "
            "ORDER BY dependency_id",
            (task_id,),
        ).fetchall()
        return Task(
            id=row["id"],
            title=row["title"],
            description=row["description"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            dependencies=tuple(item["dependency_id"] for item in dependencies),
        )

    def list_tasks(self) -> list[Task]:
        """Return all tasks in creation order."""
        rows = self._connection.execute(
            "SELECT id FROM tasks ORDER BY created_at, id"
        ).fetchall()
        return [self.get_task(row["id"]) for row in rows]

    def update_status(self, task_id: str, status: str) -> Task:
        """Update a task status after validating the requested value."""
        if not isinstance(status, str) or status not in TASK_STATUSES:
            raise ValueError(f"Unsupported task status: {status}")
        self.get_task(task_id)
        with self._connection:
            self._connection.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                (status, _timestamp(), task_id),
            )
        return self.get_task(task_id)

    def add_dependency(self, task_id: str, dependency_id: str) -> Task:
        """Make task_id depend on dependency_id, rejecting cycles."""
        if task_id == dependency_id:
            raise DependencyError("A task cannot depend on itself")
        self.get_task(task_id)
        self.get_task(dependency_id)
        cycle = self._connection.execute(
            """
            WITH RECURSIVE ancestors(task_id) AS (
                SELECT dependency_id FROM task_dependencies WHERE task_id = ?
                UNION
                SELECT td.dependency_id
                FROM task_dependencies AS td
                JOIN ancestors AS a ON td.task_id = a.task_id
            )
            SELECT 1 FROM ancestors WHERE task_id = ? LIMIT 1
            """,
            (dependency_id, task_id),
        ).fetchone()
        if cycle is not None:
            raise DependencyError("Dependency would create a cycle")
        try:
            with self._connection:
                self._connection.execute(
                    "INSERT INTO task_dependencies (task_id, dependency_id) VALUES (?, ?)",
                    (task_id, dependency_id),
                )
        except sqlite3.IntegrityError as exc:
            raise DependencyError("Dependency already exists or is invalid") from exc
        return self.get_task(task_id)

    def ready_tasks(self) -> list[Task]:
        """Return pending tasks whose direct dependencies are all completed."""
        rows = self._connection.execute(
            """
            SELECT t.id
            FROM tasks AS t
            WHERE t.status = 'pending'
              AND NOT EXISTS (
                  SELECT 1
                  FROM task_dependencies AS td
                  JOIN tasks AS dependency ON dependency.id = td.dependency_id
                  WHERE td.task_id = t.id AND dependency.status <> 'completed'
              )
            ORDER BY t.created_at, t.id
            """
        ).fetchall()
        return [self.get_task(row["id"]) for row in rows]

    def close(self) -> None:
        """Close the underlying database connection."""
        self._connection.close()

    def __enter__(self) -> TaskStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
