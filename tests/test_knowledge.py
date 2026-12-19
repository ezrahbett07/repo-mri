"""Knowledge/bus-factor metrics: hand-computed fixtures."""
from conftest import make_repo
from repo_mri.git_ingest import ingest
from repo_mri.metrics import knowledge as km


def loaded(repo):
    return ingest(repo).to_json_dict()["files"]


def test_bus_factor_split_evenly():
    # {a:4, b:4} -> one author reaches exactly 50% -> bus factor 1
    # {a:5, b:4, c:4} -> 5/13 = 38%; +4 = 69% -> bus factor 2
    assert km.bus_factor({"a@x": 4, "b@x": 4}) == 1
    assert km.bus_factor({"a@x": 5, "b@x": 4, "c@x": 4}) == 2
    assert km.bus_factor({"a@x": 4, "b@x": 3}) == 1


def test_bus_factor_single_owner():
    assert km.bus_factor({"a@x": 9, "b@x": 1}) == 1


def test_bus_factor_three_authors():
    # 4 of 10 -> 40%; +3 -> 70% -> bus factor 2
    assert km.bus_factor({"a@x": 4, "b@x": 3, "c@x": 3}) == 2


def test_bus_factor_empty():
    assert km.bus_factor({}) == 0


def test_package_aggregation():
    files = {
        "apps/web/a.ts": {"commits": 8, "author_commits": {"a@x": 6, "b@x": 2}, "last_commit": "2026-01-05T10:00:00+00:00"},
        "apps/web/b.ts": {"commits": 4, "author_commits": {"a@x": 4}, "last_commit": "2026-02-01T10:00:00+00:00"},
        "packages/core/c.ts": {"commits": 10, "author_commits": {"c@x": 10}, "last_commit": "2026-01-01T10:00:00+00:00"},
    }
    rows = km.package_knowledge(files)
    by_pkg = {r["package"]: r for r in rows}
    assert by_pkg["apps/web"]["files"] == 2
    assert by_pkg["apps/web"]["commits"] == 12
    assert by_pkg["apps/web"]["bus_factor"] == 1
    assert by_pkg["apps/web"]["top_author"] == "a@x"
    assert by_pkg["packages/core"]["bus_factor"] == 1


def test_stale_owners_threshold():
    # repo HEAD = 2026-06-01; stale window = 90 days -> before 2026-03-03
    files = {
        "fresh.ts": {"last_commit": "2026-05-20T10:00:00+00:00", "primary_author": "a@x", "last_author": "a@x"},
        "old.ts": {"last_commit": "2026-01-01T10:00:00+00:00", "primary_author": "b@x", "last_author": "b@x"},
    }
    stale = km.stale_owners(files)
    paths = [s["path"] for s in stale]
    assert "old.ts" in paths
    assert "fresh.ts" not in paths


def test_top_authors_ranking():
    files = {
        "a.ts": {"author_commits": {"a@x": 5, "b@x": 1}},
        "b.ts": {"author_commits": {"b@x": 4}},
    }
    top = km.top_authors(files)
    assert top[0]["author"] == "a@x"
    assert top[0]["commits"] == 5
    assert top[0]["files"] == 1
    assert abs(top[0]["share"] - 0.5) < 1e-9


def test_end_to_end_ingest_gives_per_author_counts():
    repo = make_repo(
        {},
        commits=[
            {"files": {"a.ts": "v1\n"}, "author": "Alice", "email": "a@x.dev"},
            {"files": {"a.ts": "v2\n", "b.ts": "v1\n"}, "author": "Bob", "email": "b@x.dev"},
            {"files": {"a.ts": "v3\n"}, "author": "Alice", "email": "a@x.dev"},
        ],
    )
    files = loaded(repo)
    a = next(f for f in files if f["path"] == "a.ts")
    assert a["author_commits"] == {"a@x.dev": 2, "b@x.dev": 1}
    assert a["commits"] == 3
    assert a["primary_author"] == "a@x.dev"
    assert abs(a["primary_share"] - 2 / 3) < 0.001  # JSON rounds to 3 decimals
    assert a["last_author"] == "a@x.dev"

    kn = km.to_json_dicts(files)
    row = next(r for r in kn["packages"] if r["package"] == "(root)")
    assert row["bus_factor"] == 1
    assert kn["top_authors"][0]["author"] == "a@x.dev"

    # same input as raw FileStat objects
    kn2 = km.to_json_dicts(ingest(repo).files)
    assert kn2["bus_factor_repo"] == kn["bus_factor_repo"]