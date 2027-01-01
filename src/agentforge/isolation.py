"""Opt-in execution boundary and exact-patch human approval helpers."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from agentforge.approval_store import ApprovalDecisionError, ApprovalStore


class SandboxError(RuntimeError):
    """Base error for sandbox configuration and lifecycle failures."""


class SandboxDisabledError(SandboxError):
    """Raised when execution is attempted while policy is disabled."""


class SandboxConfigurationError(SandboxError):
    """Raised when a sandbox configuration is unsafe or invalid."""


class SandboxExecutionError(SandboxError):
    """Raised when the backend cannot complete an execution request."""


@dataclass(frozen=True, slots=True)
class SandboxConfig:
    """Configuration for one isolated workspace.

    Execution is deliberately disabled by default. The workspace must resolve
    beneath the explicitly configured workspace root.
    """

    workspace_root: Path
    workspace_path: Path
    enabled: bool = False
    timeout_seconds: float = 300.0
    network_enabled: bool = False

    def validated_workspace(self) -> Path:
        if not self.enabled:
            raise SandboxDisabledError("Sandbox execution is disabled by policy")
        if self.timeout_seconds <= 0:
            raise SandboxConfigurationError("timeout_seconds must be greater than zero")
        root = self.workspace_root.expanduser().resolve()
        workspace = self.workspace_path.expanduser()
        if not workspace.is_absolute():
            workspace = root / workspace
        resolved = workspace.resolve()
        if resolved == root or root not in resolved.parents:
            raise SandboxConfigurationError(
                "workspace_path must be a child of workspace_root, not the root itself"
            )
        return resolved


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """Outcome returned by an isolated execution backend."""

    execution_id: str
    workspace: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


class ExecutionBackend(Protocol):
    """Backend contract. Implementations must never use the host repository."""

    def execute_patch(
        self, *, workspace: Path, patch: str, timeout_seconds: float, network_enabled: bool
    ) -> ExecutionResult: ...


def patch_digest(patch: str) -> str:
    """Return a stable SHA-256 digest for exact patch approval binding."""
    if not isinstance(patch, str) or not patch.strip():
        raise ValueError("patch must be a non-empty string")
    return hashlib.sha256(patch.encode("utf-8")).hexdigest()


def create_patch_approval(approvals: ApprovalStore, *, workflow_id: str, patch: str):
    """Create a second, execution-specific approval request for one exact patch."""
    if not isinstance(workflow_id, str) or not workflow_id.strip():
        raise ValueError("workflow_id must be a non-empty string")
    digest = patch_digest(patch)
    return approvals.create_request(
        action="execute_proposed_patch",
        description="Approve execution of this exact proposed patch in an isolated workspace",
        payload={
            "workflow_id": workflow_id,
            "patch_sha256": digest,
            "patch": patch,
        },
    )


class SandboxExecutor:
    """Fail-closed coordinator for separately approved patch execution."""

    def __init__(
        self,
        config: SandboxConfig,
        backend: ExecutionBackend,
        approvals: ApprovalStore,
        database: str | Path = "agentforge.db",
    ) -> None:
        self.config = config
        self.backend = backend
        self.approvals = approvals
        self.database = (
            ":memory:" if str(database) == ":memory:" else str(Path(database).expanduser())
        )
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._history = sqlite3.connect(self.database)
        self._history.row_factory = sqlite3.Row
        with self._history:
            self._history.execute(
                """
                CREATE TABLE IF NOT EXISTS sandbox_executions (
                    execution_id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL,
                    approval_request_id TEXT NOT NULL,
                    patch_sha256 TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def _record(
        self,
        *,
        execution_id: str,
        workflow_id: str,
        approval_request_id: str,
        digest: str,
        workspace: str,
        status: str,
        result_json: str | None = None,
    ) -> None:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._history:
            self._history.execute(
                """
                INSERT INTO sandbox_executions
                    (execution_id, workflow_id, approval_request_id, patch_sha256,
                     workspace, status, result_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(execution_id) DO UPDATE SET
                    status = excluded.status,
                    result_json = excluded.result_json,
                    updated_at = excluded.updated_at
                """,
                (
                    execution_id,
                    workflow_id,
                    approval_request_id,
                    digest,
                    workspace,
                    status,
                    result_json,
                    now,
                    now,
                ),
            )

    def get_execution(self, execution_id: str) -> dict[str, object]:
        """Return persisted execution metadata without captured command output."""
        row = self._history.execute(
            "SELECT * FROM sandbox_executions WHERE execution_id = ?",
            (execution_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Sandbox execution not found: {execution_id}")
        result = dict(row)
        if result["result_json"] is not None:
            result["result"] = json.loads(result.pop("result_json"))
        return result

    def close(self) -> None:
        """Close the execution-history database connection."""
        self._history.close()

    def __enter__(self) -> SandboxExecutor:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def execute_approved_patch(
        self, *, workflow_id: str, approval_request_id: str, patch: str
    ) -> ExecutionResult:
        workspace = self.config.validated_workspace()
        digest = patch_digest(patch)
        approval = self.approvals.require_approved(approval_request_id)
        payload = approval.payload
        expected = {
            "workflow_id": workflow_id,
            "patch_sha256": digest,
            "patch": patch,
        }
        if approval.action != "execute_proposed_patch" or payload != expected:
            raise ApprovalDecisionError(
                "Execution approval does not match this workflow and exact patch"
            )
        execution_id = uuid.uuid4().hex
        self._record(
            execution_id=execution_id,
            workflow_id=workflow_id,
            approval_request_id=approval_request_id,
            digest=digest,
            workspace=str(workspace),
            status="running",
        )
        try:
            result = self.backend.execute_patch(
                workspace=workspace,
                patch=patch,
                timeout_seconds=self.config.timeout_seconds,
                network_enabled=self.config.network_enabled,
            )
        except TimeoutError as exc:
            self._record(
                execution_id=execution_id,
                workflow_id=workflow_id,
                approval_request_id=approval_request_id,
                digest=digest,
                workspace=str(workspace),
                status="timed_out",
            )
            raise SandboxExecutionError("Sandbox execution timed out") from exc
        except Exception as exc:
            self._record(
                execution_id=execution_id,
                workflow_id=workflow_id,
                approval_request_id=approval_request_id,
                digest=digest,
                workspace=str(workspace),
                status="failed",
            )
            raise SandboxExecutionError("Sandbox backend execution failed") from exc
        if not isinstance(result, ExecutionResult):
            self._record(
                execution_id=execution_id,
                workflow_id=workflow_id,
                approval_request_id=approval_request_id,
                digest=digest,
                workspace=str(workspace),
                status="failed",
            )
            raise SandboxExecutionError("Sandbox backend returned an invalid result")
        safe_result = json.dumps(
            {"exit_code": result.exit_code, "timed_out": result.timed_out},
            sort_keys=True,
        )
        self._record(
            execution_id=execution_id,
            workflow_id=workflow_id,
            approval_request_id=approval_request_id,
            digest=digest,
            workspace=str(workspace),
            status="timed_out" if result.timed_out else "completed",
            result_json=safe_result,
        )
        return ExecutionResult(
            execution_id=execution_id,
            workspace=str(workspace),
            exit_code=result.exit_code,
            stdout=result.stdout,
            stderr=result.stderr,
            timed_out=result.timed_out,
        )


def execution_result_json(result: ExecutionResult) -> str:
    """Serialize execution metadata for workflow history without secrets."""
    return json.dumps(
        {
            "execution_id": result.execution_id,
            "workspace": result.workspace,
            "exit_code": result.exit_code,
            "timed_out": result.timed_out,
        },
        sort_keys=True,
    )
