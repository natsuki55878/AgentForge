from agentforge.cli import build_parser, main


def test_version_flag(capsys) -> None:
    parser = build_parser()

    try:
        parser.parse_args(["--version"])
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("--version should exit")

    assert capsys.readouterr().out.strip() == "agentforge 0.1.0"


def test_help_includes_project_description(capsys) -> None:
    parser = build_parser()

    try:
        parser.parse_args(["--help"])
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("--help should exit")

    assert "multi-agent software engineering" in capsys.readouterr().out


def test_validate_command_passes_for_valid_roles(capsys) -> None:
    assert main(["validate", "roles"]) == 0
    assert "all 9 required role specifications are valid" in capsys.readouterr().out


def test_validate_command_fails_for_missing_directory(capsys) -> None:
    assert main(["validate", "missing-roles"]) == 1
    assert "Role validation failed" in capsys.readouterr().out
