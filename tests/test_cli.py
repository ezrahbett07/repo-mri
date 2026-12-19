"""End-to-end: CLI scan of a generated repo through to the HTML report."""
import json

from conftest import make_repo
from repo_mri.cli import main


def test_cli_scan_end_to_end(tmp_path, capsys):
    repo = make_repo(
        {},
        commits=[
            {"files": {"a.py": "def f():\n    if True:\n        return 1\n"}, "author": "Alice"},
            {"files": {"a.py": "def f():\n    if True:\n        return 1\n" + "# pad\n" * 60, "b.py": "print(1)\n"}, "author": "Bob"},
        ],
    )
    out_html = tmp_path / "r.html"
    out_json = tmp_path / "r.json"
    code = main(["scan", str(repo), "--out", str(out_html), "--json", str(out_json)])
    assert code == 0
    assert out_html.exists() and out_json.exists()

    report = json.loads(out_json.read_text())
    assert report["schemaVersion"] == 1
    assert report["metrics"]["churn_hotspots"][0]["path"] == "a.py"
    assert report["python_analysis"]["a.py"]["complexity_score"] >= 2

    html = out_html.read_text()
    assert "a.py" in html and "b.py" in html
    out = capsys.readouterr().out
    assert "wrote" in out