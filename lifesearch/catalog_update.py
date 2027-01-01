"""Automatic updates for the bundled HWC and HZGallery CSV catalogs.

The Habitable Worlds Catalog (PHL @ UPR Arecibo) publishes its full
catalog as a CSV download linked from https://phl.upr.edu/hwc/data
(https://www.hpcf.upr.edu/~abel/phl/hwc/data/hwc.csv), and the Habitable
Zone Gallery publishes https://www.hzgallery.org/table.csv.  This module
periodically re-downloads those files so a long-running deployment does
not keep serving a years-old snapshot.

Safety rules, in order:

* A download is only accepted after validation: it must parse as CSV,
  contain every column LifeSearch relies on, name a plausible number of
  planets, and not shrink drastically versus the catalog already on
  disk.  An HTML error/bot-wall page therefore never replaces data.
* Replacement is atomic (write to a temp file in the same directory,
  then ``os.replace``) and the previous file is kept as ``<name>.bak``.
* Any failure (network, HTTP status, invalid content) keeps the current
  catalog untouched: the bundled snapshot is always the fallback.
* Checks are cached: after a check, the next one is skipped until the
  TTL expires (``LIFESEARCH_CATALOG_TTL_HOURS``, default 168 = 7 days).
  Conditional requests (ETag / Last-Modified) avoid re-downloading an
  unchanged catalog.  ``force=True`` (or ``--force`` on the CLI) bypasses
  the TTL.
* On app startup the check runs in a daemon background thread, so it
  never blocks serving requests.  Disable it with
  ``LIFESEARCH_CATALOG_AUTO_UPDATE=0``.

Run on demand with::

    python -m lifesearch.catalog_update [--force] [--catalog hwc|hzgallery]
"""

import argparse
import csv
import hashlib
import io
import json
import logging
import os
import shutil
import tempfile
import threading
import time

import requests

logger = logging.getLogger(__name__)

DEFAULT_TTL_HOURS = 168.0  # 7 days
DEFAULT_TIMEOUT_SECONDS = 30.0

CATALOGS = {
    "hwc": {
        "label": "Habitable Worlds Catalog (HWC)",
        "filename": "hwc.csv",
        "url_env": "LIFESEARCH_HWC_URL",
        "default_url": "https://www.hpcf.upr.edu/~abel/phl/hwc/data/hwc.csv",
        "name_column": "P_NAME",
        "required_columns": {
            "P_NAME", "P_MASS", "P_RADIUS", "P_PERIOD",
            "P_SEMI_MAJOR_AXIS", "P_ECCENTRICITY", "P_TEMP_EQUIL",
            "P_ESI", "P_HABITABLE", "S_AGE",
        },
        "min_rows": 1000,
    },
    "hzgallery": {
        "label": "Habitable Zone Gallery (HZGallery)",
        "filename": "table-hzgallery.csv",
        "url_env": "LIFESEARCH_HZGALLERY_URL",
        "default_url": "https://www.hzgallery.org/table.csv",
        "name_column": "PLANET",
        "required_columns": {
            "PLANET", "OHZIN", "CHZIN", "CHZOUT", "OHZOUT", "TEQA",
        },
        "min_rows": 1000,
    },
}

_update_lock = threading.Lock()


def _env_float(name, default):
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        logger.warning("Ignoring invalid %s=%r; using %s", name, raw, default)
        return default
    return value if value >= 0 else default


def catalog_ttl_hours():
    return _env_float("LIFESEARCH_CATALOG_TTL_HOURS", DEFAULT_TTL_HOURS)


def auto_update_enabled():
    raw = os.environ.get("LIFESEARCH_CATALOG_AUTO_UPDATE", "1")
    if str(raw).strip().lower() in ("0", "false", "no", "off"):
        return False
    # Never hit the network just because the test suite built the app.
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return True


def _metadata_path(data_dir, spec):
    return os.path.join(data_dir, f".{spec['filename']}.catalog.json")


