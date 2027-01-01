"""Tests for optional OpenHands adapter compatibility guards."""

import sys

import pytest

from agentforge.isolation import SandboxConfigurationError
from agentforge.openhands_adapter import OpenHandsDockerBackend, OpenHandsUnavailableError


def test_adapter_requires_server_image():
    with pytest.raises(ValueError, match="server_image"):
        OpenHandsDockerBackend(server_image="")


def test_adapter_requires_absolute_non_root_working_directory():
    with pytest.raises(ValueError, match="working_dir"):
        OpenHandsDockerBackend(
            server_image="example/project:latest", working_dir="workspace"
        )


def test_python_311_reports_optional_sdk_incompatibility(monkeypatch):
    monkeypatch.setattr(sys, "version_info", (3, 11, 0))
    backend = OpenHandsDockerBackend(server_image="example/project:latest")
    with pytest.raises(OpenHandsUnavailableError, match="Python 3.12"):
        backend.execute_patch(
            workspace=None,
            patch="diff --git a/a b/a",
            timeout_seconds=10,
            network_enabled=True,
        )


def test_network_requires_explicit_opt_in(monkeypatch):
    monkeypatch.setattr(sys, "version_info", (3, 12, 0))
    backend = OpenHandsDockerBackend(server_image="example/project:latest")
    with pytest.raises(SandboxConfigurationError, match="network opt-in"):
        backend.execute_patch(
            workspace=None,
            patch="diff --git a/a b/a",
            timeout_seconds=10,
            network_enabled=False,
        )
