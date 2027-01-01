from pathlib import Path

from agentforge.validation import REQUIRED_ROLE_IDS, validate_roles


def _valid_role(role_id: str) -> str:
    return f"""
id = "{role_id}"
name = "Test role"
mission = "Complete the assigned test task."
responsibilities = ["Inspect the task"]
inputs = ["Task"]
outputs = ["Report"]
allowed_actions = ["Read files"]
prohibited_actions = ["Expose secrets"]
handoffs = ["orchestrator"]
success_criteria = ["Evidence is recorded"]
human_approval_required = false
"""


def _write_roles(directory: Path) -> None:
    directory.mkdir()
    for role_id in REQUIRED_ROLE_IDS:
        (directory / f"{role_id}.toml").write_text(
            _valid_role(role_id), encoding="utf-8"
        )


def test_all_nine_role_specs_validate(tmp_path: Path) -> None:
    roles_dir = tmp_path / "roles"
    _write_roles(roles_dir)

    assert validate_roles(roles_dir) == []


def test_missing_role_is_reported(tmp_path: Path) -> None:
    roles_dir = tmp_path / "roles"
    _write_roles(roles_dir)
    (roles_dir / "qa.toml").unlink()

    errors = validate_roles(roles_dir)

    assert any("Missing required role file" in error for error in errors)


def test_malformed_toml_is_reported(tmp_path: Path) -> None:
    roles_dir = tmp_path / "roles"
    _write_roles(roles_dir)
    (roles_dir / "qa.toml").write_text('id = "qa"\nname = [', encoding="utf-8")

    errors = validate_roles(roles_dir)

    assert any("cannot read valid TOML" in error for error in errors)


def test_missing_field_is_reported(tmp_path: Path) -> None:
    roles_dir = tmp_path / "roles"
    _write_roles(roles_dir)
    (roles_dir / "qa.toml").write_text('id = "qa"\n', encoding="utf-8")

    errors = validate_roles(roles_dir)

    assert any("missing required field 'mission'" in error for error in errors)


def test_duplicate_role_id_is_reported(tmp_path: Path) -> None:
    roles_dir = tmp_path / "roles"
    _write_roles(roles_dir)
    content = _valid_role("developer")
    (roles_dir / "qa.toml").write_text(content, encoding="utf-8")

    errors = validate_roles(roles_dir)

    assert any("duplicate role id 'developer'" in error for error in errors)


def test_invalid_handoff_is_reported(tmp_path: Path) -> None:
    roles_dir = tmp_path / "roles"
    _write_roles(roles_dir)
    content = _valid_role("qa").replace('handoffs = ["orchestrator"]', 'handoffs = ["ghost"]')
    (roles_dir / "qa.toml").write_text(content, encoding="utf-8")

    errors = validate_roles(roles_dir)

    assert any("unknown handoff target 'ghost'" in error for error in errors)


def test_non_boolean_approval_setting_is_reported(tmp_path: Path) -> None:
    roles_dir = tmp_path / "roles"
    _write_roles(roles_dir)
    content = _valid_role("qa").replace(
        "human_approval_required = false", 'human_approval_required = "no"'
    )
    (roles_dir / "qa.toml").write_text(content, encoding="utf-8")

    errors = validate_roles(roles_dir)

    assert any("'human_approval_required' must be a boolean" in error for error in errors)


def test_missing_directory_is_reported(tmp_path: Path) -> None:
    errors = validate_roles(tmp_path / "missing")

    assert "Role directory does not exist or is not a directory: " in errors[0]
