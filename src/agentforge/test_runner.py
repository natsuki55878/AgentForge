"""Approval-bound test execution delegated to an isolated sandbox backend."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from agentforge.approval_store import ApprovalDecisionError, ApprovalStore


@dataclass(frozen=True, slots=True)
class TestExecutionResult:
    command: tuple[str, ...]
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    truncated: bool
    patch_applied: bool = True
    tests_executed: bool = True

    @property
    def passed(self) -> bool:
        return (
            self.patch_applied
            and self.tests_executed
            and self.exit_code == 0
            and not self.timed_out
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "command": self.command,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "timed_out": self.timed_out,
            "truncated": self.truncated,
            "passed": self.passed,
            "patch_applied": self.patch_applied,
            "tests_executed": self.tests_executed,
        }


class TestExecutionBackend(Protocol):
    """A backend that executes commands inside an isolated workspace."""

    def execute_tests(
        self,
        *,
        workspace: str,
        command: Sequence[str],
        timeout_seconds: float,
        max_output_chars: int,
        network_enabled: bool,
    ) -> TestExecutionResult: ...


def create_test_approval(approvals: ApprovalStore, *, workflow_id: str, command: Sequence[str]):
    """Create a human approval request for one exact test command."""
    normalized = list(command)
    if not isinstance(workflow_id, str) or not workflow_id.strip():
        raise ValueError("workflow_id must be a non-empty string")
    if not normalized or any(not isinstance(part, str) or not part for part in normalized):
        raise ValueError("test command must be a non-empty string argument sequence")
    return approvals.create_request(
        action="run_approved_tests",
        description="Approve this exact test command in the isolated workspace",
        payload={"workflow_id": workflow_id, "command": normalized},
    )


def run_approved_tests(
    *,
    backend: TestExecutionBackend,
    workspace: str,
    command: Sequence[str],
    timeout_seconds: float = 300,
    max_output_chars: int = 20_000,
    network_enabled: bool = False,
) -> TestExecutionResult:
    """Delegate test execution to a sandbox backend; never execute on the host."""
    if (
        not workspace
        or not command
        or any(not isinstance(part, str) or not part for part in command)
    ):
        raise ValueError("workspace and a non-empty test command are required")
    if timeout_seconds <= 0 or max_output_chars <= 0:
        raise ValueError("Timeout and output limit must be positive")
    result = backend.execute_tests(
        workspace=workspace,
        command=tuple(command),
        timeout_seconds=timeout_seconds,
        max_output_chars=max_output_chars,
        network_enabled=network_enabled,
    )
    if not isinstance(result, TestExecutionResult):
        raise TypeError("Sandbox backend must return TestExecutionResult")
    return result


def run_tests_with_approval(
    *,
    approvals: ApprovalStore,
    approval_request_id: str,
    workflow_id: str,
    backend: TestExecutionBackend,
    workspace: str,
    command: Sequence[str],
    timeout_seconds: float = 300,
    max_output_chars: int = 20_000,
    network_enabled: bool = False,
) -> TestExecutionResult:
    """Verify exact human approval before delegating execution to the sandbox."""
    approval = approvals.require_approved(approval_request_id)
    expected = {"workflow_id": workflow_id, "command": list(command)}
    if approval.action != "run_approved_tests" or approval.payload != expected:
        raise ApprovalDecisionError("Test approval does not match this workflow and exact command")
    return run_approved_tests(
        backend=backend,
        workspace=workspace,
        command=command,
        timeout_seconds=timeout_seconds,
        max_output_chars=max_output_chars,
        network_enabled=network_enabled,
    )



class PatchAndTestExecutionBackend(Protocol):
    """Backend that applies one approved patch and tests it in the same sandbox."""

    def execute_patch_and_tests(
        self,
        *,
        workspace: str,
        patch: str,
        command: Sequence[str],
        timeout_seconds: float,
        max_output_chars: int,
        network_enabled: bool,
    ) -> TestExecutionResult: ...


def run_patch_and_tests_with_approval(
    *,
    approvals: ApprovalStore,
    patch_approval_request_id: str,
    test_approval_request_id: str,
    workflow_id: str,
    patch: str,
    backend: PatchAndTestExecutionBackend,
    workspace: str,
    command: Sequence[str],
    timeout_seconds: float = 300,
    max_output_chars: int = 20_000,
    network_enabled: bool = False,
) -> TestExecutionResult:
    """Apply an exact approved patch and run an exact approved test command in one sandbox."""
    from agentforge.isolation import patch_digest

    patch_approval = approvals.require_approved(patch_approval_request_id)
    expected_patch = {
        "workflow_id": workflow_id,
        "patch_sha256": patch_digest(patch),
        "patch": patch,
    }
    if (
        patch_approval.action != "execute_proposed_patch"
        or patch_approval.payload != expected_patch
    ):
        raise ApprovalDecisionError("Patch approval does not match this workflow and exact patch")

    test_approval = approvals.require_approved(test_approval_request_id)
    expected_test = {"workflow_id": workflow_id, "command": list(command)}
    if test_approval.action != "run_approved_tests" or test_approval.payload != expected_test:
        raise ApprovalDecisionError("Test approval does not match this workflow and exact command")

    result = backend.execute_patch_and_tests(
        workspace=workspace,
        patch=patch,
        command=tuple(command),
        timeout_seconds=timeout_seconds,
        max_output_chars=max_output_chars,
        network_enabled=network_enabled,
    )
    if not isinstance(result, TestExecutionResult):
        raise TypeError("Sandbox backend must return TestExecutionResult")
    if result.command != tuple(command):
        raise ValueError("Sandbox backend returned evidence for a different test command")
    return result
