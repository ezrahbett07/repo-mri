"""Compare mode: diffing two report.json files."""
import json

from repo_mri.metrics import compare


def base_report():
    return {
        "schemaVersion": 1,
        "repo": {"name": "demo", "commits": 10},
        "files": [
            {"path": "a.py", "churn": 100, "commits": 3},
            {"path": "b.py", "churn": 50, "commits": 1},
        ],
        "graph": {"cycles": [["a.py", "b.py"]]},
        "knowledge": {"packages": [{"package": "apps/web", "bus_factor": 2}]},
        "dead_code": {"dead_exports": [{"file": "a.py", "export": "old_dead"}]},
        "dependencies": {
            "manifests": [{"manifest": "package.json", "unused": ["x"], "missing": []}]
        },
    }


def head_report():
    return {
        "schemaVersion": 1,
        "repo": {"name": "demo", "commits": 14},
        "files": [
            {"path": "a.py", "churn": 160, "commits": 5},
            {"path": "b.py", "churn": 30, "commits": 1},
            {"path": "c.py", "churn": 20, "commits": 2},
        ],
        "graph": {"cycles": [["a.py", "b.py"], ["c.py", "d.py"]]},
        "knowledge": {"packages": [{"package": "apps/web", "bus_factor": 1}]},
        "dead_code": {
            "dead_exports": [
                {"file": "a.py", "export": "old_dead"},
                {"file": "c.py", "export": "fresh_dead"},
            ]
        },
        "dependencies": {
            "manifests": [{"manifest": "package.json", "unused": ["x", "y"], "missing": ["z"]}]
        },
    }


def test_new_and_resolved_cycles():
    diff = compare.compare_reports(base_report(), head_report())
    new = [sorted(c) for c in diff["new_cycles"]]
    resolved = [sorted(c) for c in diff["resolved_cycles"]]
    assert new == [["c.py", "d.py"]]
    assert resolved == []


def test_resolved_cycle_when_head_cleaner():
    base = base_report()
    head = head_report()
    head["graph"]["cycles"] = []
    diff = compare.compare_reports(base, head)
    assert [sorted(c) for c in diff["resolved_cycles"]] == [["a.py", "b.py"]]
    assert diff["new_cycles"] == []


def test_new_dead_exports_only():
    diff = compare.compare_reports(base_report(), head_report())
    assert ("c.py", "fresh_dead") in diff["new_dead_exports"]
    assert ("a.py", "old_dead") not in diff["new_dead_exports"]


def test_churn_delta_ranking():
    diff = compare.compare_reports(base_report(), head_report())
    top = diff["churn_delta_top"]
    by_path = {row["path"]: row["delta"] for row in top}
    assert by_path["a.py"] == 60
    assert by_path["b.py"] == -20
    assert by_path["c.py"] == 20  # new file counted fully


def test_bus_factor_drop_detected():
    diff = compare.compare_reports(base_report(), head_report())
    assert diff["bus_factor_drops"] == [
        {"package": "apps/web", "from": 2, "to": 1}
    ]


def test_dep_drift():
    diff = compare.compare_reports(base_report(), head_report())
    assert diff["new_unused_deps"] == {"package.json": ["y"]}
    assert diff["new_missing_deps"] == {"package.json": ["z"]}


def test_verdict_priority():
    # priority: new cycles > new missing deps > bus factor drop > clean
    head = head_report()
    assert compare.compare_reports(base_report(), head)["verdict"] == "NEW_CYCLES"

    head["graph"]["cycles"] = []
    assert compare.compare_reports(base_report(), head)["verdict"] == "NEW_MISSING_DEPS"

    head["dependencies"]["manifests"][0]["missing"] = []
    assert compare.compare_reports(base_report(), head)["verdict"] == "BUS_FACTOR_DROP"

    head["knowledge"]["packages"][0]["bus_factor"] = 2
    assert compare.compare_reports(base_report(), head)["verdict"] == "CLEAN"


def test_schema_mismatch_rejected():
    head = head_report()
    head["schemaVersion"] = 99
    try:
        compare.compare_reports(base_report(), head)
    except ValueError as exc:
        assert "schema version mismatch" in str(exc)
        return
    raise AssertionError("expected ValueError")


def test_clean_when_nothing_changes():
    r = base_report()
    assert compare.compare_reports(r, json.loads(json.dumps(r)))["verdict"] == "CLEAN"


def test_cli_compare_end_to_end(tmp_path):
    from repo_mri.cli import main

    b = tmp_path / "b.json"
    h = tmp_path / "h.json"
    b.write_text(json.dumps(base_report()))
    h.write_text(json.dumps(head_report()))
    out = tmp_path / "d.json"
    code = main(["compare", "--base", str(b), "--head", str(h), "--out", str(out)])
    assert code == 0
    diff = json.loads(out.read_text())
    assert diff["verdict"] == "NEW_CYCLES"
    assert diff["new_missing_deps"] == {"package.json": ["z"]}