"""Validation for AgentForge role specifications."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

REQUIRED_ROLE_IDS = (
    "orchestrator",
    "researcher",
    "architect",
    "developer",
    "debugger",
    "qa",
    "security",
    "reviewer",
    "documentation",
)
LIST_FIELDS = (
    "responsibilities",
    "inputs",
    "outputs",
    "allowed_actions",
    "prohibited_actions",
    "handoffs",
    "success_criteria",
)
REQUIRED_FIELDS = ("id", "name", "mission", *LIST_FIELDS, "human_approval_required")


def _is_non_empty_string_list(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(item, str) and bool(item.strip()) for item in value)
    )


def validate_roles(directory: str | Path = "roles") -> list[str]:
    """Return validation errors for the required role specifications."""
    roles_path = Path(directory)
    if not roles_path.is_dir():
        return [f"Role directory does not exist or is not a directory: {roles_path}"]

    errors: list[str] = []
    parsed_roles: dict[str, dict[str, Any]] = {}
    seen_ids: set[str] = set()

    for role_id in REQUIRED_ROLE_IDS:
        file_path = roles_path / f"{role_id}.toml"
        if not file_path.is_file():
            errors.append(f"Missing required role file: {file_path}")
            continue

        try:
            with file_path.open("rb") as role_file:
                data = tomllib.load(role_file)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            errors.append(f"{file_path}: cannot read valid TOML ({exc})")
            continue

        role_valid = True
        for field in REQUIRED_FIELDS:
            if field not in data:
                errors.append(f"{file_path}: missing required field '{field}'")
                role_valid = False

        for field in ("id", "name", "mission"):
            if field in data and (not isinstance(data[field], str) or not data[field].strip()):
                errors.append(f"{file_path}: '{field}' must be a non-empty string")
                role_valid = False

        for field in LIST_FIELDS:
            if field in data and not _is_non_empty_string_list(data[field]):
                errors.append(
                    f"{file_path}: '{field}' must be a non-empty list of non-empty strings"
                )
                role_valid = False

        if "human_approval_required" in data and not isinstance(
            data["human_approval_required"], bool
        ):
            errors.append(f"{file_path}: 'human_approval_required' must be a boolean")
            role_valid = False

        if isinstance(data.get("id"), str):
            actual_id = data["id"]
            if actual_id in seen_ids:
                errors.append(f"{file_path}: duplicate role id '{actual_id}'")
                role_valid = False
            else:
                seen_ids.add(actual_id)
            if actual_id != role_id:
                errors.append(f"{file_path}: id must match filename stem '{role_id}'")
                role_valid = False

        if role_valid:
            parsed_roles[role_id] = data

    known_ids = set(REQUIRED_ROLE_IDS)
    for role_id, data in parsed_roles.items():
        for target in data["handoffs"]:
            if target not in known_ids:
                errors.append(
                    f"{roles_path / (role_id + '.toml')}: unknown handoff target '{target}'"
                )

    return errors



def load_role_prompt(role_id: str, directory: str | Path = "roles") -> str:
    """Load the authoritative system prompt from a validated role TOML file."""
    if role_id not in REQUIRED_ROLE_IDS:
        raise ValueError(f"Unknown role id: {role_id}")
    file_path = Path(directory) / f"{role_id}.toml"
    try:
        with file_path.open("rb") as role_file:
            data = tomllib.load(role_file)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"Cannot load role specification {file_path}") from exc
    prompt = data.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError(f"Role specification {file_path} requires a non-empty prompt")
    return prompt.strip()
