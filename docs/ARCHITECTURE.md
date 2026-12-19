# RepoMRI — architecture

## Pipeline

```
repo-mri scan <path>
  │
  ├─ git_ingest        git log --numstat --format  →  per-file FileStat
  │                    (churn, commits, authors, author_commits, first/last seen)
  │
  ├─ analyzers/python_ast.py   ast → imports, exports, complexity proxy
  ├─ analyzers/ts_regex.py     regex + tsconfig paths → imports + resolution
  │   └─ analyzers/ts_strip.py blanks comments/non-import strings first
  ├─ analyzers/manifests.py    package.json / pyproject.toml / requirements.txt
  │
  ├─ metrics/
  │   ├─ churn.py       churn × complexity hotspots + percentile ranks
  │   ├─ graph.py       file/package import graph, iterative Tarjan SCC
  │   ├─ knowledge.py   bus factor (≥50% commit coverage), top authors, stale owners
  │   ├─ deadcode.py    public names nobody imports (entrypoints excluded)
  │   ├─ unused_deps.py declared vs imported, scoped per manifest directory
  │   └─ compare.py     diff two reports (new cycles / dead exports / BF drops / dep drift)
  │
  └─ report/
      ├─ schema.py   report.json, schemaVersion 1
      └─ html.py     self-contained HTML: inline JSON + hand-rolled SVG, no CDN
```

## Invariants

1. **Zero runtime dependencies.** Everything is stdlib (`ast`, `subprocess`, `json`,
   `tomllib`, `re`, `argparse`). Adding a dependency requires a written justification.
2. **Every metric is a documented formula**, stated in the report footer — no black boxes.
3. **Conservative analysis.** When an import can't be resolved, the tool never invents
   an edge and never flags a false positive because of it (see the bare-module-import
   rule in `deadcode.py`, and alias exclusion in `unused_deps.py`).
4. **Same input → same output.** Feature extraction is deterministic; the report is
   reproducible from a commit SHA.

## Scope rules worth knowing

| Rule | Where | Why |
|---|---|---|
| `git log --no-renames --no-merges` | git_ingest | renames count as delete+add; merges double-count churn |
| complexity = branch nodes + LOC//50, 1 for non-python | metrics/churn.py | keeps hotspots meaningful on TS repos |
| package rollup: `apps/x`, `packages/x`, `modules/x`, `tooling/x` | metrics/graph.py | monorepos read as units, not 2000 nodes |
| imports scoped to the manifest's directory | metrics/unused_deps.py | otherwise every package.json is charged the whole repo |
| Node built-ins excluded from "missing" | metrics/unused_deps.py | `fs` is not a dependency |
| entrypoints (`__init__.py`, `cli.py`, `tests/**`) | metrics/deadcode.py | barrels and roots are not leaves |

## Known accuracy limits

- **TS/JS is regex-based** (no TypeScript compiler API). Gated by precision/recall
  tests; report footer states the mode per language.
- **Python module→package mapping is ambiguous**, so "missing" is node-only.
- **Alias resolution merges every tsconfig in the repo** (root-first); a package's
  own `paths` win for files in its subtree.
- `git log` is bounded by `--since`/`--max-commits`; huge repos need a window.

## Testing strategy

`python -m pytest` runs three kinds of tests:

1. **Golden fixtures** — repos built by `conftest.make_repo()` with known commits;
   asserted against hand-computed values.
2. **Behavior gates** — planted faults (dead exports, created cycles, injected
   degradation) must be found; clean fixtures must stay clean.
3. **CLI e2e** — `main([...])` scans a temp repo and asserts on the emitted JSON.

Compare mode is separately tested for verdict priority and schema-version rejection.