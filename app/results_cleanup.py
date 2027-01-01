"""Automatic cleanup of generated LifeSearch report directories.

Every analysis run creates a ``lifesearch_results_YYYYMMDD_HHMMSS``
directory with HTML reports and charts. On a hosted instance those
directories would accumulate forever, so old runs are flushed:

* runs older than ``RESULTS_RETENTION_HOURS`` (default 24) are removed;
* at most ``RESULTS_MAX_RUNS`` (default 50) most recent runs are kept.

Only directories matching the generated-run naming pattern are ever
removed. Anything else in the results directory is left untouched, and
the directory passed as ``keep`` (the run that was just generated) is
never deleted.
"""

import logging
import os
import re
import shutil
import time

logger = logging.getLogger(__name__)

RUN_DIR_PATTERN = re.compile(r"^lifesearch_results_\d{8}_\d{6}(_\d+)?$")

DEFAULT_RETENTION_HOURS = 24.0
DEFAULT_MAX_RUNS = 50


def _env_number(name, default, cast):
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = cast(raw)
    except (TypeError, ValueError):
        logger.warning("Invalid %s=%r; using default %s", name, raw, default)
        return default
    if value < 0:
        logger.warning("Negative %s=%r; using default %s", name, raw, default)
        return default
    return value


def retention_settings():
    """Return (retention_hours, max_runs) from the environment."""
    hours = _env_number("RESULTS_RETENTION_HOURS", DEFAULT_RETENTION_HOURS, float)
    max_runs = _env_number("RESULTS_MAX_RUNS", DEFAULT_MAX_RUNS, int)
    return hours, max_runs


def cleanup_old_results(results_dir, retention_hours=None, max_runs=None,
                        keep=None, now=None):
    """Remove old generated report directories from ``results_dir``.

    Args:
        results_dir: Directory containing the generated run directories.
        retention_hours: Delete runs older than this many hours.
            Defaults to the ``RESULTS_RETENTION_HOURS`` env var (24).
        max_runs: Keep at most this many most recent runs.
            Defaults to the ``RESULTS_MAX_RUNS`` env var (50).
        keep: Path (or name) of a run directory that must never be
            deleted, typically the one that was just generated.
        now: Current epoch time, injectable for tests.

    Returns:
        List of directory names that were removed.
    """
    if retention_hours is None or max_runs is None:
        env_hours, env_max = retention_settings()
        if retention_hours is None:
            retention_hours = env_hours
        if max_runs is None:
            max_runs = env_max

    if not results_dir or not os.path.isdir(results_dir):
        return []

    keep_name = os.path.basename(os.path.normpath(keep)) if keep else None
    now = time.time() if now is None else now
    cutoff = now - retention_hours * 3600

    runs = []
    for name in os.listdir(results_dir):
        if not RUN_DIR_PATTERN.match(name):
            continue
        path = os.path.join(results_dir, name)
        if os.path.islink(path) or not os.path.isdir(path):
            continue
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        runs.append((mtime, name, path))

    # Most recent first; name breaks ties deterministically.
    runs.sort(key=lambda item: (item[0], item[1]), reverse=True)

    removed = []
    for index, (mtime, name, path) in enumerate(runs):
        if name == keep_name:
            continue
        too_old = mtime < cutoff
        beyond_limit = index >= max_runs
        if not (too_old or beyond_limit):
            continue
        try:
            shutil.rmtree(path)
            removed.append(name)
        except OSError as exc:  # pragma: no cover - filesystem dependent
            logger.warning("Could not remove old results %s: %s", path, exc)

    if removed:
        logger.info(
            "Cleaned up %d old LifeSearch result run(s) from %s",
            len(removed), results_dir,
        )
    return removed
