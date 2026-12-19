"""TS analyzer: resolution correctness + measured precision/recall."""
from pathlib import Path

from conftest import make_repo
from repo_mri.analyzers import ts_regex
from repo_mri.metrics import graph as graph_metrics


def build_file(repo, path, content):
    full = repo / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content, encoding="utf-8")


SRC_DB = "\n".join(
    [
        "import { prisma } from '@/lib/db/prisma';",
        "import { x } from './sibling';",
        "import { y } from '../helpers';",
        "import type { T } from './types';",
        "import(/* webpackIgnore */ '@/dynamic');",
        "const m = require('legacy');",
        "import 'side-effect';",
    ]
)

def test_ground_truth_unused_marker():
    # documents the expected resolutions for SRC_DB (assertions live in the
    # resolution test above); kept as an explicit contract.
    expected = {
        "@/lib/db/prisma": "src/lib/db/prisma.ts",
        "./sibling": "src/lib/sibling.ts",
        "../helpers": "src/helpers.ts",
        "./types": "src/lib/types.ts",
    }
    assert len(expected) == 4


def test_tsconfig_paths_parsed(tmp_path):
    repo = make_repo({})
    build_file(repo, "tsconfig.json", '{"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["./src/*"]}}}')
    alias_maps = ts_regex.load_alias_maps(repo)
    assert len(alias_maps) == 1
    entries = alias_maps[0]["@/*"]
    assert len(entries) == 1
    base_dir, prefix = entries[0]
    assert base_dir == repo.resolve()
    assert prefix.strip("/") == "src/*"


def test_relative_and_alias_resolution():
    repo = make_repo({})
    build_file(repo, "tsconfig.json", '{"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["./src/*"]}}}')
    # relative specifiers resolve against the IMPORTING file's directory:
    # src/lib/db.ts imports -> './sibling' = src/lib/sibling.ts
    #                         '../helpers' = src/helpers.ts
    #                         './types'    = src/lib/types.ts
    planted = [
        "src/lib/db.ts",
        "src/lib/db/prisma.ts",   # alias @/lib/db/prisma
        "src/lib/sibling.ts",     # './sibling'
        "src/helpers.ts",         # '../helpers'
        "src/lib/types.ts",       # './types'
        "src/dynamic/index.ts",   # '@/dynamic'
    ]
    for f in planted:
        build_file(repo, f, SRC_DB if f.endswith("db.ts") else "export const x = 1;\n")

    alias_maps = ts_regex.load_alias_maps(repo)
    analysis = ts_regex.analyze_ts_source(SRC_DB, repo, "src/lib/db.ts", alias_maps)
    resolved = {i.spec: i.resolved for i in analysis.imports}

    assert resolved["@/lib/db/prisma"] == "src/lib/db/prisma.ts"
    assert resolved["./sibling"] == "src/lib/sibling.ts"
    assert resolved["../helpers"] == "src/helpers.ts"
    assert resolved["./types"] == "src/lib/types.ts"
    assert resolved["@/dynamic"] == "src/dynamic/index.ts"
    # bare specifiers become external package edges
    externals = {i.spec: i.external for i in analysis.imports if i.external}
    assert externals["legacy"] == "legacy"
    assert externals["side-effect"] == "side-effect"


def test_precision_recall_on_fixture_corpus():
    """Measure the regex analyzer against a hand-labeled fixture corpus."""
    repo = make_repo({})
    build_file(repo, "tsconfig.json", '{"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["./src/*"], "@app/*": ["./app/*"]}}}')
    planted = {
        "src/a.ts": "import { b } from './b';\nimport { c } from '@/c';\nimport React from 'react';\n",
        "src/b.ts": "export const b = 1;\n",
        "src/c.ts": "export const c = 2;\nimport { d } from './nested/d';\n",
        "src/nested/d.ts": "export const d = 3;\nimport { c2 } from '../c';\n",
        "app/page.tsx": "import { c } from '@/c';\nexport { x } from '@/c';\n",
    }
    for path, content in planted.items():
        build_file(repo, path, content)

    alias_maps = ts_regex.load_alias_maps(repo)
    expected_edges = {
        ("src/a.ts", "src/b.ts"),
        ("src/a.ts", "src/c.ts"),
        ("src/c.ts", "src/nested/d.ts"),
        ("src/nested/d.ts", "src/c.ts"),
        ("app/page.tsx", "src/c.ts"),
    }
    expected_externals = {("src/a.ts", "react")}

    got_edges, got_externals = set(), set()
    for path in planted:
        source = (repo / path).read_text()
        analysis = ts_regex.analyze_ts_source(source, repo, path, alias_maps)
        for ref in analysis.imports:
            if ref.resolved:
                got_edges.add((path, ref.resolved))
            elif ref.external:
                got_externals.add((path, ref.external))

    true_positives = len(got_edges & expected_edges)
    precision = true_positives / len(got_edges) if got_edges else 1.0
    recall = true_positives / len(expected_edges) if expected_edges else 1.0
    assert precision >= 0.95, f"precision {precision:.2f}, got {sorted(got_edges)}"
    assert recall >= 0.95, f"recall {recall:.2f}, missing {sorted(expected_edges - got_edges)}"
    assert expected_externals <= got_externals, f"missing externals {expected_externals - got_externals}"


