# repo-mri

Local-first repository intelligence. Scans any git repository and produces a
**single self-contained HTML report** — no server, no network, no cloud, no
runtime dependencies.

```bash
pip install repo-mri
repo-mri scan /path/to/repo --out report.html --json report.json
```

## PR mode

```bash
repo-mri scan . --json base-report.json          # on main
git checkout feature-x
repo-mri scan . --json head-report.json
repo-mri compare --base base-report.json --head head-report.json
```

Reports `new cycles`, `resolved cycles`, `new dead exports`, `bus factor drops`,
dependency drift (new unused / new missing), and a churn delta ranking — verdict
priority `NEW_CYCLES > NEW_MISSING_DEPS > BUS_FACTOR_DROP > CLEAN`.

## CI

`.github/workflows/repo-mri.yml` runs this on every PR (dogfooding this repo):
full-history checkout, scan base via a worktree, scan head, compare, and fail the
check on `NEW_CYCLES` / `NEW_MISSING_DEPS` / `BUS_FACTOR_DROP`. Uploads
`head-report.json` + `diff.json` as artifacts.

For your own repo, copy the same steps with `pip install repo-mri`:

```yaml
- uses: actions/checkout@v4
  with: { fetch-depth: 0 }          # churn/heat need full history
- uses: actions/setup-python@v5
  with: { python-version: '3.11' }
- run: pip install repo-mri
- run: repo-mri scan . --json head-report.json
- run: repo-mri compare --base base-report.json --head head-report.json --out diff.json
```

## What it reports (v0.1)

| Metric | Definition | Status |
| --- | --- | --- |
| Churn hotspots | `churn × complexity`, where `churn = added+deleted lines` over the scanned window and `complexity = ast branch nodes + LOC//50` (1 for files without a Python AST analysis, so non-Python repos degrade to plain churn) | shipped |
| File table | churn, complexity, commits, author count, percentile per file | shipped |
| Dependency graph | file-level import edges (TS/JS, regex analyzer) + monorepo package rollup, rendered as SVG | shipped |
| Import cycles | strongly-connected components via iterative Tarjan (no recursion limit) | shipped |
| Knowledge / bus factor | per-package bus factor (authors covering ≥50 % of commits), top-author ranking, stale owners (untouched ≥90 days before HEAD) | shipped |
| report.json | versioned schema (`schemaVersion: 1`) for other consumers | shipped |
| Dead exports | public Python names (functions/classes/UPPER_CASE constants, or `__all__`) that no other file imports; entrypoints (`__init__.py`, `cli.py`, `tests/**`) excluded; bare module imports keep everything alive | shipped |
| Declared vs imported | `package.json` / `pyproject.toml` / `requirements.txt` deps vs actual imports; unused = declared but never imported (build tooling lands here by design), missing = imported but not declared (node only; Node built-ins and unresolved aliases excluded) | shipped |

## Analyzer accuracy

The TS analyzer is regex-based (no TypeScript compiler dependency) and is
gated by measured precision/recall on fixtures:

- comments and non-import strings are stripped before matching (error-message
  strings containing `require(`/`import(` are a known false-positive source)
- import-position strings are preserved; dynamic `import(/* comment */)`
  forms are captured
- resolution handles relative paths, **per-package `tsconfig.json` paths**
  (merging every tsconfig in the repo, so monorepo packages each resolve their
  own `@/*`), dotted filenames (`vitest.setup.ts` — extensions are appended,
  never substituted), index files, and extension-less specifiers
- bare specifiers become external package edges; route directories
  (e.g. Next.js `app/`) correctly stay unresolved

`python -m pytest` is the accuracy harness — the precision/recall gates run
inside it.

## Design rules

- **Zero runtime dependencies.** stdlib only: `subprocess` for git, `ast` for
  Python analysis, string templates for the report. CI and reproducible
  installs get easier every time a dependency is *not* added.
- **Honest analysis notes.** Every report states its analyzer modes and limits
  in the footer; metrics are documented formulas, not black boxes.
- **Deterministic and testable.** Golden fixture repos with known commits;
  metrics are hand-computed in tests, not tautologically re-derived.

## Limits (stated in every report)

- `git log --no-renames --no-merges` — a rename counts as delete+add.
- Python files get AST-accurate analysis; other languages currently get a
  neutral complexity of 1 (churn-only ranking).
- Large repos: the walk is bounded by `--since` / `--max-commits`.

## Development

```bash
pip install -e ".[dev]"
python -m pytest          # 66 tests: ingest, ast analyzer, ts analyzer (precision/recall),
                          # graph/cycles, knowledge/bus factor, dead exports,
                          # declared-vs-imported deps, compare mode, report, CLI e2e
```

## Layout

```
src/repo_mri/
  cli.py                 argparse CLI: scan, compare
  git_ingest.py          git log -> typed per-file stats
  analyzers/python_ast.py  imports/exports/complexity via ast
  metrics/churn.py       hotspot scoring + percentile ranks
  report/schema.py       report.json v1
  report/html.py         self-contained HTML + hand-rolled SVG
tests/                   golden fixtures + hand-computed assertions
docs/                    sample report generated from a real repository
```