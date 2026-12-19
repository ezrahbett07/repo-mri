"""Compare two report.json files (schemaVersion 1).

Used by `repo-mri compare` to answer "what got worse in this PR?":
  - new / resolved import cycles
  - churn delta per file (needs the full history in both reports)
  - new / resolved dead exports
  - bus factor drop per package
  - dependency drift per manifest (new unused, new missing)
"""
from __future__ import annotations


def _cycles(report: dict) -> set[tuple[str, ...]]:
    return {tuple(sorted(c)) for c in report.get("graph", {}).get("cycles", [])}


def _dead(report: dict) -> set[tuple[str, str]]:
    return {
        (d["file"], d["export"]) for d in report.get("dead_code", {}).get("dead_exports", [])
    }


def _bus(report: dict) -> dict[str, int]:
    return {p["package"]: p["bus_factor"] for p in report.get("knowledge", {}).get("packages", [])}


def _deps(report: dict) -> dict[str, dict]:
    out = {}
    for m in report.get("dependencies", {}).get("manifests", []):
        out[m["manifest"]] = {
            "unused": set(m.get("unused") or []),
            "missing": set(m.get("missing") or []),
        }
    return out


def _file_stats(report: dict) -> dict[str, dict]:
    return {f["path"]: f for f in report.get("files", [])}


def compare_reports(base: dict, head: dict) -> dict:
    if base.get("schemaVersion") != head.get("schemaVersion"):
        raise ValueError(
            f"schema version mismatch: base={base.get('schemaVersion')} head={head.get('schemaVersion')}"
        )

    base_cycles, head_cycles = _cycles(base), _cycles(head)
    base_dead, head_dead = _dead(base), _dead(head)
    base_bus, head_bus = _bus(base), _bus(head)
    base_deps, head_deps = _deps(base), _deps(head)
    base_files, head_files = _file_stats(base), _file_stats(head)

    # churn delta per file (only files present in both)
    churn_delta = {}
    for path, hf in head_files.items():
        bf = base_files.get(path)
        if bf is None:
            churn_delta[path] = hf.get("churn", 0)
            continue
        delta = hf.get("churn", 0) - bf.get("churn", 0)
        if delta:
            churn_delta[path] = delta
    hottest = sorted(churn_delta.items(), key=lambda kv: -abs(kv[1]))[:15]

    bus_drops = [
        {"package": pkg, "from": base_bus.get(pkg), "to": bf}
        for pkg, bf in head_bus.items()
        if base_bus.get(pkg) is not None and bf < base_bus[pkg]
    ]

    dep_new_unused = {
        m: sorted(v["unused"] - (base_deps.get(m) or {}).get("unused", set()))
        for m, v in head_deps.items()
        if v["unused"] - (base_deps.get(m) or {}).get("unused", set())
    }
    dep_new_missing = {
        m: sorted(v["missing"] - (base_deps.get(m) or {}).get("missing", set()))
        for m, v in head_deps.items()
        if v["missing"] - (base_deps.get(m) or {}).get("missing", set())
    }

    base_repo, head_repo = base.get("repo", {}), head.get("repo", {})

    verdict = "CLEAN"
    if head_cycles - base_cycles:
        verdict = "NEW_CYCLES"
    elif dep_new_missing:
        verdict = "NEW_MISSING_DEPS"
    elif bus_drops:
        verdict = "BUS_FACTOR_DROP"

    return {
        "verdict": verdict,
        "commits": {
            "base": base_repo.get("commits"),
            "head": head_repo.get("commits"),
            "delta": (head_repo.get("commits") or 0) - (base_repo.get("commits") or 0),
        },
        "new_cycles": [list(c) for c in sorted(head_cycles - base_cycles)],
        "resolved_cycles": [list(c) for c in sorted(base_cycles - head_cycles)],
        "new_dead_exports": sorted(head_dead - base_dead),
        "resolved_dead_exports": sorted(base_dead - head_dead),
        "bus_factor_drops": bus_drops,
        "new_unused_deps": dep_new_unused,
        "new_missing_deps": dep_new_missing,
        "churn_delta_top": [{"path": p, "delta": d} for p, d in hottest],
    }