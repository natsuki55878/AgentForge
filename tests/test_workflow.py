"""Tests for the Orchestrator -> Developer -> Reviewer -> QA workflow."""

from __future__ import annotations

import json

import pytest

from agentforge.task_store import TaskStore
from agentforge.workflow import WorkflowError, WorkflowRunner


class FakeModel:
    def __init__(self, responses: list[dict]) -> None:
        self.responses = iter(responses)
        self.calls: list[list[dict[str, str]]] = []

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.calls.append(messages)
        return json.dumps(next(self.responses))


def successful_responses() -> list[dict]:
    return [
        {
            "assignment": "Fix the off-by-one boundary in the loop.",
            "acceptance_criteria": [
                "The final valid item is processed.",
                "No out-of-range index is accessed.",
            ],
        },
        {
            "summary": "Corrected the loop boundary.",
            "patch": (
                "--- a/example.py\\n+++ b/example.py\\n@@\\n"
                "- for i in range(len(items) - 1):\\n"
                "+ for i in range(len(items)):"
            ),
            "changed_files": ["example.py"],
        },
        {
            "verdict": "pass",
            "findings": ["The diff is focused and addresses the boundary condition."],
            "required_changes": [],
        },
        {
            "verdict": "pass",
            "findings": ["The proposed boundary includes the final item."],
            "criteria_results": [
                "Criterion 1: satisfied by the updated range.",
                "Criterion 2: indexing remains within valid bounds.",
            ],
        },
    ]


def test_three_role_workflow_produces_patch_and_qa_report(tmp_path) -> None:
    database = tmp_path / "agentforge.db"
    model = FakeModel(successful_responses())

    with WorkflowRunner(model, database) as runner:
        result = runner.run("Fix the off-by-one bug in example.py.")
        recovered = runner.get_run(result.id)

    assert [step.role for step in result.steps] == ["orchestrator", "developer", "reviewer", "qa"]
    assert result.status == "completed"
    assert "range(len(items))" in result.proposed_patch
    assert recovered.qa_report["verdict"] == "pass"
    assert len(model.calls) == 4
    assert "Do not write code or claim tests were run" in model.calls[0][0]["content"]
    assert "independent code Reviewer" in model.calls[2][0]["content"]
    assert "cannot execute code" in model.calls[3][0]["content"]
    assert "reviewer_report" in model.calls[3][1]["content"]

    with TaskStore(database) as tasks:
        assert tasks.get_task(result.task_id).status == "completed"


def test_qa_needs_changes_marks_task_failed(tmp_path) -> None:
    responses = successful_responses()
    responses[3] = {
        "verdict": "needs_changes",
        "findings": ["The patch does not demonstrate regression coverage."],
        "criteria_results": ["Criterion 1: unclear.", "Criterion 2: not demonstrated."],
    }
    with WorkflowRunner(FakeModel(responses), tmp_path / "agentforge.db") as runner:
        result = runner.run("Fix a boundary bug.")

    assert result.status == "needs_changes"
    with TaskStore(tmp_path / "agentforge.db") as tasks:
        assert tasks.get_task(result.task_id).status == "failed"


def test_invalid_agent_output_fails_and_records_partial_history(tmp_path) -> None:
    model = FakeModel(
        [
            {"assignment": "Do work", "acceptance_criteria": ["Works"]},
            {"summary": "No patch", "patch": "", "changed_files": []},
        ]
    )
    with WorkflowRunner(model, tmp_path / "agentforge.db") as runner:
        with pytest.raises(WorkflowError, match="patch"):
            runner.run("Fix the sample bug.")
        runs = runner.list_runs()

    assert len(runs) == 1
    assert runs[0].status == "failed"
    assert [step.role for step in runs[0].steps] == ["orchestrator"]


def test_model_invalid_json_is_reported(tmp_path) -> None:
    class InvalidModel:
        def complete(self, messages: list[dict[str, str]]) -> str:
            return "not json"

    with WorkflowRunner(InvalidModel(), tmp_path / "agentforge.db") as runner:
        with pytest.raises(WorkflowError, match="invalid JSON"):
            runner.run("Fix something.")


def test_empty_task_is_rejected(tmp_path) -> None:
    with WorkflowRunner(FakeModel([]), tmp_path / "agentforge.db") as runner:
        with pytest.raises(ValueError, match="non-empty"):
            runner.run(" ")


def test_reviewer_blocking_finding_prevents_overall_pass(tmp_path) -> None:
    responses = successful_responses()
    responses[2] = {
        "verdict": "needs_changes",
        "findings": ["The patch does not handle an empty collection safely."],
        "required_changes": ["Add an empty-collection regression case."],
    }
    # QA cannot override an unresolved Reviewer requirement.
    responses[3] = {
        "verdict": "pass",
        "findings": ["The acceptance criteria appear satisfied."],
        "criteria_results": ["Criterion 1: satisfied.", "Criterion 2: satisfied."],
    }
    model = FakeModel(responses)
    with WorkflowRunner(model, tmp_path / "agentforge.db") as runner:
        result = runner.run("Fix the sample boundary bug.")

    assert result.status == "needs_changes"
    assert result.reviewer_report["required_changes"]
    assert result.qa_report["verdict"] == "pass"
    assert len(model.calls) == 4
    assert "empty-collection regression case" in model.calls[3][1]["content"]
    with TaskStore(tmp_path / "agentforge.db") as tasks:
        assert tasks.get_task(result.task_id).status == "failed"


def test_reviewer_malformed_output_fails_before_qa(tmp_path) -> None:
    responses = successful_responses()
    responses[2] = {
        "verdict": "pass",
        "findings": ["Looks okay."],
        # required_changes intentionally missing
    }
    model = FakeModel(responses)
    with WorkflowRunner(model, tmp_path / "agentforge.db") as runner:
        with pytest.raises(WorkflowError, match="required_changes"):
            runner.run("Fix the sample boundary bug.")
        runs = runner.list_runs()

    assert len(model.calls) == 3
    assert [step.role for step in runs[0].steps] == ["orchestrator", "developer"]
    assert runs[0].status == "failed"
