"""Explicitly approved, bounded test-command execution in a sandbox workspace."""

from __future__ import annotations

import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence


@dataclass(frozen=True, slots=True)
class TestExecutionResult:
    command: tuple[str, ...]
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    truncated: bool

    @property
    def passed(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    def to_dict(self) -> dict[str, object]:
        return asdict(self) | {"passed": self.passed}


def run_approved_tests(
    *,
    workspace: str | Path,
    command: Sequence[str],
    timeout_seconds: float = 300,
    max_output_chars: int = 20_000,
) -> TestExecutionResult:
    """Run an explicitly supplied argv command in a prepared sandbox workspace.

    Shell expansion is intentionally disabled. The caller must enforce human
    approval and sandbox policy before invoking this function.
    """
    root = Path(workspace).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Test workspace must be a directory")
    if not command or any(not isinstance(part, str) or not part for part in command):
        raise ValueError("Test command must be a non-empty argument sequence")
    if timeout_seconds <= 0 or max_output_chars <= 0:
        raise ValueError("Timeout and output limit must be positive")
    try:
        completed = subprocess.run(
            list(command),
            cwd=root,
            shell=False,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
        )
        stdout, stderr = completed.stdout, completed.stderr
        truncated = len(stdout) + len(stderr) > max_output_chars
        stdout = stdout[:max_output_chars]
        stderr = stderr[:max(0, max_output_chars - len(stdout))]
        return TestExecutionResult(
            tuple(command), completed.returncode, stdout, stderr, False, truncated
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        truncated = len(stdout) + len(stderr) > max_output_chars
        stdout = stdout[:max_output_chars]
        stderr = stderr[:max(0, max_output_chars - len(stdout))]
        return TestExecutionResult(tuple(command), -1, stdout, stderr, True, truncated)
