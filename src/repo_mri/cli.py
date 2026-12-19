"""repo-mri CLI.

Usage:
  repo-mri scan <path> [--out report.html] [--json report.json]
                 [--since YYYY-MM-DD] [--max-commits N] [--no-python]
  repo-mri compare --base base.json --head head.json [--out diff.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .analyzers import manifests, python_ast, ts_regex
from .analyzers.ts_strip import strip_strings_and_comments as strip_source
from .git_ingest import GitError, ingest
from .metrics import churn as churn_metrics, compare as compare_metrics, deadcode as deadcode_metrics, graph as graph_metrics, knowledge as knowledge_metrics, unused_deps as unused_deps_metrics
from .report import html as html_report
from .report import schema as report_schema

TS_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}

PY_EXTENSIONS = {".py"}


def _analyze_python_files(repo: Path, tracked_files: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in tracked_files:
        if Path(path).suffix not in PY_EXTENSIONS:
            continue
        full = repo / path
        try:
            source = full.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        analysis = python_ast.analyze_source(source)
        out[path] = python_ast.to_json_dict(analysis)
    return out


def _analyze_ts_files(repo: Path, tracked_files: list[str]) -> tuple[dict[str, dict], graph_metrics.Graph]:
    """Extract internal import edges (resolved to files) + external package edges."""
    alias_maps = ts_regex.load_alias_maps(repo)
    out: dict[str, dict] = {}
    graph = graph_metrics.Graph()
    for path in tracked_files:
        if Path(path).suffix not in TS_EXTENSIONS:
            continue
        full = repo / path
        try:
            source = full.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        analysis = ts_regex.analyze_ts_source(source, repo, path, alias_maps)
        out[path] = analysis.to_json_dict()
        for ref in analysis.imports:
            if ref.resolved:
                graph.add_edge(path, ref.resolved)
            elif ref.external:
                graph.add_external(path, ref.external)
    return out, graph


def cmd_scan(args) -> int:
    repo = Path(args.path).resolve()
    try:
        ingest_result = ingest(repo, since=args.since, max_commits=args.max_commits)
    except GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    tracked = [f.path for f in ingest_result.files.values()]

    python_files: dict[str, dict] = {}
    complexity_by_path: dict[str, int] = {}
    if not args.no_python:
        python_files = _analyze_python_files(repo, tracked)
        for path, analysis in python_files.items():
            if analysis["parse_ok"]:
                complexity_by_path[path] = analysis["complexity_score"]

    files_for_metrics: dict[str, dict] = {}
    for path in tracked:
        stat = ingest_result.files[path]
        # python files get ast complexity; everything else falls back to 1 so
        # the score degrades gracefully to plain churn on non-python repos
        files_for_metrics[path] = {
            "churn": stat.churn,
            "complexity": complexity_by_path.get(path, 1),
            "commits": stat.commits,
            "authors": len(stat.authors),
        }
    hotspots = churn_metrics.score_files(files_for_metrics)

    notes = [
        "complexity = ast branch nodes + LOC//50 for python files; 1 (neutral) elsewhere, so on non-python repos the score equals plain churn",
        "churn = lines added+deleted over the ingested window, --no-renames (renames count as delete+add)",
        "merges excluded from the log walk (--no-merges)",
    ]
    if args.since:
        notes.append(f"history window: --since {args.since}")
    if args.max_commits:
        notes.append(f"history window: --max-count {args.max_commits}")

    # ---- dependency graph (typescript/javascript) --------------------------
    ts_files: dict[str, dict] = {}
    graph_dict: dict = {"package_edges": [], "cycles": []}
    if not args.no_ts:
        ts_files, graph = _analyze_ts_files(repo, tracked)
        package_nodes, package_edges = graph_metrics.package_graph(graph)
        cycles = graph_metrics.find_cycles(graph)
        graph_dict = {
            "package_edges": sorted([list(e) for e in package_edges]),
            "file_edges": sorted([list(e) for e in graph.edges]),
            "external": sorted(set(pkg for _, pkg in graph.external)),
            "cycles": [list(c) for c in cycles],
            "nodes": len(graph.nodes),
            "edges": len(graph.edges),
        }
        notes.append(
            f"import graph: {len(graph.edges)} internal edges, {len(cycles)} cycles "
            f"(regex analyzer; tsconfig paths resolved when present)"
        )

    # ---- knowledge / bus factor --------------------------------------------
    knowledge_dict = {}
    if not args.no_knowledge:
        knowledge_dict = knowledge_metrics.to_json_dicts(ingest_result.files)
        low_bf = [p for p in knowledge_dict.get("packages", []) if p["bus_factor"] <= 2 and p["commits"] >= 5]
        notes.append(
            f"bus factor: repo={knowledge_dict.get('bus_factor_repo')}, "
            f"{len(low_bf)} active packages at bus factor <= 2 "
            f"(authors covering >= 50% of commits)"
        )

    # ---- dead exports -------------------------------------------------------
    deadcode_dict = {}
    if not args.no_deadcode and python_files:
        deadcode_dict = deadcode_metrics.find_dead_exports(python_files)
        stats = deadcode_dict.get("stats", {})
        notes.append(
            f"dead exports: {stats.get('dead_count', 0)} public names not imported "
            f"anywhere (across {stats.get('files_analyzed', 0)} python files, "
            f"{stats.get('files_skipped_entrypoints', 0)} entrypoints excluded)"
        )

    # ---- declared vs imported deps ------------------------------------------
    deps_dict = {}
    if not args.no_deps:
        manifest_data = manifests.collect(repo)
        external_imports = set(graph_dict.get("external", []))
        py_modules: set[str] = set()
        import_locations: dict[str, set[str]] = {}
        for path, analysis in python_files.items():
            pass
        for path, analysis in ts_files.items():
            for ref in analysis.get("imports", []):
                pkg = ref.get("external")
                if pkg:
                    import_locations.setdefault(pkg, set()).add(path.rsplit("/", 1)[0] if "/" in path else "")
        for path, analysis in python_files.items():
            for ref in analysis.get("imports", []):
                top = (ref.get("module") or "").split(".")[0]
                if top and not top.startswith("."):
                    py_modules.add(top)
        deps_dict = unused_deps_metrics.summarize(
            unused_deps_metrics.analyze(
                manifest_data["manifests"],
                external_imports,
                py_modules,
                manifest_data["script_text"],
                import_locations,
            )
        )
        notes.append(
            f"dependencies: {len(manifest_data['manifests'])} manifests, "
            f"{deps_dict.get('total_unused', 0)} unused, "
            f"{deps_dict.get('total_missing', 0)} missing "
            f"(unused includes build tooling by design; imports scoped to each "
            f"manifest's directory)"
        )

    report = report_schema.build_report(
        repo_name=ingest_result.repo,
        ingest=ingest_result.to_json_dict(),
        python_files=python_files,
        hotspots=churn_metrics.to_json_dict(hotspots),
        analyzer_notes=notes,
        graph=graph_dict,
        knowledge=knowledge_dict,
        deadcode=deadcode_dict,
        unused_deps=deps_dict,
    )

    out_html = Path(args.out) if args.out else Path.cwd() / "repo-mri-report.html"
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html_report.render_html(report), encoding="utf-8")
    print(f"[repo-mri] wrote {out_html}")

    if args.json:
        out_json = Path(args.json)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"[repo-mri] wrote {out_json}")

    top = hotspots[:5]
    print(
        f"[repo-mri] {ingest_result.commit_count} commits, {len(tracked)} files, "
        f"{len(python_files)} python, {len(ts_files)} ts/js"
    )
    for h in top:
        print(f"  {h.score:>10,}  churn {h.churn:>7,}  cx {h.complexity:>4}  {h.path}")
    if graph_dict.get("cycles"):
        print(f"[repo-mri] {len(graph_dict['cycles'])} import cycles (largest first):")
        for c in graph_dict["cycles"][:3]:
            # ascii arrow: the windows console is cp1252
            print(f"    ({len(c)}) {' -> '.join(c[:5])}{' ...' if len(c) > 5 else ''}")
    return 0


def cmd_compare(args) -> int:
    import json as _json

    base = _json.loads(Path(args.base).read_text())
    head = _json.loads(Path(args.head).read_text())
    try:
        diff = compare_metrics.compare_reports(base, head)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(_json.dumps(diff, indent=2))
        print(f"[repo-mri] wrote {out}")

    print(f"[repo-mri] compare: verdict={diff['verdict']}")
    print(f"  commits: {diff['commits']['base']} -> {diff['commits']['head']} ({diff['commits']['delta']:+d})")
    for label, key in (("new cycles", "new_cycles"), ("resolved cycles", "resolved_cycles")):
        rows = diff[key]
        print(f"  {label}: {len(rows)}")
        for c in rows[:3]:
            print(f"    ({len(c)}) {' -> '.join(c[:5])}{' ...' if len(c) > 5 else ''}")
    print(f"  new dead exports: {len(diff['new_dead_exports'])}")
    for d in diff["new_dead_exports"][:5]:
        print(f"    {d[0]} :: {d[1]}")
    print(f"  bus factor drops: {len(diff['bus_factor_drops'])}")
    for d in diff["bus_factor_drops"][:5]:
        print(f"    {d['package']}: {d['from']} -> {d['to']}")
    print(f"  new missing deps in {len(diff['new_missing_deps'])} manifests")
    for m, deps in list(diff["new_missing_deps"].items())[:3]:
        print(f"    {m}: {', '.join(deps[:5])}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo-mri",
        description="local repository intelligence: churn hotspots, dependency graphs, knowledge maps",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="scan a git repository")
    scan.add_argument("path", help="path to the repository")
    scan.add_argument("--out", default=None, help="HTML output path")
    scan.add_argument("--json", default=None, help="also write report.json to this path")
    scan.add_argument("--since", default=None, help="only consider commits since (git --since value)")
    scan.add_argument("--max-commits", type=int, default=None, help="limit the number of commits walked")
    scan.add_argument("--no-python", action="store_true", help="skip python analysis")
    scan.add_argument("--no-ts", action="store_true", help="skip typescript/import graph analysis")
    scan.add_argument("--no-knowledge", action="store_true", help="skip ownership/bus-factor analysis")
    scan.add_argument("--no-deadcode", action="store_true", help="skip dead-export analysis")
    scan.add_argument("--no-deps", action="store_true", help="skip declared-vs-imported dependency analysis")
    scan.set_defaults(func=cmd_scan)

    cmp = sub.add_parser("compare", help="diff two report.json files")
    cmp.add_argument("--base", required=True, help="baseline report.json")
    cmp.add_argument("--head", required=True, help="head report.json")
    cmp.add_argument("--out", default=None, help="write the diff JSON here")
    cmp.set_defaults(func=cmd_compare)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())