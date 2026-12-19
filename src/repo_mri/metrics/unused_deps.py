"""Declared-vs-imported dependency analysis (node + python).

For each manifest:
  unused  declared, never imported, and never mentioned in config/scripts.
          Build tooling (eslint, typescript, husky...) legitimately lands here;
          the report says so instead of screaming.
  missing imported in code but declared nowhere in the repo (node only —
          python module->package mapping is ambiguous, so we don't guess).

Node: an import spec is normalized to its package name:
  "react-dom/server" -> "react-dom", "@scope/pkg/x" -> "@scope/pkg".
Python: a dep is referenced when a top-level import module matches the dep
name (normalized) or a known alias (Pillow->PIL, ...), or its name literally
appears in config/script text.
"""

from __future__ import annotations

import re

# Node built-ins: never a declared dependency, never "missing".
_NODE_BUILTINS = {
    "assert", "async_hooks", "buffer", "child_process", "cluster", "console",
    "constants", "crypto", "dgram", "diagnostics_channel", "dns", "domain",
    "events", "fs", "http", "http2", "https", "inspector", "module", "net",
    "os", "path", "perf_hooks", "process", "punycode", "querystring", "readline",
    "repl", "stream", "string_decoder", "sys", "timers", "tls", "trace_events",
    "tty", "url", "util", "v8", "vm", "wasi", "worker_threads", "zlib",
    "test",
}
# module-name aliases where pip package != import name
_PY_ALIASES = {
    "pillow": "PIL",
    "pyyaml": "yaml",
    "beautifulsoup4": "bs4",
    "scikit-learn": "sklearn",
    "python-dotenv": "dotenv",
    "pymysql": "pymysql",
    "attrs": "attr",
    "protobuf": "google",
    "opencv-python": "cv2",
    "pytest-cov": "pytest",
}


def _is_package_specifier(spec: str) -> bool:
    """True when a spec looks like a real package name, not an alias or URL."""
    if not spec or spec.startswith((".", "/", "node:", "http", "#", "@/")):
        return False
    return True


def _norm_node(spec: str) -> str:
    parts = spec.split("/")
    if spec.startswith("@") and len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return parts[0]


def _py_norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _py_referenced(dep: str, top_level_modules: set[str], script_text: str) -> bool:
    candidates = {
        _py_norm(dep).lower(),
        _py_norm(dep).replace("-", "_").lower(),
        dep.lower(),
    }
    if dep.lower() in _PY_ALIASES:
        candidates.add(_PY_ALIASES[dep.lower()].lower())
    if candidates & {m.lower() for m in top_level_modules}:
        return True
    # literal mention in config/script text (imports in tooling configs)
    return dep.lower() in script_text.lower()


def _subtree_ids(paths: list[str], manifest: str) -> bool:
    return False


def analyze(
    manifests: list[dict],
    external_imports: set[str],
    python_imports: set[str],
    script_text: str,
    import_locations: dict[str, set[str]] | None = None,
) -> dict:
    """external_imports: package names from the TS/JS analyzer (repo-wide).
    python_imports: top-level module names (repo-wide).
    import_locations: optional {package_name: {importing file paths}}. When
    given, a manifest only sees imports from files inside its own directory
    subtree (otherwise every manifest is charged the whole repo's imports)."""
    import_locations = import_locations or {}
    declared_all: set[str] = set()
    for m in manifests:
        declared_all |= set(m["deps"])

    results = []
    for m in manifests:
        deps = set(m["deps"])
        prefix = "" if m["path"] == "package.json" else m["path"].rsplit("/", 1)[0] if "/" in m["path"] else ""

        def local(spec_set: set[str]) -> set[str]:
            if not import_locations or not prefix:
                return spec_set
            out = set()
            for spec in spec_set:
                paths = import_locations.get(spec, set())
                if any(p == prefix or p.startswith(prefix + "/") for p in paths):
                    out.add(spec)
            return out

        if m["kind"] == "package.json":
            visible = local(external_imports) if prefix else external_imports
            unused = sorted(
                d for d in deps
                if _norm_node(d) not in visible and d not in script_text
            )
            missing = sorted(
                i for i in visible
                if i not in declared_all
                and i not in _NODE_BUILTINS
                and _is_package_specifier(i)
            )
        else:
            modules = {t.lower() for t in python_imports}
            unused = sorted(d for d in deps if not _py_referenced(d, modules, script_text))
            missing = []
        results.append(
            {
                "manifest": m["path"],
                "kind": m["kind"],
                "declared": len(deps),
                "unused": unused,
                "unused_count": len(unused),
                "missing": missing,
                "missing_count": len(missing),
            }
        )
    results.sort(key=lambda r: -(r["unused_count"] + r["missing_count"]))
    return {"manifests": results}


def summarize(result: dict) -> dict:
    total_unused = sum(r["unused_count"] for r in result["manifests"])
    total_missing = sum(r["missing_count"] for r in result["manifests"])
    return {
        "manifests": result["manifests"],
        "total_unused": total_unused,
        "total_missing": total_missing,
    }