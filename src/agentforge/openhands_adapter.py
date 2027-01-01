"""Optional OpenHands DockerWorkspace adapter.

The OpenHands SDK currently requires Python 3.12+. Imports are deliberately lazy
so AgentForge core remains usable on Python 3.11 without OpenHands installed.
"""

from __future__ import annotations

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
                timed_out=result.exit_code is None,
            )
