"""Optional OpenHands DockerWorkspace adapter.

The OpenHands SDK currently requires Python 3.12+. Imports are deliberately lazy
so AgentForge core remains usable on Python 3.11 without OpenHands installed.
"""

from __future__ import annotations

import shlex
import sys
import uuid

from agentforge.isolation import ExecutionResult, SandboxConfigurationError


class OpenHandsUnavailableError(RuntimeError):
    """Raised when the optional OpenHands Docker integration is unavailable."""


class OpenHandsDockerBackend:
    """Apply an approved patch in a disposable OpenHands Docker workspace.

    The configured image must contain a checkout of the target project under
    working_dir. No host repository directory or host volume is mounted.
    """

    def __init__(
        self,
        *,
        server_image: str,
        platform: str = "linux/amd64",
        working_dir: str = "/workspace",
    ) -> None:
        if not server_image.strip():
            raise ValueError("server_image must be a non-empty image reference")
        if not working_dir.startswith("/") or working_dir == "/":
            raise ValueError("working_dir must be an absolute non-root container path")
        self.server_image = server_image
        self.platform = platform
        self.working_dir = working_dir

    def execute_patch(
        self,
        *,
        workspace,
        patch: str,
        timeout_seconds: float,
        network_enabled: bool,
    ) -> ExecutionResult:
        if sys.version_info < (3, 12):
            raise OpenHandsUnavailableError(
                "OpenHands SDK integration requires Python 3.12 or newer; "
                "AgentForge core remains supported on Python 3.11."
            )
        if not network_enabled:
            raise SandboxConfigurationError(
                "OpenHands DockerWorkspace uses Docker networking for its agent "
                "server. This adapter requires explicit network opt-in; enforce "
                "egress restrictions separately at the Docker host or firewall."
            )
        try:
            from openhands.workspace import DockerWorkspace
        except ImportError as exc:
            raise OpenHandsUnavailableError(
                "Install AgentForge with the 'openhands' extra on Python 3.12+."
            ) from exc

        patch_path = f"/tmp/agentforge-{uuid.uuid4().hex}.patch"
        with DockerWorkspace(
            server_image=self.server_image,
            platform=self.platform,
            working_dir=self.working_dir,
            public=False,
            volumes=[],
            forward_env=[],
            extra_ports=False,
            enable_gpu=False,
        ) as docker_workspace:
            upload = docker_workspace.file_upload(
                source_path=patch.encode("utf-8"),
                destination_path=patch_path,
            )
            if not upload.success:
                raise RuntimeError("OpenHands could not upload the approved patch")
            command = f"git apply --check {patch_path} && git apply {patch_path}"
            result = docker_workspace.execute_command(
                command,
                cwd=self.working_dir,
                timeout=timeout_seconds,
            )
            return ExecutionResult(
                execution_id=uuid.uuid4().hex,
                workspace=self.working_dir,
                exit_code=result.exit_code,
                stdout=result.stdout,
                stderr=result.stderr,
                timed_out=result.timeout_occurred,
            )

    def execute_tests(
        self,
        *,
        workspace: str,
        command,
        timeout_seconds: float,
        max_output_chars: int,
        network_enabled: bool,
    ):
        """Run an approved argv test command in a prepared disposable Docker image."""
        if sys.version_info < (3, 12):
            raise OpenHandsUnavailableError(
                "OpenHands SDK integration requires Python 3.12 or newer."
            )
        if not network_enabled:
            raise SandboxConfigurationError(
                "OpenHands test execution requires explicit network opt-in; enforce egress "
                "restrictions separately at the Docker host or firewall."
            )
        if not self.working_dir or workspace != self.working_dir:
            raise SandboxConfigurationError(
                "Test workspace must exactly match the configured container working directory"
            )
        if not command or any(not isinstance(part, str) or not part for part in command):
            raise ValueError("command must be a non-empty argument sequence")
        if timeout_seconds <= 0 or max_output_chars <= 0:
            raise ValueError("Timeout and output limit must be positive")
        try:
            from openhands.workspace import DockerWorkspace
        except ImportError as exc:
            raise OpenHandsUnavailableError(
                "Install AgentForge with the 'openhands' extra on Python 3.12+."
            ) from exc

        from agentforge.test_runner import TestExecutionResult

        with DockerWorkspace(
            server_image=self.server_image,
            platform=self.platform,
            working_dir=self.working_dir,
            public=False,
            volumes=[],
            forward_env=[],
            extra_ports=False,
            enable_gpu=False,
        ) as docker_workspace:
            result = docker_workspace.execute_command(
                shlex.join(list(command)),
                cwd=self.working_dir,
                timeout=timeout_seconds,
            )
        stdout = result.stdout or ""
        stderr = result.stderr or ""
        truncated = len(stdout) + len(stderr) > max_output_chars
        stdout = stdout[:max_output_chars]
        stderr = stderr[: max(0, max_output_chars - len(stdout))]
        return TestExecutionResult(
            command=tuple(command),
            exit_code=result.exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=result.timeout_occurred,
            truncated=truncated,
        )


    def execute_patch_and_tests(
        self,
        *,
        workspace: str,
        patch: str,
        command,
        timeout_seconds: float,
        max_output_chars: int,
        network_enabled: bool,
    ):
        """Apply the approved patch and run tests in one disposable Docker workspace."""
        if sys.version_info < (3, 12):
            raise OpenHandsUnavailableError(
                "OpenHands SDK integration requires Python 3.12 or newer."
            )
        if not network_enabled:
            raise SandboxConfigurationError(
                "OpenHands patch-and-test execution requires explicit network opt-in; "
                "enforce egress restrictions separately at the Docker host or firewall."
            )
        if workspace != self.working_dir:
            raise SandboxConfigurationError(
                "Workspace must exactly match the configured container working directory"
            )
        if (
            not patch.strip()
            or not command
            or any(not isinstance(part, str) or not part for part in command)
        ):
            raise ValueError("A non-empty patch and test command are required")
        if timeout_seconds <= 0 or max_output_chars <= 0:
            raise ValueError("Timeout and output limit must be positive")
        try:
            from openhands.workspace import DockerWorkspace
        except ImportError as exc:
            raise OpenHandsUnavailableError(
                "Install AgentForge with the 'openhands' extra on Python 3.12+."
            ) from exc

        from agentforge.test_runner import TestExecutionResult

        patch_path = f"/tmp/agentforge-{uuid.uuid4().hex}.patch"
        with DockerWorkspace(
            server_image=self.server_image,
            platform=self.platform,
            working_dir=self.working_dir,
            public=False,
            volumes=[],
            forward_env=[],
            extra_ports=False,
            enable_gpu=False,
        ) as docker_workspace:
            upload = docker_workspace.file_upload(
                source_path=patch.encode("utf-8"),
                destination_path=patch_path,
            )
            if not upload.success:
                raise RuntimeError("OpenHands could not upload the approved patch")
            apply_command = (
                shlex.join(["git", "apply", "--check", patch_path])
                + " && "
                + shlex.join(["git", "apply", patch_path])
            )
            applied = docker_workspace.execute_command(
                apply_command,
                cwd=self.working_dir,
                timeout=timeout_seconds,
            )
            if applied.exit_code != 0 or applied.timeout_occurred:
                stdout = applied.stdout or ""
                stderr = applied.stderr or ""
                truncated = len(stdout) + len(stderr) > max_output_chars
                stdout = stdout[:max_output_chars]
                stderr = stderr[: max(0, max_output_chars - len(stdout))]
                return TestExecutionResult(
                    tuple(command),
                    applied.exit_code,
                    stdout,
                    stderr,
                    applied.timeout_occurred,
                    truncated,
                    patch_applied=False,
                    tests_executed=False,
                )
            tested = docker_workspace.execute_command(
                shlex.join(list(command)),
                cwd=self.working_dir,
                timeout=timeout_seconds,
            )
        stdout = tested.stdout or ""
        stderr = tested.stderr or ""
        truncated = len(stdout) + len(stderr) > max_output_chars
        stdout = stdout[:max_output_chars]
        stderr = stderr[: max(0, max_output_chars - len(stdout))]
        return TestExecutionResult(
            tuple(command),
            tested.exit_code,
            stdout,
            stderr,
            tested.timeout_occurred,
            truncated,
            patch_applied=True,
            tests_executed=True,
        )
