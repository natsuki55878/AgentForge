from pathlib import Path

from agentforge.repository_context import collect_repository_context


def test_context_reads_source_and_skips_secrets_and_gitignored(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / ".env").write_text("API_KEY=do-not-send", encoding="utf-8")
    (tmp_path / "credentials.json").write_text('{"token":"private"}', encoding="utf-8")
    (tmp_path / "ignored.log").write_text("ignore me", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("*.log\n", encoding="utf-8")

    context = collect_repository_context(tmp_path)

    rendered = context.render()
    assert "src/app.py" in rendered
    assert "print('hello')" in rendered
    assert "do-not-send" not in rendered
    assert "private" not in rendered
    assert "ignore me" not in rendered
    assert context.skipped >= 3


def test_context_enforces_file_and_total_size_limits(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("a" * 100, encoding="utf-8")
    (tmp_path / "b.py").write_text("b" * 100, encoding="utf-8")

    context = collect_repository_context(
        tmp_path, max_files=1, max_file_chars=30, max_total_chars=20
    )

    assert len(context.files) == 1
    assert context.total_chars == 20
    assert len(context.files[0][1]) == 20


def test_context_does_not_follow_symlinks(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-agentforge.txt"
    outside.write_text("outside data", encoding="utf-8")
    (tmp_path / "linked.txt").symlink_to(outside)

    context = collect_repository_context(tmp_path)

    assert "outside data" not in context.render()
    assert context.skipped == 1


def test_context_rejects_non_directory(tmp_path: Path) -> None:
    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    try:
        collect_repository_context(file_path)
    except ValueError as exc:
        assert "directory" in str(exc)
    else:
        raise AssertionError("expected non-directory rejection")



def test_context_prioritizes_files_matching_task_query(tmp_path: Path) -> None:
    (tmp_path / "payment.py").write_text(
        "def retry_payment(): return 'payment retry'", encoding="utf-8"
    )
    (tmp_path / "profile.py").write_text(
        "def load_profile(): return 'profile'", encoding="utf-8"
    )

    context = collect_repository_context(
        tmp_path, query="payment retry", max_files=1
    )

    assert len(context.files) == 1
    assert context.files[0][0] == "payment.py"