def test_dotted_filenames_resolve_by_appending_ext():
    """vitest.setup / next.config must not lose their real suffix."""
    repo = make_repo({})
    build_file(repo, "tsconfig.json", '{"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["./src/*"]}}}')
    build_file(repo, "src/a.ts",
               "import { m } from '@/vitest.setup';\nimport { c } from '@/next.config';\nimport { i } from '@/idx';\n")
    for f in ["src/vitest.setup.ts", "src/next.config.ts", "src/idx/index.ts"]:
        build_file(repo, f, "export const x = 1;\n")
    alias_maps = ts_regex.load_alias_maps(repo)
    a = ts_regex.analyze_ts_source((repo / "src/a.ts").read_text(), repo, "src/a.ts", alias_maps)
    resolved = {i.spec: i.resolved for i in a.imports}
    assert resolved["@/vitest.setup"] == "src/vitest.setup.ts"
    assert resolved["@/next.config"] == "src/next.config.ts"
    assert resolved["@/idx"] == "src/idx/index.ts"


def test_strings_and_comments_do_not_create_imports():
    from repo_mri.analyzers.ts_strip import strip_strings_and_comments as strip

    src = (
        "import { x } from './real';\n"
        "const msg = \"do not require('fake') or import('nope')\";\n"
        "// import('commented')\n"
        "/* import('block') */\n"
        "const tpl = `import('tpl')`;\n"
    )
    alias_maps = []
    a = ts_regex.analyze_ts_source(src, Path("/tmp/x"), "a.ts", alias_maps)
    specs = sorted(i.spec for i in a.imports)
    assert specs == ["./real"], specs


def test_graph_package_rollup():
    graph = graph_metrics.Graph()
    graph.add_edge("apps/web/lib/x.ts", "packages/core/src/y.ts")
    graph.add_edge("apps/web/a.ts", "apps/web/b.ts")
    nodes, edges = graph_metrics.package_graph(graph)
    assert nodes == {"apps/web", "packages/core"}
    assert edges == {("apps/web", "packages/core")}


def test_cycles_detected():
    graph = graph_metrics.Graph()
    graph.add_edge("a.ts", "b.ts")
    graph.add_edge("b.ts", "c.ts")
    graph.add_edge("c.ts", "a.ts")
    graph.add_edge("c.ts", "d.ts")
    cycles = graph_metrics.find_cycles(graph)
    assert cycles == [["a.ts", "b.ts", "c.ts"]]


def test_two_small_cycles():
    graph = graph_metrics.Graph()
    graph.add_edge("a.ts", "b.ts")
    graph.add_edge("b.ts", "a.ts")
    graph.add_edge("c.ts", "d.ts")
    graph.add_edge("d.ts", "c.ts")
    cycles = graph_metrics.find_cycles(graph)
    assert len(cycles) == 2
    assert all(len(c) == 2 for c in cycles)


def test_self_loop_is_a_cycle():
    graph = graph_metrics.Graph()
    graph.add_edge("a.ts", "a.ts")
    assert graph_metrics.find_cycles(graph) == [["a.ts"]]


def test_no_false_cycles():
    graph = graph_metrics.Graph()
    graph.add_edge("a.ts", "b.ts")
    graph.add_edge("a.ts", "c.ts")
    graph.add_edge("b.ts", "d.ts")
    assert graph_metrics.find_cycles(graph) == []


def test_tarjan_large_chain_no_recursion_error():
    graph = graph_metrics.Graph()
    n = 5000
    for i in range(n - 1):
        graph.add_edge(f"f{i}.ts", f"f{i + 1}.ts")
    graph.add_edge(f"f{n - 1}.ts", "f0.ts")
    cycles = graph_metrics.find_cycles(graph)
    assert len(cycles) == 1 and len(cycles[0]) == n