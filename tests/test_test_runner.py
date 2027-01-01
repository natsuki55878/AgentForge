import pytest

from agentforge.approval_store import ApprovalDecisionError, ApprovalStore
from agentforge.test_runner import (
    TestExecutionResult,
    create_test_approval,
    run_approved_tests,
    run_patch_and_tests_with_approval,
    run_tests_with_approval,
)


class FakeSandbox:
    def __init__(self, result: TestExecutionResult):
        self.result = result
        self.calls = []

    def execute_tests(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


def test_test_runner_captures_backend_execution_output() -> None:
    backend = FakeSandbox(TestExecutionResult(("pytest", "-q"), 0, "3 passed", "", False, False))
    result = run_approved_tests(backend=backend, workspace="/workspace", command=["pytest", "-q"])
    assert result.passed
    assert result.exit_code == 0
    assert "3 passed" in result.stdout
    assert backend.calls[0]["workspace"] == "/workspace"


def test_test_runner_reports_failure_and_timeout() -> None:
    failed = FakeSandbox(TestExecutionResult(("pytest",), 3, "", "3 failed", False, False))
    result = run_approved_tests(backend=failed, workspace="/workspace", command=["pytest"])
    assert not result.passed
    assert result.exit_code == 3

    timed_out = FakeSandbox(TestExecutionResult(("pytest",), -1, "", "", True, False))
    result = run_approved_tests(backend=timed_out, workspace="/workspace", command=["pytest"])
    assert result.timed_out
    assert not result.passed


def test_test_runner_requires_exact_human_approval() -> None:
    command = ["pytest", "-q"]
    backend = FakeSandbox(TestExecutionResult(tuple(command), 0, "passed", "", False, False))
    with ApprovalStore(":memory:") as approvals:
        request = create_test_approval(approvals, workflow_id="wf-1", command=command)
        with pytest.raises(ApprovalDecisionError):
            run_tests_with_approval(
                approvals=approvals,
                approval_request_id=request.id,
                workflow_id="wf-1",
                backend=backend,
                workspace="/workspace",
                command=command,
            )
        approvals.approve(request.id)
        result = run_tests_with_approval(
            approvals=approvals,
            approval_request_id=request.id,
            workflow_id="wf-1",
            backend=backend,
            workspace="/workspace",
            command=command,
        )
        assert result.passed
        with pytest.raises(ApprovalDecisionError, match="does not match"):
            run_tests_with_approval(
                approvals=approvals,
                approval_request_id=request.id,
                workflow_id="wf-2",
                backend=backend,
                workspace="/workspace",
                command=command,
            )
        assert len(backend.calls) == 1



class FakePatchAndTestSandbox:
    def __init__(self, result: TestExecutionResult):
        self.result = result
        self.calls = []

    def execute_patch_and_tests(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


def test_patch_and_tests_require_both_exact_approvals_and_share_one_sandbox() -> None:
    from agentforge.isolation import create_patch_approval

    patch = "--- a/sample.py\n+++ b/sample.py\n@@\n-old\n+new\n"
    command = ["pytest", "-q"]
    backend = FakePatchAndTestSandbox(
        TestExecutionResult(tuple(command), 0, "4 passed", "", False, False)
    )
    with ApprovalStore(":memory:") as approvals:
        patch_request = create_patch_approval(approvals, workflow_id="wf-10", patch=patch)
        test_request = create_test_approval(approvals, workflow_id="wf-10", command=command)
        approvals.approve(patch_request.id)
        approvals.approve(test_request.id)
        result = run_patch_and_tests_with_approval(
            approvals=approvals,
            patch_approval_request_id=patch_request.id,
            test_approval_request_id=test_request.id,
            workflow_id="wf-10",
            patch=patch,
            backend=backend,
            workspace="/workspace",
            command=command,
            network_enabled=True,
        )

    assert result.passed
    assert result.patch_applied
    assert result.tests_executed
    assert "4 passed" in result.stdout
    assert len(backend.calls) == 1
    assert backend.calls[0]["patch"] == patch
    assert backend.calls[0]["network_enabled"] is True


def test_patch_application_failure_is_not_reported_as_test_success() -> None:
    result = TestExecutionResult(
        ("pytest",),
        1,
        "",
        "patch does not apply",
        False,
        False,
        patch_applied=False,
        tests_executed=False,
    )
    assert not result.passed
    assert not result.tests_executed
