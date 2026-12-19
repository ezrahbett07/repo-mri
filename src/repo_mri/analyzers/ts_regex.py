"""TypeScript/JavaScript import analysis (regex + tsconfig paths).

Deliberately stdlib-only: no TypeScript compiler API (that would add a runtime
dependency on the TypeScript package and a Node process). Accuracy is
measured on fixtures (see tests/test_ts_regex.py) and reported in the output.

What it extracts (import/require/export-from/dynamic-import specifiers) and
resolves:
  1. relative specifiers (./ ../) against the importing file
  2. tsconfig compilerOptions.paths aliases (e.g. "@/*" -> "./*")
  3. bare specifiers -> recorded as external package edges
Resolution tries TS/JS extensions and index files, like Node/tsc does.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .ts_strip import strip_strings_and_comments

IMPORT_PATTERNS = [
    # (regex, group index of the specifier)
    # import x from 'spec'  |  import 'spec'  |  import * as x from 'spec'
    (re.compile(r"""^\s*import\s+(?:type\s+)?(?:[^'"]*?\sfrom\s+)?['"]([^'"]+)['"]""", re.M), 1),
    # export { a } from 'spec'  |  export * from 'spec'
    (re.compile(r"""^\s*export\s+(?:type\s+)?(?:\*|\{[^}]*\})\s*from\s+['"]([^'"]+)['"]""", re.M), 1),
    # require('spec')
    (re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)"""), 1),
    # import('spec'), including webpack comments between the parens
    (re.compile(r"""\bimport\(([^'"]*?)['"]([^'"]+)['"]"""), 2),
]

EXTENSIONS = [".tsx", ".ts", ".d.ts", ".jsx", ".js", ".mjs", ".cjs", ".json"]


@dataclass
class ImportRef:
    spec: str
    line: int
    resolved: str | None = None  # repo-relative path, or None
    external: str | None = None  # package name for bare specifiers


@dataclass
class TsAnalysis:
    imports: list[ImportRef] = field(default_factory=list)
    error: str | None = None

    def to_json_dict(self) -> dict:
        return {
            "imports": [
                {
                    "spec": i.spec,
                    "line": i.line,
                    "resolved": i.resolved,
                    "external": i.external,
                }
                for i in self.imports
            ],
            "error": self.error,
        }


def load_alias_maps(repo: Path) -> list[dict[str, list[tuple[Path, str]]]]:
    """Collect compilerOptions.paths from EVERY tsconfig.json in the repo
    (monorepo packages each declare their own), so aliases resolve per-package.

    Returns [{pattern: [(aliasing_dir, target_prefix), ...]}] — one map per
    tsconfig, ordered root-first. Skipped: node_modules and dist trees.
    """
    repo = repo.resolve()
    maps: list[dict[str, list[tuple[Path, str]]]] = []
    configs = [repo / "tsconfig.json"] + sorted(
        p for p in repo.rglob("tsconfig*.json")
        if p.is_file() and not any(
            part in ("node_modules", "dist", ".next", ".turbo") for part in p.parts
        )
    )
    seen: set[Path] = set()
    for config_path in configs:
        if config_path in seen or not config_path.is_file():
            continue
        seen.add(config_path)
        try:
            data = json.loads(config_path.read_text(encoding="utf-8", errors="replace"))
        except (json.JSONDecodeError, OSError):
            continue
        compiler = data.get("compilerOptions") or {}
        base_url = compiler.get("baseUrl") or "."
        base_dir = (config_path.parent / base_url).resolve()
        mapping: dict[str, list[tuple[Path, str]]] = {}
        for pattern, targets in (compiler.get("paths") or {}).items():
            entries = []
            for target in targets:
                target = target.lstrip("/")
                while target.startswith("./"):
                    target = target[2:]
                entries.append((base_dir, target))
            mapping[pattern] = entries
        if mapping:
            maps.append(mapping)
    return maps


def load_tsconfig_paths(repo: Path) -> dict[str, list[str]]:
    """Backwards-compatible single-map view (root tsconfig wins)."""
    maps = load_alias_maps(repo)
    merged: dict[str, list[str]] = {}
    for mapping in maps:
        for pattern, entries in mapping.items():
            if pattern not in merged:
                merged[pattern] = [f"{base_dir.name}/{prefix}".lstrip("/") for base_dir, prefix in entries]
    return merged


def _resolve_candidate(base: Path, repo: Path) -> str | None:
    """Try TS/JS resolution rules for a path that may lack an extension.
    Extensions are APPENDED (with_suffix would clobber dotted names like
    vitest.setup -> vitest.ts)."""
    repo_resolved = repo.resolve()
    candidates = [base]
    candidates.extend(base.parent / (base.name + ext) for ext in EXTENSIONS)
    candidates.extend(base.parent / base.name / ("index" + ext) for ext in EXTENSIONS)
    for candidate in candidates:
        rel = candidate.resolve()
        try:
            rel = rel.relative_to(repo_resolved)
        except ValueError:
            continue
        if (repo_resolved / rel).is_file():
            return str(rel).replace("\\", "/")
    return None


def _apply_alias(spec: str, alias_maps: list[dict[str, list[tuple[Path, str]]]]) -> Path | None:
    """Longest matching pattern across all tsconfig maps (root-first).
    '*' marks the wildcard segment."""
    best: tuple[int, Path] | None = None
    for mapping in alias_maps:
        for pattern, entries in mapping.items():
            if "*" in pattern:
                prefix, suffix = pattern.split("*", 1)
                if not (spec.startswith(prefix) and spec.endswith(suffix)):
                    continue
                star = spec[len(prefix) : len(spec) - len(suffix) or None]
                score = len(prefix)
                for base_dir, target in entries:
                    if "*" in target:
                        candidate = base_dir / target.replace("*", star)
                    else:
                        candidate = base_dir / target
                    if best is None or score > best[0]:
                        best = (score, candidate)
            elif spec == pattern:
                for base_dir, target in entries:
                    if best is None or len(pattern) > best[0]:
                        best = (len(pattern), base_dir / target.rstrip("/"))
    return best[1] if best else None


def analyze_ts_source(
    source: str,
    repo: Path,
    file_path: str,
    alias_maps: list[dict[str, list[tuple[Path, str]]]],
) -> TsAnalysis:
    # blank comments + non-import strings first: import specifiers survive
    # (they follow import/from/require), everything else becomes spaces.
    source = strip_strings_and_comments(source)
    result = TsAnalysis()
    repo = repo.resolve()
    file_dir = (repo / file_path).parent
    seen_lines: set[int] = set()

    for pattern, group in IMPORT_PATTERNS:
        for match in pattern.finditer(source):
            spec = match.group(group)
            line = source[: match.start()].count("\n") + 1
            key = (spec, line)
            if key in seen_lines:
                continue
            seen_lines.add(key)

            ref = ImportRef(spec=spec, line=line)
            if spec.startswith("."):
                base = (file_dir / spec).resolve()
                ref.resolved = _resolve_candidate(base, repo)
            elif not spec.startswith(("/", "node:")) and not _is_bare_url(spec):
                aliased = _apply_alias(spec, alias_maps)
                if aliased is not None:
                    ref.resolved = _resolve_candidate(aliased, repo)
                if not ref.resolved:
                    # bare package specifier (possibly scoped, possibly subpath)
                    parts = spec.split("/")
                    ref.external = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
            else:
                ref.external = spec
            result.imports.append(ref)
    return result


def _is_bare_url(spec: str) -> bool:
    return spec.startswith(("http://", "https://", "//", "data:"))