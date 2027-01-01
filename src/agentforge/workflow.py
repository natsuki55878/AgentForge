"""A bounded Orchestrator -> Developer -> Reviewer -> QA model workflow."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol


class TextModel(Protocol):
    """Minimal interface required from a chat model client."""

    def complete(self, messages: list[dict[str, str]]) -> str: ...


class WorkflowError(RuntimeError):
    """Raised when a workflow agent returns invalid or unusable output."""


@dataclass(frozen=True, slots=True)
class WorkflowStep:
    role: str
    output: dict[str, Any]


@dataclass(frozen=True, slots=True)
class WorkflowRun:
    id: str
    task_id: str
    task: str
    status: str
    steps: tuple[WorkflowStep, ...]
    created_at: str

    @property
    def proposed_patch(self) -> str:
        for step in self.steps:
            if step.role == "developer":
                return str(step.output["patch"])
        return ""

    @property
    def reviewer_report(self) -> dict[str, Any]:
        for step in self.steps:
            if step.role == "reviewer":
                return step.output
        return {}

    @property
    def qa_report(self) -> dict[str, Any]:
        for step in self.steps:
            if step.role == "qa":
                return step.output
        return {}


_ROLE_PROMPTS = {
    "orchestrator": (
        "You are the Orchestrator in a software engineering team. Turn the user's task "
        "into a narrow implementation assignment and measurable acceptance criteria. "
        "Do not write code or claim tests were run. Return only a JSON object with "
        "string field 'assignment' and non-empty string-array field 'acceptance_criteria'."
    ),
    "developer": (
        "You are the Developer. Propose a focused code change for the assignment. Do not "
        "claim to have edited files or run code. Return only a JSON object with string "
        "fields 'summary' and 'patch', and a string-array field 'changed_files'. The patch "
        "must be a unified diff proposal or a clearly labelled illustrative code patch."
    ),
    "reviewer": (
        "You are the independent code Reviewer. Assess the proposed patch for correctness, "
        "edge cases, maintainability, scope, and evidence against every acceptance criterion. "
        "You cannot execute code or inspect files beyond the supplied context. Do not claim "
        "tests ran. Return only JSON with 'verdict' equal to 'pass' or 'needs_changes', "
        "non-empty string-array 'findings', and string-array 'required_changes' (empty if none). "
        "Use 'needs_changes' for any unresolved blocking issue or insufficient evidence."
    ),
    "qa": (
        "You are QA. Independently assess the proposed patch against every acceptance criterion "
        "and consider the Reviewer report. You cannot execute code in this workflow, so do not "
        "claim tests ran. Return only JSON with 'verdict' equal to 'pass' or 'needs_changes', "
        "a non-empty string-array 'findings', and a non-empty string-array 'criteria_results'. "
        "Do not mark the workflow acceptable if the Reviewer reports unresolved required changes. "
        "Be conservative when evidence is insufficient."
    ),
}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _json_object(raw: str, role: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        value = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise WorkflowError(f"{role} returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise WorkflowError(f"{role} must return a JSON object")
    return value


def _required_string(data: dict[str, Any], key: str, role: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise WorkflowError(f"{role} output requires a non-empty '{key}' string")
    return value.strip()


def _string_list(data: dict[str, Any], key: str, role: str) -> list[str]:
    value = data.get(key)
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(item, str) or not item.strip() for item in value)
    ):
        raise WorkflowError(f"{role} output requires a non-empty '{key}' string array")
    return [item.strip() for item in value]


class WorkflowRunner:
    """Run four model roles and persist history without executing patches."""

    def __init__(self, model: TextModel, database: str | Path = "agentforge.db") -> None:
        self.model = model
        self.database = ":memory:" if str(database) == ":memory:" else str(Path(database))
        if self.database != ":memory:":
            Path(self.database).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._history = sqlite3.connect(self.database)
        self._history.execute(
            """
            CREATE TABLE IF NOT EXISTS workflow_runs (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                task TEXT NOT NULL,
                status TEXT NOT NULL,
                steps_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self._history.commit()

    def _save(self, run: WorkflowRun) -> None:
        steps_json = json.dumps([asdict(step) for step in run.steps], sort_keys=True)
        with self._history:
            self._history.execute(
                """
                INSERT INTO workflow_runs (id, task_id, task, status, steps_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status = excluded.status,
                    steps_json = excluded.steps_json
                """,
                (run.id, run.task_id, run.task, run.status, steps_json, run.created_at),
            )

    def get_run(self, run_id: str) -> WorkflowRun:
        row = self._history.execute(
            "SELECT id, task_id, task, status, steps_json, created_at "
            "FROM workflow_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Workflow run not found: {run_id}")
        steps = tuple(WorkflowStep(**item) for item in json.loads(row[4]))
        return WorkflowRun(row[0], row[1], row[2], row[3], steps, row[5])

    def list_runs(self) -> list[WorkflowRun]:
        rows = self._history.execute("SELECT id FROM workflow_runs ORDER BY rowid").fetchall()
        return [self.get_run(row[0]) for row in rows]

    def _ask(self, role: str, task_context: str) -> dict[str, Any]:
        raw = self.model.complete(
            [
                {"role": "system", "content": _ROLE_PROMPTS[role]},
                {"role": "user", "content": task_context},
            ]
        )
        return _json_object(raw, role)

    def run(self, task: str) -> WorkflowRun:
        """Run four roles; return a proposal and review reports, never apply code."""
        if not isinstance(task, str) or not task.strip():
            raise ValueError("Workflow task must be a non-empty string")

        from agentforge.task_store import TaskStore

        with TaskStore(self.database) as tasks:
            record = tasks.create_task(task.strip(), "AgentForge three-role workflow")
            tasks.update_status(record.id, "in_progress")

        run = WorkflowRun(
            id=uuid.uuid4().hex,
            task_id=record.id,
            task=task.strip(),
            status="running",
            steps=(),
            created_at=_now(),
        )
        self._save(run)
        try:
            orchestrator = self._ask("orchestrator", run.task)
            assignment = _required_string(orchestrator, "assignment", "orchestrator")
            criteria = _string_list(orchestrator, "acceptance_criteria", "orchestrator")
            run = self._append(run, "orchestrator", orchestrator)

            developer_context = json.dumps(
                {"task": run.task, "assignment": assignment, "acceptance_criteria": criteria}
            )
            developer = self._ask("developer", developer_context)
            _required_string(developer, "summary", "developer")
            _required_string(developer, "patch", "developer")
            changed_files = developer.get("changed_files")
            if not isinstance(changed_files, list) or any(
                not isinstance(item, str) for item in changed_files
            ):
                raise WorkflowError("developer output requires a 'changed_files' string array")
            run = self._append(run, "developer", developer)

            review_context = json.dumps(
                {
                    "task": run.task,
                    "acceptance_criteria": criteria,
                    "proposed_patch": developer["patch"],
                    "developer_summary": developer["summary"],
                    "changed_files": changed_files,
                }
            )
            reviewer = self._ask("reviewer", review_context)
            reviewer_verdict = reviewer.get("verdict")
            if reviewer_verdict not in {"pass", "needs_changes"}:
                raise WorkflowError("reviewer verdict must be 'pass' or 'needs_changes'")
            _string_list(reviewer, "findings", "reviewer")
            required_changes = reviewer.get("required_changes")
            if not isinstance(required_changes, list) or any(
                not isinstance(item, str) or not item.strip() for item in required_changes
            ):
                raise WorkflowError("reviewer output requires a 'required_changes' string array")
            run = self._append(run, "reviewer", reviewer)

            qa_context = json.dumps(
                {
                    "task": run.task,
                    "acceptance_criteria": criteria,
                    "proposed_patch": developer["patch"],
                    "developer_summary": developer["summary"],
                    "changed_files": changed_files,
                    "reviewer_report": reviewer,
                }
            )
            qa = self._ask("qa", qa_context)
            verdict = qa.get("verdict")
            if verdict not in {"pass", "needs_changes"}:
                raise WorkflowError("qa verdict must be 'pass' or 'needs_changes'")
            _string_list(qa, "findings", "qa")
            _string_list(qa, "criteria_results", "qa")
            run = self._append(run, "qa", qa)
            accepted = verdict == "pass" and reviewer_verdict == "pass" and not required_changes
            run = WorkflowRun(
                run.id,
                run.task_id,
                run.task,
                "completed" if accepted else "needs_changes",
                run.steps,
                run.created_at,
            )
            with TaskStore(self.database) as tasks:
                tasks.update_status(run.task_id, "completed" if accepted else "failed")
            self._save(run)
            return run
        except Exception:
            failed = WorkflowRun(run.id, run.task_id, run.task, "failed", run.steps, run.created_at)
            with TaskStore(self.database) as tasks:
                tasks.update_status(run.task_id, "failed")
            self._save(failed)
            raise

    def _append(self, run: WorkflowRun, role: str, output: dict[str, Any]) -> WorkflowRun:
        updated = WorkflowRun(
            run.id,
            run.task_id,
            run.task,
            "running",
            (*run.steps, WorkflowStep(role, output)),
            run.created_at,
        )
        self._save(updated)
        return updated

    def close(self) -> None:
        self._history.close()

    def __enter__(self) -> WorkflowRunner:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
