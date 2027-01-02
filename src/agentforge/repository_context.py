"""Bounded, secret-aware repository context collection."""

from __future__ import annotations

import dataclasses
import fnmatch
import os
import re
import stat
from pathlib import Path

DEFAULT_EXCLUDES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}
SECRET_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".npmrc",
    ".pypirc",
    "id_rsa",
    "id_ed25519",
    "credentials",
    "secrets.json",
}
SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keystore"}
SECRET_FRAGMENTS = ("secret", "credential", "token", "password", "private_key")
QUERY_STOPWORDS = {"the", "and", "for", "with", "from", "into", "fix", "bug", "issue"}


class RepositoryContextError(ValueError):
    """Raised when repository context cannot be collected safely."""


@dataclasses.dataclass(frozen=True, slots=True)
class RepositoryContext:
    root: str
    files: tuple[tuple[str, str], ...]
    skipped: int
    total_chars: int
    unreadable_dirs: int = 0

    def render(self) -> str:
        sections = [f"Repository root: {self.root}"]
        for name, content in self.files:
            sections.append(f"\n--- {name} ---\n{content}")
        sections.append(
            f"\nContext limits: {len(self.files)} files, {self.total_chars} characters; "
            f"{self.skipped} files skipped; {self.unreadable_dirs} unreadable directories."
        )
        return "\n".join(sections)


def _is_secret(path: Path) -> bool:
    name = path.name.lower()
    return (
        name in SECRET_NAMES
        or name.startswith(".env.")
        or path.suffix.lower() in SECRET_SUFFIXES
        or any(fragment in name for fragment in SECRET_FRAGMENTS)
    )


def _ignored(relative: str, patterns: list[str]) -> bool:
    parts = Path(relative).parts
    if any(part in DEFAULT_EXCLUDES for part in parts):
        return True
    return any(
        fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(Path(relative).name, pattern)
        for pattern in patterns
    )


def collect_repository_context(
    repository: str | Path,
    *,
    query: str = "",
    max_files: int = 40,
    max_file_chars: int = 12_000,
    max_total_chars: int = 80_000,
    max_scan_files: int = 2_000,
) -> RepositoryContext:
    """Read task-relevant, bounded UTF-8 context without following symlinks or reading secrets."""
    try:
        root = Path(repository).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise RepositoryContextError("Repository path must be a directory")
        # Probe the root explicitly: os.walk otherwise hides root listing failures.
        with os.scandir(root):
            pass
    except RepositoryContextError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise RepositoryContextError(
            f"Cannot access repository directory {repository!s}: {exc}"
        ) from exc
    if min(max_files, max_file_chars, max_total_chars, max_scan_files) <= 0:
        raise RepositoryContextError("Repository context limits must be positive")

    terms = {
        term.lower()
        for term in re.findall(r"[a-zA-Z][a-zA-Z0-9_]{2,}", query)
        if term.lower() not in QUERY_STOPWORDS
    }
    patterns: list[str] = []
    ignore_file = root / ".gitignore"
    try:
        ignore_mode = ignore_file.lstat().st_mode
    except FileNotFoundError:
        ignore_mode = None
    except OSError as exc:
        raise RepositoryContextError(f"Cannot inspect repository .gitignore: {exc}") from exc
    if ignore_mode is not None and stat.S_ISREG(ignore_mode):
        try:
            lines = ignore_file.read_text(encoding="utf-8").splitlines()
            patterns = [
                line.strip().lstrip("/")
                for line in lines
                if line.strip() and not line.lstrip().startswith("#")
            ]
        except (OSError, UnicodeError) as exc:
            raise RepositoryContextError(f"Cannot read repository .gitignore: {exc}") from exc

    candidates: list[tuple[int, str, str]] = []
    skipped = 0
    scanned = 0
    scan_limit_reached = False
    unreadable_dirs = 0

    def _walk_error(error: OSError) -> None:
        nonlocal unreadable_dirs
        unreadable_dirs += 1

    for current, dirs, files in os.walk(root, followlinks=False, onerror=_walk_error):
        current_path = Path(current)
        dirs[:] = [
            item
            for item in dirs
            if item not in DEFAULT_EXCLUDES
            and not (current_path / item).is_symlink()
            and not _ignored((current_path / item).relative_to(root).as_posix(), patterns)
        ]
        for filename in sorted(files):
            scanned += 1
            if scanned > max_scan_files:
                skipped += 1
                scan_limit_reached = True
                break
            path = current_path / filename
            relative = path.relative_to(root).as_posix()
            if path.is_symlink() or _is_secret(path) or _ignored(relative, patterns):
                skipped += 1
                continue
            try:
                if path.stat().st_size > max_file_chars * 4:
                    skipped += 1
                    continue
                content = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                skipped += 1
                continue
            if "\x00" in content:
                skipped += 1
                continue
            content = content[:max_file_chars]
            searchable = f"{relative}\n{content}".lower()
            score = sum(term in relative.lower() for term in terms) * 4
            score += sum(term in searchable for term in terms)
            if relative in {"README.md", "pyproject.toml", "package.json"}:
                score += 1
            candidates.append((score, relative, content))
        if scan_limit_reached:
            break

    candidates.sort(key=lambda item: (-item[0], item[1]))
    selected: list[tuple[str, str]] = []
    total = 0
    for _, relative, content in candidates:
        if len(selected) >= max_files or total >= max_total_chars:
            skipped += 1
            continue
        remaining = max_total_chars - total
        content = content[:remaining]
        if not content:
            skipped += 1
            continue
        selected.append((relative, content))
        total += len(content)
    if not selected:
        detail = f"; {unreadable_dirs} subfolder(s) could not be read" if unreadable_dirs else ""
        raise RepositoryContextError(
            f"No readable repository files found in {root}{detail}. "
            "Check directory permissions and repository contents."
        )

    return RepositoryContext(str(root), tuple(selected), skipped, total, unreadable_dirs)
