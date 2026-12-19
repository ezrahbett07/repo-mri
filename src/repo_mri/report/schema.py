"""report.json schema v1. Stable across versions; consumers may rely on it."""
from __future__ import annotations

SCHEMA_VERSION = 1


def build_report(
    *,
    repo_name: str,
    ingest: dict,
    python_files: dict[str, dict],
    hotspots: list[dict],
    analyzer_notes: list[str],
    graph: dict | None = None,
    knowledge: dict | None = None,
    deadcode: dict | None = None,
    unused_deps: dict | None = None,
) -> dict:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "repo": {
            "name": repo_name,
            "commits": ingest["commit_count"],
            "authors": ingest["authors"],
            "since": ingest.get("since"),
        },
        "files": ingest["files"],
        "python_analysis": python_files,
        "metrics": {
            "churn_hotspots": hotspots,
        },
        "graph": graph or {"package_edges": [], "cycles": []},
        "knowledge": knowledge or {"packages": [], "top_authors": [], "stale_owners": []},
        "dead_code": deadcode or {"dead_exports": [], "stats": {}},
        "dependencies": unused_deps or {"manifests": [], "total_unused": 0, "total_missing": 0},
        "analyzer": {
            "modes": {
                "python": "ast (accurate)",
                "typescript": "regex + tsconfig paths (precision/recall tested)",
            },
            "notes": analyzer_notes,
        },
    }