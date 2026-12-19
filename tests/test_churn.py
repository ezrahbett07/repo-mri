from repo_mri.metrics import churn as churn_metrics


def test_score_ordering_and_percentiles():
    files = {
        "a.py": {"churn": 100, "complexity": 10, "commits": 5, "authors": 2},
        "b.py": {"churn": 50, "complexity": 4, "commits": 1, "authors": 1},
        "c.py": {"churn": 10, "complexity": 1, "commits": 1, "authors": 1},
    }
    hotspots = churn_metrics.score_files(files)
    assert [h.path for h in hotspots] == ["a.py", "b.py", "c.py"]
    assert hotspots[0].score == 1000
    assert hotspots[0].percentile == 100.0
    assert hotspots[-1].percentile == 0.0
    assert hotspots[1].percentile == 50.0


def test_score_matches_hand_computation():
    files = {f"f{i}.py": {"churn": i * 10, "complexity": i, "commits": 1, "authors": 1} for i in range(1, 11)}
    hotspots = churn_metrics.score_files(files)
    # score = churn*complexity = 10*i^2 -> strictly increasing with i
    assert hotspots[0].path == "f10.py"
    assert hotspots[0].score == 1000


def test_empty():
    assert churn_metrics.score_files({}) == []