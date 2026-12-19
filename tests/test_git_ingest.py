from conftest import git, make_repo
from repo_mri.git_ingest import GitError, ingest


def test_ingest_known_commits(tmp_path):
    repo = make_repo(
        {},
        commits=[
            {"files": {"a.py": "x = 1\n"}, "author": "Alice", "email": "alice@x.dev"},
            {"files": {"a.py": "x = 1\ny = 2\n", "b.py": "print(1)\n"}, "author": "Bob", "email": "bob@x.dev"},
        ],
    )
    result = ingest(repo)
    assert result.commit_count == 2
    assert set(result.authors.values()) == {"Alice", "Bob"}
    assert result.files["a.py"].added == 2
    assert result.files["a.py"].churn == 2
    assert result.files["b.py"].added == 1
    assert result.files["a.py"].commits == 2
    assert result.files["a.py"].authors == {"alice@x.dev", "bob@x.dev"}
    assert result.files["b.py"].authors == {"bob@x.dev"}


def test_ingest_first_last_seen():
    repo = make_repo(
        {},
        commits=[
            {"files": {"a.py": "v1\n"}, "author": "Alice"},
            {"files": {"a.py": "v2\n"}, "author": "Bob"},
        ],
    )
    result = ingest(repo)
    fs = result.files["a.py"]
    assert fs.first_seen_iso != ""
    assert fs.last_commit_iso >= fs.first_seen_iso


def test_ingest_renames_are_delete_plus_add():
    repo = make_repo({}, commits=[{"files": {"old.py": "v1\n"}}])
    git(repo, "mv", "old.py", "new.py")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "rename")
    result = ingest(repo)
    # --no-renames: appears as delete of old + add of new
    assert result.files["old.py"].deleted == 1
    assert result.files["new.py"].added == 1


def test_ingest_max_commits():
    repo = make_repo({}, commits=[{"files": {f"f{i}.py": "x\n"}} for i in range(5)])
    result = ingest(repo, max_commits=2)
    assert result.commit_count == 2


def test_ingest_not_a_repo(tmp_path):
    try:
        ingest(tmp_path)
    except GitError:
        return
    raise AssertionError("expected GitError")


def test_deletion_numstat_parsed():
    repo = make_repo({}, commits=[{"files": {"a.py": "v1\n"}}])
    (repo / "a.py").unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "remove")
    result = ingest(repo)
    assert result.files["a.py"].deleted == 1