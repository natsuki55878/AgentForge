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
    (tmp_path / "profile.py").write_text("def load_profile(): return 'profile'", encoding="utf-8")

    context = collect_repository_context(tmp_path, query="payment retry", max_files=1)

    assert len(context.files) == 1
    assert context.files[0][0] == "payment.py"


def test_context_rejects_missing_repository(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist"
    try:
        collect_repository_context(missing)
    except ValueError as exc:
        assert "Cannot access repository directory" in str(exc)
    else:
        raise AssertionError("expected missing repository rejection")


def test_context_reports_unreadable_root_even_when_running_as_root(
    tmp_path: Path, monkeypatch
) -> None:
    import agentforge.repository_context as repository_context

    real_scandir = repository_context.os.scandir

    def denied_scandir(path):
        if Path(path) == tmp_path:
            raise PermissionError("mocked root denial")
        return real_scandir(path)

    monkeypatch.setattr(repository_context.os, "scandir", denied_scandir)
    try:
        collect_repository_context(tmp_path)
    except repository_context.RepositoryContextError as exc:
        assert "Cannot access repository directory" in str(exc)
        assert "mocked root denial" in str(exc)
    else:
        raise AssertionError("expected unreadable root rejection")


def test_context_counts_unreadable_subfolders(
    tmp_path: Path, monkeypatch
) -> None:
    import agentforge.repository_context as repository_context

    (tmp_path / "readable.py").write_text("print('visible')", encoding="utf-8")
    real_walk = repository_context.os.walk

    def walk_with_denied_subfolder(*args, **kwargs):
        onerror = kwargs.get("onerror")
        assert onerror is not None
        onerror(PermissionError(13, "mocked subfolder denial", str(tmp_path / "private")))
        yield from real_walk(*args, **kwargs)

    monkeypatch.setattr(repository_context.os, "walk", walk_with_denied_subfolder)
    context = collect_repository_context(tmp_path)

    assert context.unreadable_dirs == 1
    assert "1 unreadable directories" in context.render()
    assert "visible" in context.render()


def test_context_rejects_empty_repository(tmp_path: Path) -> None:
    try:
        collect_repository_context(tmp_path)
    except ValueError as exc:
        assert "No readable repository files found" in str(exc)
    else:
        raise AssertionError("expected empty repository rejection")
