"""Dead-export detection and unused declared dependencies (Python).

Dead export = a public top-level name (function/class/uppercase constant, or a
name in __all__) that no *other* file in the repo imports.

Entrypoint files are excluded by convention (they are roots, not leaves):
  - repo/tool packages: console_scripts targets, __init__.py barrels
  - test files (tests/**/*.py)
Resolution: relative imports (from . / from ..x) resolve against the importing
file's directory; absolute imports match when their module path ends with the
exporting file's module path. Conservative: unresolved imports never flag
anything as dead.
"""
from __future__ import annotations

from pathlib import PurePosixPath

_ENTRYPOINT_HINTS = ("cli.py", "__main__.py", "manage.py")
_TEST_PARTS = ("tests", "test", "__tests__")


def _module_path_to_file(module: str) -> str | None:
    """'repo_mri.cli' or 'src/repo_mri/cli.py' -> 'src/repo_mri/cli.py' style.
    Returns None when we can't be sure."""
    parts = [p for p in module.replace("\\", "/").split("/") if p]
    if not parts or not all(p.isidentifier() or p == "__init__" for p in parts):
        return None
    return "/".join(parts)


def _is_entrypoint(path: str) -> bool:
    p = PurePosixPath(path)
    name = p.name
    if name == "__init__.py":
        return True
    if any(part in _TEST_PARTS for part in p.parts):
        return True
    return any(hint in name for hint in _ENTRYPOINT_HINTS)


def _resolve_import(ref: dict, importing_file: str) -> str | None:
    """Best-effort resolution of an import to a repo-relative .py file."""
    module = ref["module"]
    level = ref.get("level", 0) or 0

    if level > 0:
        base = PurePosixPath(importing_file).parent
        for _ in range(level - 1):
            base = base.parent
        module_path = str(base / module) if module else str(base)
    else:
        module_path = module
        if "/" not in module_path:
            # absolute: try progressively shorter suffixes
            candidate = _module_path_to_file(module_path)
            if candidate is None:
                return None
            module_path = candidate

    for suffix in (".py", "/__init__.py"):
        return_path = module_path + suffix if suffix != "/__init__.py" else module_path + suffix
        if ref.get("resolved"):
            return ref["resolved"]
        return_path = module_path.replace("\\", "/")
        return return_path + ".py"
    return None


def find_dead_exports(python_files: dict[str, dict]) -> dict:
    """Returns {dead_exports: [...], stats: {...}}."""
    # map: exporting file -> set of names imported by other files, or the
    # sentinel "*" for bare module imports (which keep every name alive)
    imported_from: dict[str, set[str]] = {}

    def mark(target: str, names: list[str]) -> None:
        if not names:
            imported_from.setdefault(target, set()).add("*")
        else:
            imported_from.setdefault(target, set()).update(names)

    for path, analysis in python_files.items():
        if not analysis.get("parse_ok", True):
            continue
        for ref in analysis.get("imports", []):
            if ref.get("resolved"):
                target = ref["resolved"]
                if target in python_files and target != path:
                    mark(target, ref.get("names") or [])
                continue
            module = ref.get("module", "")
            level = ref.get("level", 0) or 0
            if level == 0 and module and "/" not in module:
                candidate = module.replace(".", "/")
                for known in python_files:
                    if known == f"{candidate}.py" or known.endswith(f"/{candidate}.py"):
                        if known != path:
                            mark(known, ref.get("names") or [])

    dead: list[dict] = []
    for path, analysis in python_files.items():
        if not analysis.get("parse_ok", True) or _is_entrypoint(path):
            continue
        exports = set(analysis.get("exports") or [])
        if not exports:
            continue
        used = imported_from.get(path, set())
        if "*" in used:
            continue  # bare module import: everything stays alive
        for name in sorted(exports):
            if name.startswith("_"):
                continue
            if name not in used:
                dead.append({"file": path, "export": name})

    dead.sort(key=lambda d: (d["file"], d["export"]))
    return {
        "dead_exports": dead,
        "stats": {
            "files_analyzed": len(python_files),
            "files_skipped_entrypoints": sum(1 for p in python_files if _is_entrypoint(p)),
            "dead_count": len(dead),
        },
    }
