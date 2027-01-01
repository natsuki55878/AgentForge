"""Tests for the conditional Debugger human-gated workflow."""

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


def architecture_response() -> dict:
    return {
        "design_summary": "Keep the boundary fix local to the iteration logic.",
        "components": ["Existing iteration function"],
        "interfaces": ["No public interface changes"],
        "data_flow": "The function reads the collection and processes each valid item.",
        "implementation_steps": [
            "Update the loop boundary.",
            "Add a regression test for the final item.",
        ],
        "trade_offs": ["Minimal change reduces scope but keeps existing structure."],
        "risks": ["Existing callers may rely on current edge-case behaviour."],
    }


def debugger_response() -> dict:
    return {
        "root_cause_hypotheses": ["The loop stops one item too early."],
        "evidence": ["The supplied task identifies an off-by-one boundary."],
        "reproduction_assessment": "Not reproduced; no code execution is available.",
        "suggested_fix": "Review the loop's inclusive endpoint.",
        "regression_tests": ["Verify the final valid item is processed."],
        "uncertainties": ["The implementation has not been inspected."],
    }


def security_response() -> dict:
    return {
        "verdict": "pass",
        "findings": [],
        "required_changes": [],
        "limitations": ["Static review only; no code execution."],
    }


def documentation_response() -> dict:
    return {
        "updates": ["Document the proposed change after implementation is verified."],
        "examples": ["Show the revised usage only after confirming the source interface."],
        "limitations": ["The patch is proposed and has not been applied or executed."],
        "consistency_checks": ["No supplied documentation source was available for comparison."],
        "required_changes": [],
    }


