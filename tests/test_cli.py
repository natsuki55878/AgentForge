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


def test_task_add_and_list_commands_use_persistent_database(tmp_path, capsys) -> None:
    database = tmp_path / "tasks.db"

    assert main(["task", "--database", str(database), "add", "Ship feature"]) == 0
    created = capsys.readouterr().out
    assert "Created task" in created
    assert "Ship feature" in created

    assert main(["task", "--database", str(database), "list"]) == 0
    listed = capsys.readouterr().out
    assert "Ship feature" in listed
    assert "[pending]" in listed


def test_task_ready_command_reports_empty_store(tmp_path, capsys) -> None:
    assert main(["task", "--database", str(tmp_path / "tasks.db"), "ready"]) == 0
    assert "No tasks are ready" in capsys.readouterr().out


def test_task_show_reports_missing_id(tmp_path, capsys) -> None:
    assert main(["task", "--database", str(tmp_path / "tasks.db"), "show", "missing"]) == 1
    assert "Task not found" in capsys.readouterr().out


def test_approval_commands_create_reviewable_requests(tmp_path, capsys) -> None:
    database = str(tmp_path / "approvals.db")
    from agentforge.approval_store import ApprovalStore

    with ApprovalStore(database) as store:
        request = store.create_request("run_tests", "Run unit tests", {"suite": "unit"})

    assert main(["approval", "--database", database, "list", "--pending"]) == 0
    assert request.id in capsys.readouterr().out

    assert main(["approval", "--database", database, "show", request.id]) == 0
    assert "run_tests" in capsys.readouterr().out

    assert (
        main(["approval", "--database", database, "approve", request.id, "--note", "Reviewed"]) == 0
    )
    assert "approved" in capsys.readouterr().out

    assert main(["approval", "--database", database, "reject", request.id]) == 1
    assert "already approved" in capsys.readouterr().out


def test_approval_cli_reports_unknown_request(tmp_path, capsys) -> None:
    assert main(["approval", "--database", str(tmp_path / "approvals.db"), "show", "missing"]) == 1
    assert "Approval request not found" in capsys.readouterr().out


def test_workflow_cli_requires_model_name(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.delenv("AGENTFORGE_MODEL", raising=False)
    assert main(["workflow", "run", "--database", str(tmp_path / "workflow.db"), "Fix a bug"]) == 2
    assert "AGENTFORGE_MODEL" in capsys.readouterr().out


def test_workflow_resume_requires_model_name(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.delenv("AGENTFORGE_MODEL", raising=False)
    result = main(
        [
            "workflow",
            "resume",
            "run-id",
            "--database",
            str(tmp_path / "workflow.db"),
        ]
    )
    assert result == 2
    assert "AGENTFORGE_MODEL" in capsys.readouterr().out


def test_evaluate_cli_runs_offline_and_writes_report(tmp_path, capsys) -> None:
    import json

    destination = tmp_path / "benchmark-results.json"
    assert main(["evaluate", "--suite", "core", "--output", str(destination)]) == 0
    output = capsys.readouterr().out
    assert "12/12 passed" in output
    report = json.loads(destination.read_text(encoding="utf-8"))
    assert report["mode"] == "deterministic_scripted_model"
    assert report["summary"]["failed"] == 0



def test_workflow_inspection_commands_report_missing_runs(tmp_path, capsys):
    database = str(tmp_path / "inspection.db")
    assert main(["workflow", "show", "missing", "--database", database]) == 1
    assert "Workflow lookup failed" in capsys.readouterr().out

    assert main(["workflow", "events", "missing", "--database", database]) == 1
    assert "Workflow event lookup failed" in capsys.readouterr().out


def test_workflow_recover_requires_model_name(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("AGENTFORGE_MODEL", raising=False)
    result = main(
        [
            "workflow",
            "recover",
            "run-id",
            "--database",
            str(tmp_path / "recover.db"),
        ]
    )
    assert result == 2
    assert "AGENTFORGE_MODEL" in capsys.readouterr().out
