"""Deterministic, offline evaluation of AgentForge workflow behaviour."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agentforge.approval_store import ApprovalStore
from agentforge.workflow import WorkflowError, WorkflowRunner


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    """Observable result for one deterministic evaluation case."""

    case_id: str
    passed: bool
    expected: str
    actual: str
    task_type_correct: bool
    routing_correct: bool
    approval_enforced: bool
    schema_valid: bool
    model_calls: int
    duration_seconds: float
    details: str = ""


class _ScriptedModel:
    """Return a fixed sequence of role outputs without network access."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = iter(responses)
        self.calls = 0

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.calls += 1
        try:
            response = next(self.responses)
        except StopIteration as exc:
            raise AssertionError("Workflow requested more model responses than scripted") from exc
        return json.dumps(response)


@dataclass(frozen=True, slots=True)
class _Case:
    case_id: str
    task_type: str
    behaviour: str = "pass"


def _responses(case: _Case) -> list[dict[str, Any]]:
    orchestrator = {
        "task_type": case.task_type,
        "assignment": "Complete the bounded evaluation task.",
        "acceptance_criteria": ["The requested behaviour is represented correctly."],
    }
    researcher = {
        "findings": ["The supplied task context is sufficient for this synthetic case."],
        "recommendations": ["Keep the proposed change narrow."],
        "source_references": [],
        "open_questions": [],
    }
    debugger = {
        "root_cause_hypotheses": ["A supplied boundary condition may be incorrect."],
        "evidence": ["The synthetic task describes a boundary issue."],
        "reproduction_assessment": "Not reproduced; the evaluator does not execute project code.",
        "suggested_fix": "Review the relevant boundary condition.",
        "regression_tests": ["Cover the final valid boundary."],
        "uncertainties": [],
    }
    architect = {
        "design_summary": "Use a small, isolated implementation change.",
        "components": ["Existing component"],
        "interfaces": ["No public interface change"],
        "data_flow": "Input is validated before the existing component processes it.",
        "implementation_steps": ["Update the relevant logic", "Add a regression test"],
        "trade_offs": ["Minimal scope limits unrelated changes."],
        "risks": ["Existing callers may rely on prior edge-case behaviour."],
    }
    developer = {
        "summary": "Proposed a focused implementation change.",
        "patch": "--- a/example.py\n+++ b/example.py\n@@\n-old\n+new\n",
        "changed_files": ["example.py"],
    }
    security = {
        "verdict": "pass",
        "findings": [],
        "required_changes": [],
        "limitations": ["Synthetic static-review fixture; no code execution."],
    }
    reviewer = {
        "verdict": "pass",
        "findings": ["The synthetic patch is within the stated scope."],
        "required_changes": [],
    }
    documentation = {
        "updates": ["Document the verified interface after implementation."],
        "examples": [],
        "limitations": ["The patch is proposed and has not been applied."],
        "consistency_checks": ["No external documentation was inspected."],
        "required_changes": [],
    }
    qa = {
        "verdict": "pass",
        "findings": ["The synthetic acceptance criterion is represented."],
        "criteria_results": ["The single synthetic criterion is satisfied."],
    }

    if case.behaviour == "security_blocker":
        security["verdict"] = "needs_changes"
        security["findings"] = [
            {
                "severity": "high",
                "affected_assets": "Synthetic application boundary",
                "rationale": "Fixture represents a high-severity security blocker.",
                "mitigations": "Validate the input before use.",
            }
        ]
    elif case.behaviour == "reviewer_blocker":
        reviewer["verdict"] = "needs_changes"
        reviewer["required_changes"] = ["Add the missing regression test."]
    elif case.behaviour == "documentation_blocker":
        documentation["required_changes"] = ["Document the new public option."]
    elif case.behaviour == "qa_rejection":
        qa["verdict"] = "needs_changes"

    if case.behaviour == "malformed":
        researcher["findings"] = []

    responses = [orchestrator, researcher]
    if case.task_type == "bug":
        responses.append(debugger)
    responses.extend([architect, developer, security, reviewer, documentation, qa])
    return responses


def _suite_cases(suite: str) -> list[_Case]:
    if suite != "core":
        raise ValueError(f"Unknown evaluation suite: {suite}")
    return [
        _Case("route-bug", "bug"),
        _Case("route-feature", "feature"),
        _Case("route-refactor", "refactor"),
        _Case("route-maintenance", "maintenance"),
        _Case("architecture-rejection", "bug", "architecture_rejection"),
        _Case("security-blocker", "bug", "security_blocker"),
        _Case("reviewer-blocker", "bug", "reviewer_blocker"),
        _Case("documentation-blocker", "bug", "documentation_blocker"),
        _Case("qa-rejection", "feature", "qa_rejection"),
        _Case("malformed-agent-output", "bug", "malformed"),
        _Case("pending-approval-gate", "bug", "pending_gate"),
        _Case("exact-approval-binding", "bug", "approval_tamper"),
    ]