def successful_responses(task_type: str = "bug") -> list[dict]:
    responses = [
        {
            "task_type": task_type,
            "assignment": "Fix the off-by-one boundary in the loop.",
            "acceptance_criteria": [
                "The final valid item is processed.",
                "No out-of-range index is accessed.",
            ],
        },
        {
            "findings": ["The task concerns an inclusive loop boundary."],
            "recommendations": ["Inspect the loop condition and add a boundary regression case."],
            "source_references": [],
            "open_questions": ["Are there callers relying on the previous behaviour?"],
        },
        architecture_response(),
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
    if task_type == "bug":
        responses.insert(2, debugger_response())
    responses.insert(5 if task_type == "bug" else 4, security_response())
    responses.insert(7 if task_type == "bug" else 6, documentation_response())
    return responses


def test_workflow_waits_for_architecture_approval_then_completes(tmp_path) -> None:
    database = tmp_path / "agentforge.db"
    model = FakeModel(successful_responses())

    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the off-by-one bug in example.py.")
        assert paused.status == "awaiting_approval"
        assert [step.role for step in paused.steps] == [
            "orchestrator",
            "researcher",
            "debugger",
            "architect",
        ]
        assert paused.researcher_report["findings"]
        assert paused.debugger_report["root_cause_hypotheses"]
        assert paused.task_type == "bug"
        assert paused.architecture["design_summary"]
        assert "debugger_report" in model.calls[3][1]["content"]
        assert paused.approval_request_id
        assert len(model.calls) == 4
        with TaskStore(database) as tasks:
            assert tasks.get_task(paused.task_id).status == "blocked"

    from agentforge.approval_store import ApprovalStore

    with ApprovalStore(database) as approvals:
        request = approvals.get_request(paused.approval_request_id)
        assert request.action == "approve_architecture"
        assert request.payload["workflow_run_id"] == paused.id
        approvals.approve(request.id, "Architecture reviewed")

    with WorkflowRunner(model, database) as reopened:
        result = reopened.resume(paused.id)
        recovered = reopened.get_run(result.id)

    assert [step.role for step in result.steps] == [
        "orchestrator",
        "researcher",
        "debugger",
        "architect",
        "developer",
        "security",
        "reviewer",
        "documentation",
        "qa",
    ]
    assert result.status == "completed"
    assert "range(len(items))" in result.proposed_patch
    assert recovered.researcher_report["findings"]
    assert recovered.debugger_report["root_cause_hypotheses"]
    assert recovered.architecture["approval_request_id"] == paused.approval_request_id
    assert recovered.security_report["verdict"] == "pass"
    assert recovered.reviewer_report["verdict"] == "pass"
    assert recovered.documentation_report["required_changes"] == []
    assert recovered.qa_report["verdict"] == "pass"
    assert len(model.calls) == 9
    assert "approved_architecture" in model.calls[4][1]["content"]
    assert "proposed_patch" in model.calls[5][1]["content"]
    assert "Security reviewer" in model.calls[5][0]["content"]
    assert "independent code Reviewer" in model.calls[6][0]["content"]
    assert "Documentation agent" in model.calls[7][0]["content"]
    assert "proposed_patch" in model.calls[7][1]["content"]
    assert sum(step.role == "security" for step in result.steps) == 1
    assert "documentation_report" in model.calls[8][1]["content"]
    assert "security_report" in model.calls[8][1]["content"]

    with TaskStore(database) as tasks:
        assert tasks.get_task(result.task_id).status == "completed"


def test_researcher_malformed_output_fails_before_architect(tmp_path) -> None:
    model = FakeModel(
        [
            {
                "task_type": "bug",
                "assignment": "Inspect the boundary",
                "acceptance_criteria": ["Boundary is safe"],
            },
            {
                "findings": [],
                "recommendations": ["Review the loop."],
                "source_references": [],
                "open_questions": [],
            },
        ]
    )
    database = tmp_path / "agentforge.db"
    with WorkflowRunner(model, database) as runner:
        with pytest.raises(WorkflowError, match="findings"):
            runner.run("Inspect a boundary bug.")
        runs = runner.list_runs()

    assert len(model.calls) == 2
    assert [step.role for step in runs[0].steps] == ["orchestrator"]
    assert runs[0].status == "failed"


def test_invalid_task_type_fails_before_researcher(tmp_path) -> None:
    responses = successful_responses("unsupported")
    model = FakeModel(responses)
    database = tmp_path / "invalid-task-type.db"
    with WorkflowRunner(model, database) as runner:
        with pytest.raises(WorkflowError, match="task_type"):
            runner.run("Do an unusual task.")
        run = runner.list_runs()[0]

    assert len(model.calls) == 1
    assert run.steps == ()
    assert run.status == "failed"


def test_feature_task_skips_debugger(tmp_path) -> None:
    model = FakeModel(successful_responses("feature"))
    database = tmp_path / "feature.db"
    with WorkflowRunner(model, database) as runner:
        result = runner.run("Add a settings export feature.")
        assert result.status == "awaiting_approval"
        assert result.task_type == "feature"
        assert result.debugger_report == {}
        assert [step.role for step in result.steps] == [
            "orchestrator",
            "researcher",
            "architect",
        ]
        assert len(model.calls) == 3
        assert '"debugger_report": {}' in model.calls[2][1]["content"]


def test_debugger_malformed_output_fails_before_architect(tmp_path) -> None:
    responses = successful_responses()
    responses[2] = {"root_cause_hypotheses": []}
    model = FakeModel(responses)
    database = tmp_path / "debugger-invalid.db"
    with WorkflowRunner(model, database) as runner:
        with pytest.raises(WorkflowError, match="root_cause_hypotheses"):
            runner.run("Fix the off-by-one bug.")
        run = runner.list_runs()[0]

    assert len(model.calls) == 3
    assert [step.role for step in run.steps] == ["orchestrator", "researcher"]
    assert run.status == "failed"


def test_security_high_severity_blocks_passing_reviewer_and_qa(tmp_path) -> None:
    responses = successful_responses()
    responses[5] = {
        "verdict": "pass",
        "findings": [
            {
                "severity": "high",
                "affected_assets": "Authentication token storage",
                "rationale": "The proposed change may expose credentials.",
                "mitigations": "Avoid logging tokens and use a secret-safe storage path.",
            }
        ],
        "required_changes": [],
        "limitations": ["Static review only."],
    }
    model = FakeModel(responses)
    database = tmp_path / "security-high.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the sample boundary bug.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        result = runner.resume(paused.id)

    assert result.security_report["findings"][0]["severity"] == "high"
    assert result.reviewer_report["verdict"] == "pass"
    assert result.qa_report["verdict"] == "pass"
    assert result.status == "needs_changes"


def test_security_low_severity_does_not_automatically_block(tmp_path) -> None:
    responses = successful_responses()
    responses[5] = {
        "verdict": "pass",
        "findings": [
            {
                "severity": "low",
                "affected_assets": "Developer documentation",
                "rationale": "A non-sensitive example could be clearer.",
                "mitigations": "Clarify the example wording.",
            }
        ],
        "required_changes": [],
        "limitations": ["Static review only."],
    }
    model = FakeModel(responses)
    database = tmp_path / "security-low.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the sample boundary bug.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        result = runner.resume(paused.id)

    assert result.security_report["findings"][0]["severity"] == "low"
    assert result.status == "completed"


def test_malformed_security_report_stops_before_reviewer(tmp_path) -> None:
    responses = successful_responses()
    responses[5] = {
        "verdict": "pass",
        "findings": [{"severity": "urgent"}],
        "required_changes": [],
        "limitations": [],
    }
    model = FakeModel(responses)
    database = tmp_path / "security-invalid.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the sample boundary bug.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        with pytest.raises(WorkflowError, match="severity"):
            runner.resume(paused.id)
        result = runner.get_run(paused.id)

    assert len(model.calls) == 6
    assert [step.role for step in result.steps][-1] == "developer"
    assert result.status == "failed"


def test_qa_needs_changes_marks_task_failed(tmp_path) -> None:
    responses = successful_responses()
    responses[8] = {
        "verdict": "needs_changes",
        "findings": ["The patch does not demonstrate regression coverage."],
        "criteria_results": ["Criterion 1: unclear.", "Criterion 2: not demonstrated."],
    }
    with WorkflowRunner(FakeModel(responses), tmp_path / "agentforge.db") as runner:
        paused = runner.run("Fix a boundary bug.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(tmp_path / "agentforge.db") as approvals:
            approvals.approve(paused.approval_request_id)
        result = runner.resume(paused.id)

    assert result.status == "needs_changes"
    with TaskStore(tmp_path / "agentforge.db") as tasks:
        assert tasks.get_task(result.task_id).status == "failed"


def test_invalid_agent_output_fails_and_records_partial_history(tmp_path) -> None:
    model = FakeModel(
        [
            {
                "task_type": "bug",
                "assignment": "Do work",
                "acceptance_criteria": ["Works"],
            },
            {
                "findings": ["A boundary issue needs review."],
                "recommendations": ["Check the inclusive endpoint."],
                "source_references": [],
                "open_questions": [],
            },
            debugger_response(),
            architecture_response(),
            {"summary": "No patch", "patch": "", "changed_files": []},
        ]
    )
    with WorkflowRunner(model, tmp_path / "agentforge.db") as runner:
        paused = runner.run("Fix the sample bug.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(tmp_path / "agentforge.db") as approvals:
            approvals.approve(paused.approval_request_id)
        with pytest.raises(WorkflowError, match="patch"):
            runner.resume(paused.id)
        runs = runner.list_runs()

    assert len(runs) == 1
    assert runs[0].status == "failed"
    assert [step.role for step in runs[0].steps] == [
        "orchestrator",
        "researcher",
        "debugger",
        "architect",
    ]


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
    responses[6] = {
        "verdict": "needs_changes",
        "findings": ["The patch does not handle an empty collection safely."],
        "required_changes": ["Add an empty-collection regression case."],
    }
    # QA cannot override an unresolved Reviewer requirement.
    responses[8] = {
        "verdict": "pass",
        "findings": ["The acceptance criteria appear satisfied."],
        "criteria_results": ["Criterion 1: satisfied.", "Criterion 2: satisfied."],
    }
    model = FakeModel(responses)
    database = tmp_path / "agentforge.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the sample boundary bug.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        result = runner.resume(paused.id)

    assert result.status == "needs_changes"
    assert result.reviewer_report["required_changes"]
    assert result.qa_report["verdict"] == "pass"
    assert len(model.calls) == 9
    assert "empty-collection regression case" in model.calls[8][1]["content"]
    with TaskStore(tmp_path / "agentforge.db") as tasks:
        assert tasks.get_task(result.task_id).status == "failed"


def test_reviewer_malformed_output_fails_before_qa(tmp_path) -> None:
    responses = successful_responses()
    responses[6] = {
        "verdict": "pass",
        "findings": ["Looks okay."],
        # required_changes intentionally missing
    }
    model = FakeModel(responses)
    database = tmp_path / "agentforge.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the sample boundary bug.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        with pytest.raises(WorkflowError, match="required_changes"):
            runner.resume(paused.id)
        runs = runner.list_runs()

    assert len(model.calls) == 7
    assert [step.role for step in runs[0].steps] == [
        "orchestrator",
        "researcher",
        "debugger",
        "architect",
        "developer",
        "security",
    ]
    assert runs[0].status == "failed"


def test_pending_architecture_cannot_resume(tmp_path) -> None:
    with WorkflowRunner(FakeModel(successful_responses()), tmp_path / "agentforge.db") as runner:
        paused = runner.run("Fix a bug.")
        with pytest.raises(WorkflowError, match="still pending"):
            runner.resume(paused.id)
        assert len(runner.get_run(paused.id).steps) == 4


def test_rejected_architecture_cannot_continue(tmp_path) -> None:
    from agentforge.approval_store import ApprovalStore

    database = tmp_path / "agentforge.db"
    with WorkflowRunner(FakeModel(successful_responses()), database) as runner:
        paused = runner.run("Fix a bug.")
        with ApprovalStore(database) as approvals:
            approvals.reject(paused.approval_request_id, "Design needs revision")
        result = runner.resume(paused.id)

    assert result.status == "rejected"
    assert [step.role for step in result.steps] == [
        "orchestrator",
        "researcher",
        "debugger",
        "architect",
    ]
    with TaskStore(database) as tasks:
        assert tasks.get_task(result.task_id).status == "failed"


def test_invalid_architecture_fails_before_approval_is_created(tmp_path) -> None:
    responses = successful_responses()
    responses[3] = {"design_summary": "Incomplete design"}
    model = FakeModel(responses)
    with WorkflowRunner(model, tmp_path / "agentforge.db") as runner:
        with pytest.raises(WorkflowError, match="data_flow"):
            runner.run("Fix a bug.")
        assert runner.list_runs()[0].status == "failed"

    from agentforge.approval_store import ApprovalStore

    with ApprovalStore(tmp_path / "agentforge.db") as approvals:
        assert approvals.list_requests() == []


def test_documentation_required_changes_block_completion(tmp_path) -> None:
    responses = successful_responses()
    responses[7]["required_changes"] = ["Document the new public option before release."]
    model = FakeModel(responses)
    database = tmp_path / "documentation-required.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the sample boundary bug.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        result = runner.resume(paused.id)

    assert result.documentation_report["required_changes"]
    assert result.qa_report["verdict"] == "pass"
    assert result.status == "needs_changes"
    assert "documentation_report" in model.calls[8][1]["content"]


def test_malformed_documentation_report_stops_before_qa(tmp_path) -> None:
    responses = successful_responses()
    responses[7] = {"updates": ["A proposed update"], "examples": "not-an-array"}
    model = FakeModel(responses)
    database = tmp_path / "documentation-invalid.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the sample boundary bug.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        with pytest.raises(WorkflowError, match="examples"):
            runner.resume(paused.id)
        result = runner.get_run(paused.id)

    assert len(model.calls) == 8
    assert [step.role for step in result.steps][-1] == "reviewer"
    assert result.status == "failed"


def test_feature_workflow_runs_documentation_once_after_reviewer(tmp_path) -> None:
    responses = successful_responses("feature")
    model = FakeModel(responses)
    database = tmp_path / "feature-documentation.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Add a settings export feature.")
        from agentforge.approval_store import ApprovalStore

        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        result = runner.resume(paused.id)

    roles = [step.role for step in result.steps]
    assert roles.index("documentation") == roles.index("reviewer") + 1
    assert roles.count("documentation") == 1
    assert result.status == "completed"


def test_recover_resumes_from_last_persisted_stage_without_repeating_agents(tmp_path):
    class FailOnceModel(FakeModel):
        def complete(self, messages: list[dict[str, str]]) -> str:
            self.calls.append(messages)
            if len(self.calls) == 8:
                raise RuntimeError("simulated interruption")
            return json.dumps(next(self.responses))

    from agentforge.approval_store import ApprovalStore

    database = tmp_path / "recover.db"
    model = FailOnceModel(successful_responses())
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the off-by-one bug.")
        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        with pytest.raises(RuntimeError, match="simulated interruption"):
            runner.resume(paused.id)

        failed = runner.get_run(paused.id)
        assert failed.status == "failed"
        assert [step.role for step in failed.steps][-1] == "reviewer"

        recovered = runner.recover(paused.id)
        assert recovered.status == "completed"
        assert [step.role for step in recovered.steps] == [
            "orchestrator",
            "researcher",
            "debugger",
            "architect",
            "developer",
            "security",
            "reviewer",
            "documentation",
            "qa",
        ]
        assert len(model.calls) == 10
        assert [step.role for step in recovered.steps].count("developer") == 1
        assert [step.role for step in recovered.steps].count("security") == 1
        assert [step.role for step in recovered.steps].count("reviewer") == 1

        events = runner.list_events(paused.id)
        assert any(event.event_type == "recovery_started" for event in events)
        assert any(event.event_type == "stage_failed" for event in events)
        assert events[-1].event_type == "stage_completed"


def test_recovery_does_not_bypass_pending_architecture_approval(tmp_path):
    database = tmp_path / "pending-recovery.db"
    model = FakeModel(successful_responses())
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the off-by-one bug.")
        with runner._history:
            runner._history.execute(
                "UPDATE workflow_runs SET status = 'failed' WHERE id = ?",
                (paused.id,),
            )
        with pytest.raises(WorkflowError, match="still pending"):
            runner.recover(paused.id)
        assert len(model.calls) == 4
        assert runner.get_run(paused.id).status == "awaiting_approval"


def test_workflow_events_are_persisted_for_completed_stages(tmp_path):
    database = tmp_path / "workflow-events.db"
    model = FakeModel(successful_responses("feature"))
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Add a settings export feature.")
        events = runner.list_events(paused.id)

    assert events[0].event_type == "run_started"
    assert any(
        event.event_type == "stage_completed" and event.stage == "researcher" for event in events
    )
    assert events[-1].event_type == "approval_required"


def test_workflow_includes_repository_context_and_persists_it_for_resume(tmp_path) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "sample.py").write_text("def answer(): return 42", encoding="utf-8")
    (repository / ".env").write_text("SECRET_VALUE=never-send", encoding="utf-8")
    model = FakeModel(successful_responses())
    database = tmp_path / "repo-context.db"

    with WorkflowRunner(model, database) as runner:
        result = runner.run("Fix sample.py", repo=repository)

    assert result.status == "awaiting_approval"
    assert "sample.py" in model.calls[0][1]["content"]
    assert "def answer" in model.calls[0][1]["content"]
    assert "never-send" not in model.calls[0][1]["content"]
    assert "_repository_context" in result.steps[0].output



def test_qa_reassessment_receives_actual_test_execution_evidence(tmp_path) -> None:
    from agentforge.approval_store import ApprovalStore
    from agentforge.test_runner import TestExecutionResult

    model = FakeModel(
        successful_responses()
        + [
            {
                "verdict": "pass",
                "findings": ["Actual sandbox test command passed."],
                "criteria_results": ["Executed test suite exited with code 0."],
            }
        ]
    )
    database = tmp_path / "qa-evidence.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the off-by-one bug.")
        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        completed = runner.resume(paused.id)
        evidence = TestExecutionResult(
            ("python", "-m", "pytest", "-q"), 0, "3 passed", "", False, False
        )
        updated = runner.reassess_qa_with_test_evidence(completed.id, evidence)

    assert updated.status == "completed"
    assert updated.steps[-2].role == "test_execution"
    assert updated.steps[-2].output["stdout"] == "3 passed"
    assert "actual_sandbox_test_execution" in model.calls[-1][1]["content"]


def test_failed_actual_test_evidence_blocks_qa_completion(tmp_path) -> None:
    from agentforge.approval_store import ApprovalStore
    from agentforge.test_runner import TestExecutionResult

    model = FakeModel(
        successful_responses()
        + [
            {
                "verdict": "pass",
                "findings": ["The test output was considered."],
                "criteria_results": ["Review completed."],
            }
        ]
    )
    database = tmp_path / "qa-failed-evidence.db"
    with WorkflowRunner(model, database) as runner:
        paused = runner.run("Fix the off-by-one bug.")
        with ApprovalStore(database) as approvals:
            approvals.approve(paused.approval_request_id)
        completed = runner.resume(paused.id)
        evidence = TestExecutionResult(("pytest",), 2, "", "2 failed", False, False)
        updated = runner.reassess_qa_with_test_evidence(completed.id, evidence)

    assert updated.status == "needs_changes"
    assert updated.steps[-2].output["exit_code"] == 2
