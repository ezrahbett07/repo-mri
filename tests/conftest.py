"""Shared fixtures: build throwaway git repos with known content."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {args} failed: {proc.stderr}")
    return proc.stdout


def make_repo(files: dict[str, str], commits: list[dict] | None = None) -> Path:
    """Create a temp repo. `commits` entries: {files: {path: content}, author: 'A <a@x>'}"""
    repo = Path(tempfile.mkdtemp(prefix="repo_mri_fix_"))
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test")

    if commits is None:
        # one commit per file
        for path, content in files.items():
            _write(repo, path, content)
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", f"add {path}")
    else:
        for i, commit in enumerate(commits):
            for path, content in commit["files"].items():
                _write(repo, path, content)
            git(repo, "add", "-A")
            env = {
                "GIT_AUTHOR_NAME": commit.get("author", "Test"),
                "GIT_AUTHOR_EMAIL": commit.get("email", "test@example.com"),
                "GIT_COMMITTER_NAME": commit.get("author", "Test"),
                "GIT_COMMITTER_EMAIL": commit.get("email", "test@example.com"),
            }
            subprocess.run(
                ["git", "-C", str(repo), "commit", "-q", "-m", commit.get("message", f"c{i}")],
                env={**__import__("os").environ, **env},
                capture_output=True,
            )
    return repo


def _write(repo: Path, path: str, content: str) -> None:
    full = repo / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content, encoding="utf-8")


SAMPLE_PY = '''"""Sample module."""
import os
import json as j
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections import OrderedDict

from . import sibling
from .rel import thing

MAX = 10  # exported constant
_private = 1


def public_fn(a, b=1):
    """doc"""
    if a > b and b > 0:
        for i in range(3):
            if i:
                pass
        return a
    try:
        return a / b
    except ZeroDivisionError:
        return None


class Public:
    pass


def __all__():
    pass
'''