def _read_metadata(data_dir, spec):
    try:
        with open(_metadata_path(data_dir, spec), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_metadata(data_dir, spec, metadata):
    path = _metadata_path(data_dir, spec)
    try:
        fd, tmp = tempfile.mkstemp(dir=data_dir, prefix=".catalog-meta-")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(metadata, fh, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except OSError as exc:  # pragma: no cover - read-only data dir
        logger.warning("Could not write catalog metadata %s: %s", path, exc)


def validate_catalog_bytes(content, spec, current_rows=None):
    """Validate downloaded catalog bytes; return (row_count, max_update).

    Raises ValueError with a human-readable reason when the content is
    not a plausible catalog (HTML page, missing columns, too few rows,
    or a drastic shrink versus the catalog already on disk).
    """
    if not content:
        raise ValueError("empty download")
    head = content[:512].lstrip().lower()
    if head.startswith(b"<!doctype") or head.startswith(b"<html"):
        raise ValueError("download is an HTML page, not a CSV catalog")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"download is not UTF-8 text: {exc}") from exc

    reader = csv.DictReader(io.StringIO(text))
    columns = {c.strip() for c in (reader.fieldnames or []) if c}
    missing = spec["required_columns"] - columns
    if missing:
        raise ValueError(
            "missing expected columns: " + ", ".join(sorted(missing)))

    name_column = spec["name_column"]
    rows = 0
    named = 0
    max_update = None
    for row in reader:
        rows += 1
        if str(row.get(name_column) or "").strip():
            named += 1
        update = str(row.get("P_UPDATE") or "").strip()
        if update and (max_update is None or update > max_update):
            max_update = update

    if rows < spec["min_rows"]:
        raise ValueError(
            f"only {rows} rows, expected at least {spec['min_rows']}")
    if named < rows * 0.9:
        raise ValueError(
            f"only {named} of {rows} rows name a planet in {name_column}")
    if current_rows and rows < current_rows * 0.5:
        raise ValueError(
            f"catalog shrank from {current_rows} to {rows} rows; "
            "refusing to replace")
    return rows, max_update


def _current_row_count(path):
    try:
        with open(path, "rb") as fh:
            return max(sum(1 for _ in fh) - 1, 0)
    except OSError:
        return None


def update_catalog(name, data_dir, force=False, fetcher=None, now=None):
    """Check one catalog for a newer upstream version.

    Returns a status dict; never raises for network/content problems --
    on any failure the catalog already on disk is kept (fallback).
    ``fetcher(url, headers, timeout)`` must return an object with
    ``status_code``, ``content`` and ``headers`` (requests-compatible);
    it is injectable for tests.
    """
    spec = CATALOGS[name]
    now = time.time() if now is None else now
    target = os.path.join(data_dir, spec["filename"])
    metadata = _read_metadata(data_dir, spec)
    result = {"catalog": name, "path": target}

    ttl_seconds = catalog_ttl_hours() * 3600
    last_check = metadata.get("checked_at")
    if (not force and isinstance(last_check, (int, float))
            and now - last_check < ttl_seconds and os.path.exists(target)):
        result.update(status="skipped_fresh",
                      rows=metadata.get("rows"),
                      checked_at=last_check)
        logger.debug("%s catalog check skipped (within TTL)", name)
        return result

    url = os.environ.get(spec["url_env"]) or spec["default_url"]
    headers = {"User-Agent": "LifeSearch catalog updater"}
    if metadata.get("etag"):
        headers["If-None-Match"] = metadata["etag"]
    if metadata.get("last_modified"):
        headers["If-Modified-Since"] = metadata["last_modified"]
    timeout = _env_float("LIFESEARCH_CATALOG_TIMEOUT_SECONDS",
                         DEFAULT_TIMEOUT_SECONDS)
    fetch = fetcher or (
        lambda u, h, t: requests.get(u, headers=h, timeout=t))

    try:
        response = fetch(url, headers, timeout)
    except Exception as exc:
        logger.warning("%s catalog download failed (%s); keeping %s",
                       name, exc, target)
        metadata.update(checked_at=now, status="failed_fallback",
                        error=str(exc), source_url=url)
        _write_metadata(data_dir, spec, metadata)
        result.update(status="failed_fallback", error=str(exc))
        return result

    if response.status_code == 304:
        metadata.update(checked_at=now, status="unchanged", source_url=url)
        _write_metadata(data_dir, spec, metadata)
        result.update(status="unchanged", rows=metadata.get("rows"))
        logger.info("%s catalog unchanged upstream (304)", name)
        return result
    if response.status_code != 200:
        error = f"HTTP {response.status_code}"
        logger.warning("%s catalog download failed (%s); keeping %s",
                       name, error, target)
        metadata.update(checked_at=now, status="failed_fallback",
                        error=error, source_url=url)
        _write_metadata(data_dir, spec, metadata)
        result.update(status="failed_fallback", error=error)
        return result

    content = response.content
    digest = hashlib.sha256(content).hexdigest()
    try:
        rows, max_update = validate_catalog_bytes(
            content, spec, current_rows=_current_row_count(target))
    except ValueError as exc:
        logger.warning("%s catalog download rejected (%s); keeping %s",
                       name, exc, target)
        metadata.update(checked_at=now, status="failed_fallback",
                        error=str(exc), source_url=url)
        _write_metadata(data_dir, spec, metadata)
        result.update(status="failed_fallback", error=str(exc))
        return result

    new_metadata = {
        "checked_at": now,
        "source_url": url,
        "rows": rows,
        "sha256": digest,
        "etag": response.headers.get("ETag"),
        "last_modified": response.headers.get("Last-Modified"),
        "catalog_max_update": max_update,
    }
    current_digest = None
    if os.path.exists(target):
        with open(target, "rb") as fh:
            current_digest = hashlib.sha256(fh.read()).hexdigest()
    if digest in (metadata.get("sha256"), current_digest) \
            and os.path.exists(target):
        new_metadata["status"] = "unchanged"
        _write_metadata(data_dir, spec, new_metadata)
        result.update(status="unchanged", rows=rows,
                      catalog_max_update=max_update)
        logger.info("%s catalog already up to date (%s rows)", name, rows)
        return result

    # Atomic replacement, keeping the previous catalog as backup.
    os.makedirs(data_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=data_dir, prefix=f".{spec['filename']}-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
        if os.path.exists(target):
            shutil.copyfile(target, target + ".bak")
        os.replace(tmp, target)
    except OSError as exc:
        logger.warning("%s catalog could not be written (%s); keeping %s",
                       name, exc, target)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        result.update(status="failed_fallback", error=str(exc))
        return result

    new_metadata["status"] = "updated"
    _write_metadata(data_dir, spec, new_metadata)
    result.update(status="updated", rows=rows,
                  catalog_max_update=max_update)
    logger.info("%s catalog updated from %s (%s rows, max P_UPDATE %s)",
                name, url, rows, max_update)
    return result


def update_all_catalogs(data_dir, force=False, fetcher=None):
    """Update every bundled catalog; returns {name: status dict}."""
    with _update_lock:
        return {
            name: update_catalog(name, data_dir, force=force,
                                 fetcher=fetcher)
            for name in CATALOGS
        }


def start_catalog_update_in_background(data_dir):
    """Kick off a catalog check in a daemon thread; never blocks startup."""
    if not auto_update_enabled():
        logger.debug("Catalog auto-update disabled")
        return None

    def _run():
        try:
            results = update_all_catalogs(data_dir)
            for name, res in results.items():
                logger.info("Catalog %s: %s", name, res.get("status"))
        except Exception:  # pragma: no cover - defensive
            logger.exception("Background catalog update failed")

    thread = threading.Thread(target=_run, name="catalog-update",
                              daemon=True)
    thread.start()
    return thread


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Download the latest HWC / HZGallery catalogs, "
                    "validating them before replacing the bundled CSVs.")
    parser.add_argument("--force", action="store_true",
                        help="ignore the TTL cache and check now")
    parser.add_argument("--catalog", choices=sorted(CATALOGS),
                        help="update only this catalog (default: all)")
    parser.add_argument(
        "--data-dir",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "data"),
        help="directory holding hwc.csv / table-hzgallery.csv")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(levelname)s %(message)s")
    names = [args.catalog] if args.catalog else list(CATALOGS)
    for name in names:
        res = update_catalog(name, args.data_dir, force=args.force)
        print(f"{name}: {res['status']}"
              + (f" ({res['rows']} rows)" if res.get("rows") else "")
              + (f" - {res['error']}" if res.get("error") else ""))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
