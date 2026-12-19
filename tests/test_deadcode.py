"""Dead-export detection: planted finds + conservative exclusions."""
from repo_mri.metrics import deadcode as dc


def _analysis(exports, imports=None):
    return {
        "parse_ok": True,
        "exports": exports,
        "imports": imports or [],
    }


def test_planted_dead_export_found():
    # a.py exports 'used' and 'dead'; b.py imports ONLY 'used' from a.py
    files = {
        "pkg/a.py": _analysis(["used", "dead"]),
        "pkg/b.py": _analysis(["b_used"], [{"module": "pkg.a", "names": ["used"], "level": 0, "resolved": "pkg/a.py"}]),
    }
    result = dc.find_dead_exports(files)
    dead = {(d["file"], d["export"]) for d in result["dead_exports"]}
    assert ("pkg/a.py", "dead") in dead
    assert ("pkg/a.py", "used") not in dead


def test_imported_name_not_dead():
    # nothing anywhere is dead: a.thing is imported by b, b.y by c
    files = {
        "pkg/a.py": _analysis(["thing"]),
        "pkg/b.py": _analysis(["y"], [{"module": "pkg.a", "names": ["thing"], "level": 0, "resolved": "pkg/a.py"}]),
        "pkg/c.py": _analysis([], [{"module": "pkg.b", "names": ["y"], "level": 0, "resolved": "pkg/b.py"}]),
    }
    result = dc.find_dead_exports(files)
    assert result["dead_exports"] == []


def test_entrypoints_excluded():
    files = {
        "pkg/cli.py": _analysis(["main"]),           # entrypoint by name
        "pkg/__init__.py": _analysis(["Barrel"]),    # barrel
        "tests/test_a.py": _analysis(["fixture"]),   # tests
        "pkg/a.py": _analysis(["orphan"]),           # real dead export
    }
    result = dc.find_dead_exports(files)
    flagged = {d["file"] for d in result["dead_exports"]}
    assert flagged == {"pkg/a.py"}
    assert result["stats"]["files_skipped_entrypoints"] == 3


def test_private_names_never_flagged():
    files = {"pkg/a.py": _analysis(["_helper", "public_dead"])}
    result = dc.find_dead_exports(files)
    assert [d["export"] for d in result["dead_exports"]] == ["public_dead"]


def test_relative_import_resolution():
    # a.py imports from './b' but never uses its name; b.helper stays alive
    # because a's import records the module (empty names = module import)
    files = {
        "pkg/a.py": _analysis([], [{"module": ".b", "names": [], "level": 1, "resolved": "pkg/b.py"}]),
        "pkg/b.py": _analysis(["helper"]),
    }
    result = dc.find_dead_exports(files)
    # a module import doesn't name symbols, so we conservatively don't flag
    names = [d["export"] for d in result["dead_exports"]]
    assert "helper" not in names


def test_unresolvable_import_is_conservative():
    # an absolute import we can't resolve must NOT flag its target as alive,
    # but must also never crash or flag the importer
    files = {
        "pkg/a.py": _analysis(["z"], [{"module": "totally.unknown.mod", "names": ["z"], "level": 0, "resolved": None}]),
    }
    result = dc.find_dead_exports(files)
    assert any(d["export"] == "z" for d in result["dead_exports"])


def test_repo_end_to_end(tmp_path):
    """Full CLI scan on a fixture repo finds a planted dead export."""
    from conftest import make_repo

    from repo_mri.cli import main

    repo = make_repo(
        {},
        commits=[
            {
                "files": {
                    "pkg/a.py": "exported = 1\nexported_unused = 2\n_dead_ok = 3\n",
                    "pkg/b.py": "from pkg.a import exported\nvalue = exported\n",
                },
                "author": "A",
            }
        ],
    )
    out_json = tmp_path / "r.json"
    code = main(["scan", str(repo), "--json", str(out_json), "--out", str(tmp_path / "r.html")])
    assert code == 0
    import json

    report = json.loads(out_json.read_text())
    dead = {(d["file"], d["export"]) for d in report["dead_code"]["dead_exports"]}
    assert ("pkg/a.py", "exported_unused") in dead
    assert ("pkg/a.py", "exported") not in dead
    assert ("pkg/a.py", "_dead_ok") not in dead