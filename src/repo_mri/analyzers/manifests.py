"""Dependency manifest parsing: package.json, pyproject.toml, requirements.txt.

All stdlib (json + tomllib). Returns a uniform shape so the unused/missing
analysis doesn't care which ecosystem a manifest came from.
"""
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path, PurePosixPath

_SKIP_DIRS = ("node_modules", "dist", "build", ".next", ".turbo", ".venv", "venv", "__pycache__")


def _should_skip(path: Path) -> bool:
    return any(part in _SKIP_DIRS for part in path.parts)


def _req_name(spec: str) -> str:
    """PEP 508-ish: strip extras/markers/version constraints -> 'pkg'."""
    spec = spec.strip()
    if not spec or spec.startswith("#") or spec.startswith("-"):
        return ""
    spec = spec.split(";", 1)[0]
    spec = re.split(r"[\[<>=!~ ]", spec)[0]
    return spec.strip()


def load_package_json(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    names: list[str] = []
    for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        names.extend((data.get(section) or {}).keys())
    return sorted(set(names))


def load_pyproject(path: Path) -> list[str]:
    data = tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
    names: list[str] = []
    project = data.get("project") or {}
    names.extend(_req_name(s) for s in project.get("dependencies", []))
    optional = project.get("optional-dependencies") or {}
    for group in optional.values():
        names.extend(_req_name(s) for s in group)
    poetry = (data.get("tool") or {}).get("poetry") or {}
    names.extend((poetry.get("dependencies") or {}).keys())
    names.extend((poetry.get("dev-dependencies") or {}).keys())
    return sorted({n for n in names if n})


def load_requirements(path: Path) -> list[str]:
    names = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        name = _req_name(line)
        if name:
            names.append(name)
    return sorted(set(names))


def collect(repo: Path) -> dict:
    """Find manifests anywhere in the repo. Returns
    {manifests: [{path, kind, deps[]}], script_text: str} where script_text is
    the concatenated content of config files + package.json scripts (for
    'referenced somewhere' checks)."""
    repo = Path(repo)
    manifests: list[dict] = []
    script_chunks: list[str] = []

    candidates = [repo]
    candidates.extend(repo.rglob("*")) if repo.exists() else []
    for path in candidates if repo.exists() else []:
        if not path.is_file() or _should_skip(path):
            continue
        name = path.name
        try:
            if name == "package.json":
                manifests.append({"path": _rel(path, repo), "kind": "package.json", "deps": load_package_json(path)})
                data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                script_chunks.append(json.dumps(data.get("scripts") or {}))
            elif name == "pyproject.toml":
                manifests.append({"path": _rel(path, repo), "kind": "pyproject.toml", "deps": load_pyproject(path)})
            elif re.fullmatch(r"requirements.*\.txt", name):
                manifests.append({"path": _rel(path, repo), "kind": "requirements.txt", "deps": load_requirements(path)})
        except (json.JSONDecodeError, tomllib.TOMLDecodeError, OSError):
            continue

    # config files referenced by tooling (eslint/tailwind/postcss/next/vite/ts/etc.)
    for path in repo.rglob("*") if repo.exists() else []:
        if not path.is_file() or _should_skip(path):
            continue
        name = path.name
        is_config = (
            name.endswith(".config.ts")
            or name.endswith(".config.mjs")
            or name.endswith(".config.js")
            or name.endswith(".config.cjs")
            or re.fullmatch(r"\..*rc(\.json|\.js|\.cjs|\.mjs|\.yaml|\.yml)?", name)
            or name in ("tailwind.config.ts", "next.config.ts", "vite.config.ts", "turbo.json", "pnpm-workspace.yaml")
        )
        if is_config:
            try:
                script_chunks.append(path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue

    return {"manifests": manifests, "script_text": "\n".join(script_chunks)}


def _rel(path: Path, repo: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo.resolve())).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")