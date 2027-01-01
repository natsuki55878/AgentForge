from pathlib import Path

import pytest

from agentforge.approval_store import ApprovalDecisionError, ApprovalStore
from agentforge.test_runner import (
    create_test_approval,
    run_approved_tests,
    run_tests_with_approval,
)


def test_test_runner_captures_real_command_output(tmp_path: Path) -> None:
    result = run_approved_tests(
        workspace=tmp_path,
        command=["python", "-c", "print('real test output')"],
    )
    assert result.passed
    assert result.exit_code == 0
    assert "real test output" in result.stdout


def test_test_runner_reports_failure_and_timeout(tmp_path: Path) -> None:
    failed = run_approved_tests(
        workspace=tmp_path, command=["python", "-c", "print('failed'); raise SystemExit(3)"]
    )
    assert not failed.passed
    assert failed.exit_code == 3

    timed_out = run_approved_tests(
        workspace=tmp_path,
        command=["python", "-c", "import time; time.sleep(1)"],
        timeout_seconds=0.05,
    )
    assert timed_out.timed_out
    assert not timed_out.passed


def test_test_runner_requires_exact_human_approval(tmp_path: Path) -> None:
    command = ["python", "-c", "print('approved')"]
    with ApprovalStore(":memory:") as approvals:
        request = create_test_approval(approvals, workflow_id="wf-1", command=command)
        with pytest.raises(ApprovalDecisionError):
            run_tests_with_approval(
                approvals=approvals,
                approval_request_id=request.id,
                workflow_id="wf-1",
                workspace=tmp_path,
                command=command,
            )
        approvals.approve(request.id)
        result = run_tests_with_approval(
            approvals=approvals,
            approval_request_id=request.id,
            workflow_id="wf-1",
            workspace=tmp_path,
            command=command,
        )
        assert result.passed
        with pytest.raises(ApprovalDecisionError, match="does not match"):
            run_tests_with_approval(
                approvals=approvals,
                approval_request_id=request.id,
                workflow_id="wf-2",
                workspace=tmp_path,
                command=command,
            )
