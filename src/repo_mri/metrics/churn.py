"""Churn hotspot scoring: churn × complexity, with percentile ranks.

Definitions (all documented in the report):
  churn       = added + deleted lines over the ingested window
  complexity  = branch nodes + LOC // 50 (per file, from the analyzer)
  score       = churn * complexity
  rank        = percentile of the score within the analyzed file set
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Hotspot:
    path: str
    churn: int
    complexity: int
    commits: int
    authors: int
    score: int
    percentile: float


def score_files(files: dict[str, dict]) -> list[Hotspot]:
    """files: {path: {'churn': int, 'complexity': int, 'commits': int, 'authors': int}}"""
    entries = [
        Hotspot(
            path=path,
            churn=int(f.get("churn", 0)),
            complexity=int(f.get("complexity", 0)),
            commits=int(f.get("commits", 0)),
            authors=int(f.get("authors", 0)),
            score=int(f.get("churn", 0)) * int(f.get("complexity", 0)),
            percentile=0.0,
        )
        for path, f in files.items()
    ]
    entries.sort(key=lambda h: h.score, reverse=True)
    n = len(entries)
    for i, h in enumerate(entries):
        # i=0 (highest) -> 100th percentile
        h.percentile = 100.0 * (n - 1 - i) / max(1, n - 1) if n > 1 else 100.0
    return entries


def to_json_dict(hotspots: list[Hotspot]) -> list[dict]:
    return [
        {
            "path": h.path,
            "churn": h.churn,
            "complexity": h.complexity,
            "commits": h.commits,
            "authors": h.authors,
            "score": h.score,
            "percentile": round(h.percentile, 1),
        }
        for h in hotspots
    ]