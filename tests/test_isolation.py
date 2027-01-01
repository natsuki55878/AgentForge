"""Tests for the fail-closed sandbox execution boundary."""

from pathlib import Path

import pytest

from agentforge.approval_store import ApprovalDecisionError, ApprovalStore
from agentforge.isolation import (
    ExecutionResult,
    SandboxConfig,
    SandboxConfigurationError,
    SandboxDisabledError,
    SandboxExecutor,
    create_patch_approval,
)


class FakeBackend:
    def __init__(self):
        self.calls = []

    def execute_patch(self, **kwargs):
        self.calls.append(kwargs)
        return ExecutionResult(
            execution_id="backend-id",
            workspace=str(kwargs["workspace"]),
            exit_code=0,
            stdout="completed",
        )


def test_execution_is_disabled_by_default(tmp_path):
    config = SandboxConfig(tmp_path, Path("workspace"))
    with pytest.raises(SandboxDisabledError):
        config.validated_workspace()


def test_workspace_must_be_child_of_root(tmp_path):
    config = SandboxConfig(tmp_path, tmp_path, enabled=True)
    with pytest.raises(SandboxConfigurationError):
        config.validated_workspace()


def test_workspace_path_cannot_escape_root(tmp_path):
    config = SandboxConfig(tmp_path, tmp_path.parent / "outside", enabled=True)
    with pytest.raises(SandboxConfigurationError):
        config.validated_workspace()


def test_execution_requires_approved_exact_patch(tmp_path):
    patch = "--- a/a.py\n+++ b/a.py\n@@\n-old\n+new\n"
    backend = FakeBackend()
    config = SandboxConfig(tmp_path, Path("workspace"), enabled=True)
    with ApprovalStore(":memory:") as approvals:
        request = create_patch_approval(approvals, workflow_id="run-1", patch=patch)
        executor = SandboxExecutor(config, backend, approvals, database=tmp_path / "sandbox.db")
        with pytest.raises(ApprovalDecisionError, match="current status: pending"):
            executor.execute_approved_patch(
                workflow_id="run-1", approval_request_id=request.id, patch=patch
            )
        assert backend.calls == []
        executor.close()


def test_rejected_patch_never_reaches_backend(tmp_path):
    patch = "diff --git a/a b/a"
    backend = FakeBackend()
    config = SandboxConfig(tmp_path, Path("workspace"), enabled=True)
    with ApprovalStore(":memory:") as approvals:
        request = create_patch_approval(approvals, workflow_id="run-1", patch=patch)
        approvals.reject(request.id)
        executor = SandboxExecutor(config, backend, approvals, database=tmp_path / "sandbox.db")
        with pytest.raises(ApprovalDecisionError, match="current status: rejected"):
            executor.execute_approved_patch(
                workflow_id="run-1", approval_request_id=request.id, patch=patch
            )
        assert backend.calls == []
        executor.close()


def test_approval_is_bound_to_workflow_and_exact_patch(tmp_path):
    patch = "diff --git a/a b/a"
    backend = FakeBackend()
    config = SandboxConfig(tmp_path, Path("workspace"), enabled=True)
    with ApprovalStore(":memory:") as approvals:
        request = create_patch_approval(approvals, workflow_id="run-1", patch=patch)
        approvals.approve(request.id)
        executor = SandboxExecutor(config, backend, approvals, database=tmp_path / "sandbox.db")
        with pytest.raises(ApprovalDecisionError, match="does not match"):
            executor.execute_approved_patch(
                workflow_id="run-2", approval_request_id=request.id, patch=patch
            )
        with pytest.raises(ApprovalDecisionError, match="does not match"):
            executor.execute_approved_patch(
                workflow_id="run-1", approval_request_id=request.id, patch=patch + " "
            )
        assert backend.calls == []
        executor.close()


def test_approved_patch_reaches_backend(tmp_path):
    patch = "diff --git a/a b/a"
    backend = FakeBackend()
    config = SandboxConfig(tmp_path, Path("workspace"), enabled=True)
    with ApprovalStore(":memory:") as approvals:
        request = create_patch_approval(approvals, workflow_id="run-1", patch=patch)
        approvals.approve(request.id)
        executor = SandboxExecutor(
            config, backend, approvals, database=tmp_path / "sandbox.db"
        )
        result = executor.execute_approved_patch(
            workflow_id="run-1", approval_request_id=request.id, patch=patch
        )
        assert result.exit_code == 0
        assert result.execution_id != "backend-id"
        assert len(backend.calls) == 1
        assert backend.calls[0]["network_enabled"] is False
        history = executor.get_execution(result.execution_id)
        assert history["status"] == "completed"
        assert history["workflow_id"] == "run-1"
        assert history["result"] == {"exit_code": 0, "timed_out": False}
        executor.close()
