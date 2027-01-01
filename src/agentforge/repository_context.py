"""Bounded, secret-aware repository context collection."""

from __future__ import annotations

import dataclasses
import fnmatch
import os
import re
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


@dataclasses.dataclass(frozen=True, slots=True)
class RepositoryContext:
    root: str
    files: tuple[tuple[str, str], ...]
    skipped: int
    total_chars: int

    def render(self) -> str:
        sections = [f"Repository root: {self.root}"]
        for name, content in self.files:
            sections.append(f"\n--- {name} ---\n{content}")
        sections.append(
            f"\nContext limits: {len(self.files)} files, {self.total_chars} characters; "
            f"{self.skipped} files skipped."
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
    root = Path(repository).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Repository path must be a directory")
    if min(max_files, max_file_chars, max_total_chars, max_scan_files) <= 0:
        raise ValueError("Repository context limits must be positive")

    terms = {
        term.lower()
        for term in re.findall(r"[a-zA-Z][a-zA-Z0-9_]{2,}", query)
        if term.lower() not in QUERY_STOPWORDS
    }
    patterns: list[str] = []
    ignore_file = root / ".gitignore"
    if ignore_file.is_file() and not ignore_file.is_symlink():
        try:
            lines = ignore_file.read_text(encoding="utf-8").splitlines()
            patterns = [
                line.strip().lstrip("/")
                for line in lines
                if line.strip() and not line.lstrip().startswith("#")
            ]
        except (OSError, UnicodeError):
            patterns = []

    candidates: list[tuple[int, str, str]] = []
    skipped = 0
    scanned = 0
    scan_limit_reached = False
    for current, dirs, files in os.walk(root, followlinks=False):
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
    skipped += max(0, len(candidates) - len(selected))
    return RepositoryContext(str(root), tuple(selected), skipped, total)
