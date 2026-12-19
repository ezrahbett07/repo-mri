"""Knowledge and bus-factor metrics.

Definitions (documented in the report):
  ownership share  per file: the primary author's commits / total commits
  package bus factor  minimum number of authors whose combined commits cover
                     >= 50% of the package's commits (classic bus factor)
  stale owner      a file's last-touching commit is older than
                   STALE_DAYS relative to the repo's newest commit
"""
from __future__ import annotations

from datetime import datetime, timezone

from .graph import package_of

STALE_DAYS = 90.0


def _parse_iso(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def bus_factor(author_commits: dict[str, int]) -> int:
    """Smallest set of authors (by commit volume) covering >= 50% of commits."""
    total = sum(author_commits.values())
    if total == 0:
        return 0
    counts = sorted(author_commits.values(), reverse=True)
    acc = 0
    for i, c in enumerate(counts, start=1):
        acc += c
        if acc * 2 >= total:
            return i
    return len(counts)


def _as_dict(files) -> dict[str, dict]:
    """Accept a {path: stats} dict, the ingest JSON list, or the raw
    ingest.files map of FileStat dataclasses."""
    if isinstance(files, dict):
        out: dict[str, dict] = {}
        for path, f in files.items():
            out[path] = (
                {
                    "path": path,
                    "commits": f.commits,
                    "author_commits": dict(f.author_commits),
                    "last_commit": f.last_commit_iso,
                }
                if hasattr(f, "commits")
                else f
            )
        return out
    return {f["path"]: f for f in files}


def package_knowledge(files) -> list[dict]:
    """Per-package aggregation of the per-file ownership stats."""
    files = _as_dict(files)
    packages: dict[str, dict] = {}
    for path, f in files.items():
        pkg = package_of(path)
        agg = packages.setdefault(
            pkg,
            {"package": pkg, "files": 0, "commits": 0, "author_commits": {}, "last_commit": ""},
        )
        agg["files"] += 1
        agg["commits"] += f.get("commits", 0)
        for author, count in (f.get("author_commits") or {}).items():
            agg["author_commits"][author] = agg["author_commits"].get(author, 0) + count
        last = f.get("last_commit") or ""
        if last > agg["last_commit"]:
            agg["last_commit"] = last

    out = []
    for agg in packages.values():
        authors = agg["author_commits"]
        top = sorted(authors.items(), key=lambda kv: kv[1], reverse=True)
        total = max(agg["commits"], 1)
        out.append(
            {
                "package": agg["package"],
                "files": agg["files"],
                "commits": agg["commits"],
                "authors": len(authors),
                "bus_factor": bus_factor(authors),
                "top_author": top[0][0] if top else "",
                "top_share": round(top[0][1] / total, 3) if top else 0.0,
                "last_commit": agg["last_commit"],
            }
        )
    out.sort(key=lambda r: (r["bus_factor"], -r["commits"]))
    return out


def top_authors(files, limit: int = 15) -> list[dict]:
    """Repo-wide author ranking by commit-weighted file touches."""
    files = _as_dict(files)
    authors: dict[str, int] = {}
    files_touched: dict[str, int] = {}
    for path, f in files.items():
        for author, count in (f.get("author_commits") or {}).items():
            authors[author] = authors.get(author, 0) + count
            files_touched[author] = files_touched.get(author, 0) + 1
    ranked = sorted(authors.items(), key=lambda kv: kv[1], reverse=True)
    total = max(sum(authors.values()), 1)
    return [
        {
            "author": a,
            "commits": c,
            "files": files_touched[a],
            "share": round(c / total, 3),
        }
        for a, c in ranked[:limit]
    ]


def stale_owners(files, limit: int = 50) -> list[dict]:
    """Files whose last toucher hasn't committed since the repo's newest commit
    minus STALE_DAYS — 'ask this person, before the git-blame trail goes cold'."""
    files = _as_dict(files)
    newest = ""
    for f in files.values():
        last = f.get("last_commit") or ""
        if last > newest:
            newest = last
    newest_dt = _parse_iso(newest)
    if newest_dt is None:
        return []

    out = []
    for path, f in files.items():
        last_dt = _parse_iso(f.get("last_commit") or "")
        if last_dt is None:
            continue
        age_days = (newest_dt - last_dt).total_seconds() / 86400.0
        if age_days >= STALE_DAYS:
            out.append(
                {
                    "path": path,
                    "primary_author": f.get("primary_author") or "",
                    "last_author": f.get("last_author") or "",
                    "last_commit": f.get("last_commit") or "",
                    "age_days": round(age_days, 1),
                }
            )
    out.sort(key=lambda r: -r["age_days"])
    return out[:limit]


def to_json_dicts(files: dict[str, dict]) -> dict:
    return {
        "packages": package_knowledge(files),
        "top_authors": top_authors(files),
        "stale_owners": stale_owners(files),
        "bus_factor_repo": bus_factor(
            {
                a: c
                for row in top_authors(files, limit=1000)
                for a, c in ((row["author"], row["commits"]),)
            }
        ),
        "stale_days": STALE_DAYS,
    }