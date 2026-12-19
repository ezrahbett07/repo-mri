"""Declared-vs-imported dependency analysis (node + python)."""
import json

from conftest import git, make_repo
from repo_mri.analyzers import manifests
from repo_mri.metrics import unused_deps


def _build(repo, files: dict[str, str]):
    for path, content in files.items():
        full = repo / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content, encoding="utf-8")


def _commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")


ROOT_MANIFEST = {
    "package.json": json.dumps(
        {
            "name": "demo",
            "scripts": {"build": "next build", "lint": "eslint .", "prepare": "husky"},
            "dependencies": {
                "react": "^19.0.0",
                "react-dom": "^19.0.0",
                "next": "^16.0.0",
                "unused-pkg": "^1.0.0",
                "esbuild": "^1.0.0",
            },
            "devDependencies": {
                "eslint-config-next": "^16.0.0",
                "husky": "^9.0.0",
                "@types/node": "^20.0.0",
            },
        }
    ),
    "app/page.tsx": "import { useState } from 'react';\nimport ReactDOM from 'react-dom/server';\nexport default function Page() { return null; }\n",
    "next.config.ts": "const config = { reactStrictMode: true };\nexport default config;\n",
}

SUBTREE_MANIFEST = {
    "package.json": json.dumps({"name": "root", "dependencies": {"rootdep": "^1.0.0"}}),
    "packages/sub/package.json": json.dumps(
        {"name": "sub", "dependencies": {"subdep-used": "^1.0.0", "subdep-unused": "^1.0.0"}}
    ),
    "packages/sub/src/index.ts": "import { x } from 'subdep-used';\nimport { y } from 'undeclared-pkg';\nexport const z = x + y;\n",
    "other/index.ts": "import { q } from 'not-even-here';\nexport const w = q;\n",
}


def test_package_json_parsed():
    repo = make_repo({}, commits=None)
    _build(repo, ROOT_MANIFEST)
    _commit(repo)
    data = manifests.collect(repo)
    m = next(m for m in data["manifests"] if m["kind"] == "package.json")
    assert "react" in m["deps"] and "husky" in m["deps"]
    assert "next" in m["deps"]


def test_planted_unused_and_used():
    repo = make_repo({}, commits=None)
    _build(repo, ROOT_MANIFEST)
    _commit(repo)
    md = manifests.collect(repo)
    result = unused_deps.analyze(
        md["manifests"], {"react", "react-dom"}, set(), md["script_text"]
    )
    m = result["manifests"][0]
    assert "unused-pkg" in m["unused"]
    assert "react" not in m["unused"]
    assert "react-dom" not in m["unused"]  # imported via subpath
    assert "husky" not in m["unused"]  # build tooling, mentioned in scripts


def test_missing_import_detected():
    repo = make_repo({}, commits=None)
    _build(repo, ROOT_MANIFEST)
    _commit(repo)
    md = manifests.collect(repo)
    result = unused_deps.analyze(
        md["manifests"], {"react", "react-dom", "nobody-declared"}, set(), md["script_text"]
    )
    m = result["manifests"][0]
    assert "nobody-declared" in m["missing"]


def test_subtree_scoping():
    """A package manifest only sees imports from its own directory."""
    repo = make_repo({}, commits=None)
    _build(repo, SUBTREE_MANIFEST)
    _commit(repo)
    md = manifests.collect(repo)
    result = unused_deps.analyze(
        md["manifests"],
        {"subdep-used", "undeclared-pkg", "not-even-here"},
        set(),
        md["script_text"],
        import_locations={
            "subdep-used": {"packages/sub/src"},
            "undeclared-pkg": {"packages/sub/src"},
            "not-even-here": {"other"},
        },
    )
    rows = {m["manifest"]: m for m in result["manifests"]}
    sub = rows["packages/sub/package.json"]
    assert "subdep-unused" in sub["unused"]
    assert "subdep-used" not in sub["unused"]
    assert sub["missing"] == ["undeclared-pkg"]
    root = rows["package.json"]
    # not-even-here lives outside every package subtree -> only seen by root
    assert "not-even-here" in root["missing"]


def test_subpath_import_normalizes():
    repo = make_repo({}, commits=None)
    _build(repo, ROOT_MANIFEST)
    _commit(repo)
    md = manifests.collect(repo)
    result = unused_deps.analyze(md["manifests"], {"@scope/pkg/deep/path"}, set(), md["script_text"])
    m = result["manifests"][0]
    assert "@scope/pkg/deep/path" not in m["unused"]


def test_python_alias_not_flagged():
    repo = make_repo({}, commits=None)
    _build(
        repo,
        {
            "requirements.txt": "Pillow>=10.0\npyyaml\nrequests\n",
            "load.py": "from PIL import Image\nimport yaml\n",
        },
    )
    _commit(repo)
    md = manifests.collect(repo)
    req = next(m for m in md["manifests"] if m["kind"] == "requirements.txt")
    assert set(req["deps"]) == {"Pillow", "pyyaml", "requests"}
    modules = {"PIL", "yaml"}
    result = unused_deps.analyze(md["manifests"], set(), modules, md["script_text"])
    m = result["manifests"][0]
    assert "Pillow" not in m["unused"]
    assert "pyyaml" not in m["unused"]


def test_python_unused_flagged():
    repo = make_repo({}, commits=None)
    _build(
        repo,
        {
            "pyproject.toml": '[project]\nname = "x"\ndependencies = ["requests", "never-imported"]\n',
            "app.py": "import requests\n",
        },
    )
    _commit(repo)
    md = manifests.collect(repo)
    result = unused_deps.analyze(md["manifests"], set(), {"requests"}, md["script_text"])
    m = next(row for row in result["manifests"] if row["kind"] == "pyproject.toml")
    assert m["unused"] == ["never-imported"]


def test_end_to_end_cli(tmp_path):
    from repo_mri.cli import main

    repo = make_repo({}, commits=None)
    _build(repo, ROOT_MANIFEST)
    _commit(repo)
    out = tmp_path / "d.json"
    code = main(["scan", str(repo), "--json", str(out), "--out", str(tmp_path / "d.html")])
    assert code == 0
    report = json.loads(out.read_text())
    unused = report["dependencies"]["manifests"][0]["unused"]
    assert "unused-pkg" in unused