from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path


class GitError(RuntimeError):
    pass


@dataclass
class FileStat:
    path: str
    added: int = 0
    deleted: int = 0
    commits: int = 0
    authors: set[str] = field(default_factory=set)
    author_commits: dict[str, int] = field(default_factory=dict)
    first_seen_iso: str = ""
    last_commit_iso: str = ""
    last_author: str = ""

    @property
    def churn(self) -> int:
        return self.added + self.deleted

    @property
    def primary_author(self) -> str:
        if not self.author_commits:
            return ""
        return max(self.author_commits.items(), key=lambda kv: kv[1])[0]

    @property
    def primary_share(self) -> float:
        if not self.author_commits or self.commits == 0:
            return 0.0
        return max(self.author_commits.values()) / self.commits


@dataclass
class IngestResult:
    repo: str
    commit_count: int
    authors: dict[str, str]  # email -> name
    files: dict[str, FileStat]
    since: str | None
    until: str | None

    def to_json_dict(self) -> dict:
        return {
            "repo": self.repo,
            "commit_count": self.commit_count,
            "since": self.since,
            "until": self.until,
            "authors": [{"email": e, "name": n} for e, n in sorted(self.authors.items())],
            "files": [
                {
                    "path": s.path,
                    "added": s.added,
                    "deleted": s.deleted,
                    "churn": s.churn,
                    "commits": s.commits,
                    "author_count": len(s.authors),
                    "authors": sorted(s.authors),
                    "author_commits": dict(sorted(s.author_commits.items())),
                    "primary_author": s.primary_author,
                    "primary_share": round(s.primary_share, 3),
                    "first_seen": s.first_seen_iso,
                    "last_commit": s.last_commit_iso,
                    "last_author": s.last_author,
                }
                for s in sorted(self.files.values(), key=lambda f: f.path)
            ],
        }


def _run_git(repo: Path, args: list[str]) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise GitError(proc.stderr.strip() or f"git {' '.join(args)} failed")
    return proc.stdout


def ingest(repo: Path, since: str | None = None, max_commits: int | None = None) -> IngestResult:
    """Walk git history and aggregate per-file churn/ownership stats.

    Uses --no-renames so a rename appears as delete+add (documented behavior;
    rename detection would need a similarity threshold and is out of scope).
    """
    repo = repo.resolve()
    if not (repo / ".git").exists() and not _is_bare(repo):
        raise GitError(f"not a git repository: {repo}")

    args = [
        "log",
        "--no-renames",
        "--numstat",
        "--format=%H|%an|%ae|%aI",
        "--no-merges",
    ]
    if since:
        args.append(f"--since={since}")
    if max_commits:
        args.append(f"--max-count={int(max_commits)}")

    out = _run_git(repo, args)

    files: dict[str, FileStat] = {}
    authors: dict[str, str] = {}
    commit_count = 0

    def stat_for(path: str) -> FileStat:
        if path not in files:
            files[path] = FileStat(path=path)
        return files[path]

    current: tuple[str, str, str] | None = None  # (name, email, date)
    for line in out.split("\n"):
        if not line.strip():
            continue
        if "|" in line and line.count("|") == 3 and not line.startswith(":"):
            parts = line.split("|")
            if len(parts) == 4:
                current = (parts[1], parts[2], parts[3])
                authors[parts[2]] = parts[1]
                commit_count += 1
            continue
        # numstat line: added \t deleted \t path
        pieces = line.split("\t")
        if len(pieces) != 3 or current is None:
            continue
        added_s, deleted_s, path = pieces
        try:
            added = int(added_s) if added_s != "-" else 0
            deleted = int(deleted_s) if deleted_s != "-" else 0
        except ValueError:
            continue
        if not path or path == "/dev/null":
            continue
        fs = stat_for(path)
        fs.added += added
        fs.deleted += deleted
        fs.commits += 1
        fs.authors.add(current[1])
        fs.author_commits[current[1]] = fs.author_commits.get(current[1], 0) + 1
        # git log walks newest -> oldest: the first touch is the newest
        # commit, and each later touch is older.
        if not fs.last_commit_iso:
            fs.last_commit_iso = current[2]
            fs.last_author = current[1]
        fs.first_seen_iso = current[2]

    return IngestResult(
        repo=repo.name,
        commit_count=commit_count,
        authors=authors,
        files=files,
        since=since,
        until=None,
    )


def _is_bare(repo: Path) -> bool:
    out = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--is-bare-repository"],
        capture_output=True,
        text=True,
    )
    return out.returncode == 0 and out.stdout.strip() == "true"