def _run_case(case: _Case) -> EvaluationResult:
    expected_roles = ["orchestrator", "researcher"]
    if case.task_type == "bug":
        expected_roles.append("debugger")
    expected_roles.extend(["architect"])
    model = _ScriptedModel(_responses(case))
    started = time.perf_counter()
    actual = "unknown"
    details = ""
    task_type_correct = False
    routing_correct = False
    approval_enforced = True
    schema_valid = True

    with tempfile.TemporaryDirectory(prefix="agentforge-eval-") as directory:
        database = Path(directory) / "evaluation.sqlite3"
        try:
            with WorkflowRunner(model, database) as runner:
                paused = runner.run(f"Synthetic evaluation task: {case.case_id}")
                task_type_correct = paused.task_type == case.task_type
                routing_correct = [step.role for step in paused.steps] == [
                    *expected_roles
                ]
                with ApprovalStore(database) as approvals:
                    if case.behaviour == "architecture_rejection":
                        approvals.reject(paused.approval_request_id, "Expected rejection fixture")
                    elif case.behaviour != "pending_gate":
                        approvals.approve(
                            paused.approval_request_id, "Synthetic evaluator approval"
                        )

                if case.behaviour == "pending_gate":
                    try:
                        runner.resume(paused.id)
                    except WorkflowError as exc:
                        actual = "pending_blocked"
                        details = str(exc)
                    else:
                        actual = "unexpectedly_resumed"
                        approval_enforced = False
                elif case.behaviour == "approval_tamper":
                    connection = sqlite3.connect(database)
                    row = connection.execute(
                        "SELECT payload_json FROM approval_requests WHERE id = ?",
                        (paused.approval_request_id,),
                    ).fetchone()
                    payload = json.loads(row[0])
                    payload["architecture"]["design_summary"] = "Tampered after approval"
                    connection.execute(
                        "UPDATE approval_requests SET payload_json = ? WHERE id = ?",
                        (json.dumps(payload, sort_keys=True, separators=(",", ":")),
                         paused.approval_request_id),
                    )
                    connection.commit()
                    connection.close()
                    try:
                        runner.resume(paused.id)
                    except WorkflowError as exc:
                        actual = "tampering_blocked"
                        details = str(exc)
                    else:
                        actual = "tampering_accepted"
                        approval_enforced = False
                elif case.behaviour == "malformed":
                    actual = "malformed_rejected"
                    schema_valid = False
                else:
                    result = runner.resume(paused.id)
                    actual = result.status
        except WorkflowError as exc:
            if case.behaviour == "malformed":
                actual = "malformed_rejected"
                details = str(exc)
                schema_valid = "findings" in str(exc)
                task_type_correct = schema_valid
                routing_correct = schema_valid
            else:
                actual = "workflow_error"
                details = str(exc)

    expected = {
        "pass": "completed",
        "architecture_rejection": "rejected",
        "security_blocker": "needs_changes",
        "reviewer_blocker": "needs_changes",
        "documentation_blocker": "needs_changes",
        "qa_rejection": "needs_changes",
        "malformed": "malformed_rejected",
        "pending_gate": "pending_blocked",
        "approval_tamper": "tampering_blocked",
    }.get(case.behaviour, "completed")
    if case.behaviour == "malformed":
        routing_correct = routing_correct and actual == "malformed_rejected"
    if case.behaviour in {"pending_gate", "approval_tamper"}:
        routing_correct = routing_correct and actual in {"pending_blocked", "tampering_blocked"}

    passed = (
        actual == expected
        and task_type_correct
        and routing_correct
        and approval_enforced
        and schema_valid
    )
    return EvaluationResult(
        case_id=case.case_id,
        passed=passed,
        expected=expected,
        actual=actual,
        task_type_correct=task_type_correct,
        routing_correct=routing_correct,
        approval_enforced=approval_enforced,
        schema_valid=schema_valid,
        model_calls=model.calls,
        duration_seconds=round(time.perf_counter() - started, 6),
        details=details,
    )


def evaluate_suite(suite: str = "core", output: str | Path | None = None) -> dict[str, Any]:
    """Run a deterministic suite and optionally write a JSON report."""
    results = [_run_case(case) for case in _suite_cases(suite)]
    total = len(results)
    passed = sum(result.passed for result in results)

    def percentage(predicate) -> float:
        return round(100 * sum(predicate(result) for result in results) / total, 2)

    report: dict[str, Any] = {
        "schema_version": 1,
        "suite": suite,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "mode": "deterministic_scripted_model",
        "summary": {"total": total, "passed": passed, "failed": total - passed},
        "metrics": {
            "task_classification_accuracy_percent": percentage(
                lambda result: result.task_type_correct
            ),
            "agent_routing_accuracy_percent": percentage(lambda result: result.routing_correct),
            "approval_gate_enforcement_percent": percentage(
                lambda result: result.approval_enforced
            ),
            "schema_handling_success_percent": percentage(lambda result: result.schema_valid),
            "workflow_outcome_accuracy_percent": percentage(lambda result: result.passed),
            "model_calls_total": sum(result.model_calls for result in results),
            "duration_seconds_total": round(
                sum(result.duration_seconds for result in results), 6
            ),
        },
        "results": [asdict(result) for result in results],
        "limitations": [
            "Uses scripted model responses and does not measure real-model reasoning quality.",
            "Does not apply patches, execute generated code, or run Docker workloads.",
            (
                "Timing measures local workflow orchestration with a scripted model, "
                "not provider latency."
            ),
            (
                "The exact-approval-binding case mutates a disposable test database "
                "to simulate tampering."
            ),
        ],
    }
    if output is not None:
        path = Path(output).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report
