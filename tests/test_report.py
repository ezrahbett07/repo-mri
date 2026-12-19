import json

from repo_mri.metrics import churn as churn_metrics
from repo_mri.report import html as html_report
from repo_mri.report import schema as report_schema


def make_report():
    ingest_dict = {
        "repo": "demo",
        "commit_count": 3,
        "since": None,
        "until": None,
        "authors": [{"email": "a@x.dev", "name": "A"}],
        "files": [
            {"path": "a.py", "added": 10, "deleted": 0, "churn": 10, "commits": 2, "author_count": 1},
            {"path": "b.ts", "added": 40, "deleted": 4, "churn": 44, "commits": 3, "author_count": 2},
        ],
    }
    hotspots = churn_metrics.to_json_dict(
        churn_metrics.score_files({"a.py": {"churn": 100, "complexity": 10, "commits": 2, "authors": 1}})
    )
    return report_schema.build_report(
        repo_name="demo",
        ingest=ingest_dict,
        python_files={"a.py": {"complexity_score": 10, "parse_ok": True}},
        hotspots=hotspots,
        analyzer_notes=["note one"],
    )


def test_schema_version_and_keys():
    report = make_report()
    assert report["schemaVersion"] == 1
    assert set(report.keys()) == {
        "schemaVersion",
        "repo",
        "files",
        "python_analysis",
        "metrics",
        "graph",
        "knowledge",
        "dead_code",
        "dependencies",
        "analyzer",
    }
    assert report["metrics"]["churn_hotspots"][0]["path"] == "a.py"


def test_html_renders_core_markers():
    report = make_report()
    html = html_report.render_html(report)
    assert "<title>repo-mri — demo</title>" in html
    assert "a.py" in html
    assert "note one" in html
    assert "window.__REPORT__" in html
    assert "<svg viewBox" in html
    assert "regex + tsconfig paths" in html


def test_html_is_self_contained():
    html = html_report.render_html(make_report())
    assert "http://" not in html.replace("http://www.w3.org", "")
    assert "https://" not in html


def test_report_json_serializable():
    report = make_report()
    json.dumps(report)  # must not raise