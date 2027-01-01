"""A human-gated workflow with conditional debugging and architecture approval."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from agentforge.approval_store import ApprovalStore
from agentforge.event_store import EventStore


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
    def researcher_report(self) -> dict[str, Any]:
        for step in self.steps:
            if step.role == "researcher":
                return step.output
        return {}

    @property
    def debugger_report(self) -> dict[str, Any]:
        for step in self.steps:
            if step.role == "debugger":
                return step.output
        return {}

    @property
    def task_type(self) -> str:
        for step in self.steps:
            if step.role == "orchestrator":
                return str(step.output.get("task_type", "unknown"))
        return "unknown"

    @property
    def architecture(self) -> dict[str, Any]:
        for step in self.steps:
            if step.role == "architect":
                return step.output
        return {}

    @property
    def approval_request_id(self) -> str:
        return str(self.architecture.get("approval_request_id", ""))

    @property
    def security_report(self) -> dict[str, Any]:
        for step in self.steps:
            if step.role == "security":
                return step.output
        return {}

    @property
    def reviewer_report(self) -> dict[str, Any]:
        for step in self.steps:
            if step.role == "reviewer":
                return step.output
        return {}

    @property
    def documentation_report(self) -> dict[str, Any]:
        for step in self.steps:
            if step.role == "documentation":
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
        "Classify it with 'task_type' equal to 'bug', 'feature', 'refactor', or "
        "'maintenance'. Do not write code or claim tests were run. Return only a JSON "
        "object with string field 'assignment', non-empty string-array "
        "'acceptance_criteria', and the required 'task_type'."
    ),
    "debugger": (
        "You are the Debugger. Analyze only the supplied task, project context, source "
        "snippets, and sanitized logs. Do not claim to execute code or reproduce behaviour. "
        "Distinguish evidence from hypotheses. Return only JSON with non-empty string-array "
        "'root_cause_hypotheses', non-empty string-array 'evidence', non-empty string "
        "'reproduction_assessment', non-empty string 'suggested_fix', non-empty string-array "
        "'regression_tests', and string-array 'uncertainties' (which may be empty)."
    ),
    "researcher": (
        "You are the Researcher. Gather task-relevant technical information from supplied "
        "project context only. Do not claim to browse or verify external sources unless they "
        "are supplied. Separate evidence from assumptions and never invent citations. Return "
        "only JSON with non-empty string-array 'findings' and 'recommendations', plus string "
        "arrays 'source_references' and 'open_questions' (these may be empty)."
    ),
    "architect": (
        "You are the Architect. Use the Orchestrator assignment, acceptance criteria, Researcher "
        "report, and any supplied Debugger report to create a concrete, maintainable technical "
        "design. Address relevant findings and uncertainties. Do not implement code, invent "
        "repository facts, or claim "
        "tests ran. Return only JSON with non-empty string 'design_summary', "
        "non-empty string arrays 'components', 'interfaces', 'implementation_steps', 'trade_offs', "
        "and 'risks', plus a non-empty string 'data_flow'. Be explicit about assumptions."
    ),
    "developer": (
        "You are the Developer. Propose a focused code change for the assignment. Do not "
        "claim to have edited files or run code. Return only a JSON object with string "
        "fields 'summary' and 'patch', and a string-array field 'changed_files'. The patch "
        "must be a unified diff proposal or a clearly labelled illustrative code patch."
    ),
    "security": (
        "You are the Security reviewer. Perform a bounded static review of the supplied "
        "proposed patch, approved architecture, changed files, and task context. Do not "
        "execute code, exploit systems, or claim runtime verification. Return only JSON "
        "with 'verdict' equal to 'pass' or 'needs_changes', 'findings' as an array of "
        "objects each containing 'severity' (critical, high, medium, low), 'affected_assets', "
        "'rationale', and 'mitigations' as non-empty strings, 'required_changes' as a string "
        "array, and 'limitations' as a string array. Empty findings and required_changes are "
        "allowed. State review limitations and do not declare the whole system secure."
    ),
    "reviewer": (
        "You are the independent code Reviewer. Assess the proposed patch for correctness, "
        "edge cases, maintainability, scope, and evidence against every acceptance criterion. "
        "You cannot execute code or inspect files beyond the supplied context. Do not claim "
        "tests ran. Return only JSON with 'verdict' equal to 'pass' or 'needs_changes', "
        "non-empty string-array 'findings', and string-array 'required_changes' (empty if none). "
        "Use 'needs_changes' for any unresolved blocking issue or insufficient evidence."
    ),
    "documentation": (
        "You are the Documentation agent. Propose documentation updates using only the supplied "
        "task, approved architecture, proposed patch, Security and Reviewer reports, acceptance "
        "criteria, and supplied documentation/source context. Do not invent implemented features, "
        "claim examples were executed, edit files, or infer facts not supported by the evidence. "
        "Identify inconsistencies and uncertainties. Return only JSON with string arrays "
        "'updates', 'examples', 'limitations', 'consistency_checks', and 'required_changes'. "
        "All arrays may be empty. Required changes are unresolved documentation blockers."
    ),
    "qa": (
        "You are QA. Independently assess the proposed patch against every acceptance criterion "
        "and consider both Security and Reviewer reports. You cannot execute code in this "
        "workflow, so do not claim tests ran. Return only JSON with 'verdict' equal to "
        "'pass' or 'needs_changes', "
        "a non-empty string-array 'findings', and a non-empty string-array 'criteria_results'. "
        "Do not mark the workflow acceptable if Security reports critical/high findings or "
        "unresolved required changes, if the Reviewer reports unresolved required changes, "
        "or if Documentation reports unresolved required changes. "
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
    """Run conditional debugging and a human-gated software workflow."""

    def __init__(self, model: TextModel, database: str | Path = "agentforge.db") -> None:
        self.model = model
        self.database = ":memory:" if str(database) == ":memory:" else str(Path(database))
        if self.database != ":memory:":
            Path(self.database).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._history = sqlite3.connect(self.database)
        self._events = EventStore(self.database)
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
        """Research and prepare an architecture proposal, then pause for human approval."""
        if not isinstance(task, str) or not task.strip():
            raise ValueError("Workflow task must be a non-empty string")

        from agentforge.task_store import TaskStore

        with TaskStore(self.database) as tasks:
            record = tasks.create_task(task.strip(), "AgentForge architecture-gated workflow")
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
        self._events.record(run.id, "run_started", "workflow", "running")
        try:
            orchestrator = self._ask("orchestrator", run.task)
            assignment = _required_string(orchestrator, "assignment", "orchestrator")
            criteria = _string_list(orchestrator, "acceptance_criteria", "orchestrator")
            task_type = _required_string(orchestrator, "task_type", "orchestrator")
            if task_type not in {"bug", "feature", "refactor", "maintenance"}:
                raise WorkflowError(
                    "orchestrator task_type must be bug, feature, refactor, or maintenance"
                )
            run = self._append(run, "orchestrator", orchestrator)

            researcher_context = json.dumps(
                {
                    "task": run.task,
                    "assignment": assignment,
                    "acceptance_criteria": criteria,
                }
            )
            research = self._ask("researcher", researcher_context)
            self._validate_research(research)
            run = self._append(run, "researcher", research)

            debugger_report = {}
            if task_type == "bug":
                debugger_context = json.dumps(
                    {
                        "task": run.task,
                        "assignment": assignment,
                        "acceptance_criteria": criteria,
                        "researcher_report": research,
                    }
                )
                debugger_report = self._ask("debugger", debugger_context)
                self._validate_debugger(debugger_report)
                run = self._append(run, "debugger", debugger_report)

            architect_context = json.dumps(
                {
                    "task": run.task,
                    "assignment": assignment,
                    "acceptance_criteria": criteria,
                    "researcher_report": research,
                    "debugger_report": debugger_report,
                }
            )
            architecture = self._ask("architect", architect_context)
            self._validate_architecture(architecture)
            with ApprovalStore(self.database) as approvals:
                request = approvals.create_request(
                    "approve_architecture",
                    f"Approve architecture for workflow {run.id}",
                    {
                        "workflow_run_id": run.id,
                        "task_id": run.task_id,
                        "architecture": architecture,
                    },
                )
            architecture["approval_request_id"] = request.id
            run = self._append(run, "architect", architecture)
            run = WorkflowRun(
                run.id,
                run.task_id,
                run.task,
                "awaiting_approval",
                run.steps,
                run.created_at,
            )
            with TaskStore(self.database) as tasks:
                tasks.update_status(run.task_id, "blocked")
            self._save(run)
            self._events.record(run.id, "approval_required", "architect", "awaiting_approval")
            return run
        except Exception as exc:
            failed = WorkflowRun(run.id, run.task_id, run.task, "failed", run.steps, run.created_at)
            with TaskStore(self.database) as tasks:
                tasks.update_status(run.task_id, "failed")
            self._save(failed)
            self._events.record(
                run.id,
                "stage_failed",
                "workflow",
                "failed",
                {"error_type": type(exc).__name__},
            )
            raise

    @staticmethod
    def _validate_research(research: dict[str, Any]) -> None:
        _string_list(research, "findings", "researcher")
        _string_list(research, "recommendations", "researcher")
        for field in ("source_references", "open_questions"):
            value = research.get(field)
            if not isinstance(value, list) or any(
                not isinstance(item, str) or not item.strip() for item in value
            ):
                raise WorkflowError(f"researcher output requires a '{field}' string array")

    @staticmethod
    def _validate_debugger(report: dict[str, Any]) -> None:
        _string_list(report, "root_cause_hypotheses", "debugger")
        _string_list(report, "evidence", "debugger")
        _required_string(report, "reproduction_assessment", "debugger")
        _required_string(report, "suggested_fix", "debugger")
        _string_list(report, "regression_tests", "debugger")
        uncertainties = report.get("uncertainties")
        if not isinstance(uncertainties, list) or any(
            not isinstance(item, str) or not item.strip() for item in uncertainties
        ):
            raise WorkflowError("debugger output requires an 'uncertainties' string array")

    @staticmethod
    def _validate_security(report: dict[str, Any]) -> None:
        verdict = report.get("verdict")
        if verdict not in {"pass", "needs_changes"}:
            raise WorkflowError("security verdict must be 'pass' or 'needs_changes'")
        findings = report.get("findings")
        if not isinstance(findings, list):
            raise WorkflowError("security output requires a 'findings' array")
        allowed_severity = {"critical", "high", "medium", "low"}
        for finding in findings:
            if not isinstance(finding, dict):
                raise WorkflowError("security findings must be objects")
            severity = finding.get("severity")
            if not isinstance(severity, str) or severity not in allowed_severity:
                raise WorkflowError(
                    "security finding severity must be critical, high, medium, or low"
                )
            for field in ("affected_assets", "rationale", "mitigations"):
                _required_string(finding, field, "security")
        for field in ("required_changes", "limitations"):
            value = report.get(field)
            if not isinstance(value, list) or any(
                not isinstance(item, str) or not item.strip() for item in value
            ):
                raise WorkflowError(f"security output requires a '{field}' string array")

    @staticmethod
    def _validate_documentation(report: dict[str, Any]) -> None:
        fields = ("updates", "examples", "limitations", "consistency_checks", "required_changes")
        for field in fields:
            value = report.get(field)
            if not isinstance(value, list) or any(
                not isinstance(item, str) or not item.strip() for item in value
            ):
                raise WorkflowError(f"documentation output requires a '{field}' string array")

    @staticmethod
    def _validate_architecture(architecture: dict[str, Any]) -> None:
        _required_string(architecture, "design_summary", "architect")
        _required_string(architecture, "data_flow", "architect")
        for field in ("components", "interfaces", "implementation_steps", "trade_offs", "risks"):
            _string_list(architecture, field, "architect")

    def resume(self, run_id: str) -> WorkflowRun:
        """Continue a paused run only after its exact architecture request is approved."""
        from agentforge.task_store import TaskStore

        run = self.get_run(run_id)
        if run.status != "awaiting_approval":
            raise WorkflowError(f"Workflow {run_id} cannot be resumed from status {run.status}")
        approval_id = run.approval_request_id
        if not approval_id:
            raise WorkflowError("Workflow is missing its architecture approval request")

        with ApprovalStore(self.database) as approvals:
            request = approvals.get_request(approval_id)
            expected_architecture = {
                key: value
                for key, value in run.architecture.items()
                if key != "approval_request_id"
            }
            if (
                request.action != "approve_architecture"
                or request.payload.get("workflow_run_id") != run.id
                or request.payload.get("task_id") != run.task_id
                or request.payload.get("architecture") != expected_architecture
            ):
                raise WorkflowError("Architecture approval does not match this workflow proposal")
            if request.status == "pending":
                raise WorkflowError(f"Architecture approval is still pending: {approval_id}")
            if request.status == "rejected":
                rejected = WorkflowRun(
                    run.id, run.task_id, run.task, "rejected", run.steps, run.created_at
                )
                with TaskStore(self.database) as tasks:
                    tasks.update_status(run.task_id, "failed")
                self._save(rejected)
                return rejected
            approvals.require_approved(approval_id)

        orchestrator = next((step.output for step in run.steps if step.role == "orchestrator"), {})
        assignment = _required_string(orchestrator, "assignment", "orchestrator")
        criteria = _string_list(orchestrator, "acceptance_criteria", "orchestrator")
        with TaskStore(self.database) as tasks:
            tasks.update_status(run.task_id, "in_progress")
        running = WorkflowRun(run.id, run.task_id, run.task, "running", run.steps, run.created_at)
        self._save(running)
        self._events.record(run.id, "workflow_resumed", "workflow", "running")
        try:
            return self._run_downstream(running, assignment, criteria)
        except Exception as exc:
            failed = WorkflowRun(
                running.id,
                running.task_id,
                running.task,
                "failed",
                self.get_run(running.id).steps,
                running.created_at,
            )
            with TaskStore(self.database) as tasks:
                tasks.update_status(run.task_id, "failed")
            self._save(failed)
            self._events.record(
                run.id,
                "stage_failed",
                "workflow",
                "failed",
                {"error_type": type(exc).__name__},
            )
            raise

    def recover(self, run_id: str) -> WorkflowRun:
        """Recover an interrupted downstream run after its architecture was approved.

        Call only after confirming no other process is currently running this workflow.
        """
        run = self.get_run(run_id)
        if run.status not in {"failed", "running"}:
            raise WorkflowError(f"Workflow {run_id} cannot be recovered from status {run.status}")
        if not run.architecture or not run.approval_request_id:
            raise WorkflowError(
                "This run has no persisted architecture approval checkpoint; "
                "restart it with workflow run"
            )
        with self._history:
            cursor = self._history.execute(
                "UPDATE workflow_runs SET status = 'awaiting_approval' WHERE id = ? AND status = ?",
                (run_id, run.status),
            )
        if cursor.rowcount != 1:
            raise WorkflowError("Workflow recovery was claimed by another process")
        self._events.record(run.id, "recovery_started", "workflow", "awaiting_approval")
        return self.resume(run_id)

    def list_events(self, run_id: str):
        """Return persisted operational events for a workflow run."""
        self.get_run(run_id)
        return self._events.list_events(run_id)

    def _run_downstream(
        self, run: WorkflowRun, assignment: str, criteria: list[str]
    ) -> WorkflowRun:
        from agentforge.task_store import TaskStore

        architecture = run.architecture
        developer_context = json.dumps(
            {
                "task": run.task,
                "assignment": assignment,
                "acceptance_criteria": criteria,
                "approved_architecture": architecture,
            }
        )
        developer = next((step.output for step in run.steps if step.role == "developer"), None)
        if developer is None:
            developer = self._ask("developer", developer_context)
            _required_string(developer, "summary", "developer")
            _required_string(developer, "patch", "developer")
            changed_files = developer.get("changed_files")
            if not isinstance(changed_files, list) or any(
                not isinstance(item, str) for item in changed_files
            ):
                raise WorkflowError("developer output requires a 'changed_files' string array")
            run = self._append(run, "developer", developer)
        changed_files = developer["changed_files"]

        security_context = json.dumps(
            {
                "task": run.task,
                "acceptance_criteria": criteria,
                "approved_architecture": architecture,
                "proposed_patch": developer["patch"],
                "developer_summary": developer["summary"],
                "changed_files": changed_files,
                "researcher_report": run.researcher_report,
                "debugger_report": run.debugger_report,
            }
        )
        security = next((step.output for step in run.steps if step.role == "security"), None)
        if security is None:
            security = self._ask("security", security_context)
            self._validate_security(security)
            run = self._append(run, "security", security)

        review_context = json.dumps(
            {
                "task": run.task,
                "acceptance_criteria": criteria,
                "approved_architecture": architecture,
                "proposed_patch": developer["patch"],
                "developer_summary": developer["summary"],
                "changed_files": changed_files,
                "security_report": security,
            }
        )
        reviewer = next((step.output for step in run.steps if step.role == "reviewer"), None)
        if reviewer is None:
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
        reviewer_verdict = reviewer["verdict"]
        required_changes = reviewer["required_changes"]

        documentation_context = json.dumps(
            {
                "task": run.task,
                "assignment": assignment,
                "acceptance_criteria": criteria,
                "approved_architecture": architecture,
                "proposed_patch": developer["patch"],
                "developer_summary": developer["summary"],
                "changed_files": changed_files,
                "security_report": security,
                "reviewer_report": reviewer,
                "researcher_report": run.researcher_report,
                "debugger_report": run.debugger_report,
                "supplied_context_boundary": (
                    "Only supplied payload facts are evidence; no repository files or "
                    "external sources were independently inspected."
                ),
            }
        )
        documentation = next(
            (step.output for step in run.steps if step.role == "documentation"), None
        )
        if documentation is None:
            documentation = self._ask("documentation", documentation_context)
            self._validate_documentation(documentation)
            run = self._append(run, "documentation", documentation)

        qa_context = json.dumps(
            {
                "task": run.task,
                "acceptance_criteria": criteria,
                "approved_architecture": architecture,
                "proposed_patch": developer["patch"],
                "developer_summary": developer["summary"],
                "changed_files": changed_files,
                "security_report": security,
                "reviewer_report": reviewer,
                "documentation_report": documentation,
            }
        )
        qa = next((step.output for step in run.steps if step.role == "qa"), None)
        if qa is None:
            qa = self._ask("qa", qa_context)
            verdict = qa.get("verdict")
            if verdict not in {"pass", "needs_changes"}:
                raise WorkflowError("qa verdict must be 'pass' or 'needs_changes'")
            _string_list(qa, "findings", "qa")
            _string_list(qa, "criteria_results", "qa")
            run = self._append(run, "qa", qa)
        verdict = qa["verdict"]
        blocking_security = any(
            finding["severity"] in {"critical", "high"} for finding in security["findings"]
        )
        accepted = (
            verdict == "pass"
            and reviewer_verdict == "pass"
            and security["verdict"] == "pass"
            and not required_changes
            and not security["required_changes"]
            and not documentation["required_changes"]
            and not blocking_security
        )
        completed = WorkflowRun(
            run.id,
            run.task_id,
            run.task,
            "completed" if accepted else "needs_changes",
            run.steps,
            run.created_at,
        )
        with TaskStore(self.database) as tasks:
            tasks.update_status(run.task_id, "completed" if accepted else "failed")
        self._save(completed)
        return completed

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
        self._events.record(
            run.id,
            "stage_completed",
            role,
            "completed",
            {"step_count": len(updated.steps)},
        )
        return updated

    def close(self) -> None:
        self._events.close()
        self._history.close()

    def __enter__(self) -> WorkflowRunner:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
