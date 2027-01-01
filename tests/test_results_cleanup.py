"""Tests for automatic cleanup of generated report directories."""

import os

from app.results_cleanup import cleanup_old_results, retention_settings

NOW = 1_800_000_000.0  # fixed epoch for deterministic ages
HOUR = 3600


def make_run(base, name, age_hours):
    path = base / name
    path.mkdir(parents=True)
    (path / "summary_report.html").write_text("<html></html>")
    mtime = NOW - age_hours * HOUR
    os.utime(path, (mtime, mtime))
    return path


def test_removes_runs_older_than_retention(tmp_path):
    make_run(tmp_path, "lifesearch_results_20270101_100000", age_hours=1)
    old = make_run(tmp_path, "lifesearch_results_20261230_100000", age_hours=72)

    removed = cleanup_old_results(str(tmp_path), retention_hours=24,
                                  max_runs=50, now=NOW)

    assert removed == [old.name]
    assert not old.exists()
    assert (tmp_path / "lifesearch_results_20270101_100000").exists()


def test_keeps_at_most_max_runs_most_recent(tmp_path):
    for i in range(5):
        make_run(tmp_path, f"lifesearch_results_20270101_10000{i}",
                 age_hours=i)

    removed = cleanup_old_results(str(tmp_path), retention_hours=24 * 365,
                                  max_runs=3, now=NOW)

    assert len(removed) == 2
    remaining = sorted(p.name for p in tmp_path.iterdir())
    assert remaining == [
        "lifesearch_results_20270101_100000",
        "lifesearch_results_20270101_100001",
        "lifesearch_results_20270101_100002",
    ]


def test_never_deletes_the_kept_run(tmp_path):
    fresh = make_run(tmp_path, "lifesearch_results_20270101_134548",
                     age_hours=0)
    # Even with zero retention and zero allowed runs, the run that was
    # just generated survives.
    removed = cleanup_old_results(str(tmp_path), retention_hours=0,
                                  max_runs=0, keep=str(fresh), now=NOW)

    assert removed == []
    assert fresh.exists()


def test_ignores_files_and_directories_outside_the_pattern(tmp_path):
    make_run(tmp_path, "lifesearch_results_20261201_100000", age_hours=999)
    other_dir = tmp_path / "keep_me"
    other_dir.mkdir()
    loose_file = tmp_path / "lifesearch_results_20261201_100001"
    loose_file.write_text("not a directory")
    notes = tmp_path / "notes.txt"
    notes.write_text("hello")

    cleanup_old_results(str(tmp_path), retention_hours=24, max_runs=50,
                        now=NOW)

    assert other_dir.exists()
    assert loose_file.exists()
    assert notes.exists()


def test_missing_results_dir_is_a_no_op(tmp_path):
    assert cleanup_old_results(str(tmp_path / "nope"), now=NOW) == []


def test_env_configuration(monkeypatch):
    monkeypatch.setenv("RESULTS_RETENTION_HOURS", "12")
    monkeypatch.setenv("RESULTS_MAX_RUNS", "10")
    assert retention_settings() == (12.0, 10)

    monkeypatch.setenv("RESULTS_RETENTION_HOURS", "not-a-number")
    monkeypatch.setenv("RESULTS_MAX_RUNS", "-5")
    assert retention_settings() == (24.0, 50)


def test_env_configuration_drives_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("RESULTS_RETENTION_HOURS", "1")
    monkeypatch.setenv("RESULTS_MAX_RUNS", "50")
    old = make_run(tmp_path, "lifesearch_results_20270101_100000",
                   age_hours=2)

    removed = cleanup_old_results(str(tmp_path), now=NOW)

    assert removed == [old.name]
    assert not old.exists()
