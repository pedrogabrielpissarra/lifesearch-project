"""Tests for automatic HWC/HZGallery catalog updates.

No network: downloads are injected fakes. The rules under test are the
safety ones -- validate before replacing, keep the bundled snapshot as
fallback on any failure, respect the TTL cache, and never let an HTML
error/bot-wall page overwrite a catalog.
"""

import os

import pytest

from lifesearch import catalog_update as cu


class FakeResponse:
    def __init__(self, status_code=200, content=b"", headers=None):
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}


def hwc_csv(rows=1500, name_prefix="Planet", max_update="2026-01-15"):
    header = ("P_NAME,P_MASS,P_RADIUS,P_PERIOD,P_SEMI_MAJOR_AXIS,"
              "P_ECCENTRICITY,P_TEMP_EQUIL,P_ESI,P_HABITABLE,S_AGE,P_UPDATE")
    lines = [header]
    for i in range(rows):
        lines.append(
            f"{name_prefix}-{i} b,1.0,1.0,365.0,1.0,0.0,255.0,0.9,1,4.6,"
            f"{max_update}")
    return ("\n".join(lines) + "\n").encode()


@pytest.fixture
def data_dir(tmp_path):
    (tmp_path / "hwc.csv").write_bytes(hwc_csv(name_prefix="Old"))
    return str(tmp_path)


def test_validate_accepts_real_shape_and_reports_max_update():
    rows, max_update = cu.validate_catalog_bytes(
        hwc_csv(rows=1200), cu.CATALOGS["hwc"])
    assert rows == 1200
    assert max_update == "2026-01-15"


def test_validate_rejects_html_missing_columns_and_shrink():
    spec = cu.CATALOGS["hwc"]
    with pytest.raises(ValueError, match="HTML"):
        cu.validate_catalog_bytes(
            b"<!DOCTYPE html><html>One moment, please...</html>", spec)
    with pytest.raises(ValueError, match="missing expected columns"):
        cu.validate_catalog_bytes(b"P_NAME,P_MASS\nX b,1\n" * 2000, spec)
    with pytest.raises(ValueError, match="only .* rows"):
        cu.validate_catalog_bytes(hwc_csv(rows=10), spec)
    with pytest.raises(ValueError, match="shrank"):
        cu.validate_catalog_bytes(
            hwc_csv(rows=1500), spec, current_rows=5599)


def test_update_replaces_atomically_and_keeps_backup(data_dir):
    new = hwc_csv(name_prefix="New", max_update="2026-06-01")
    res = cu.update_catalog(
        "hwc", data_dir, force=True,
        fetcher=lambda u, h, t: FakeResponse(
            200, new, {"ETag": '"abc"', "Last-Modified": "Wed, 01 Jan 2026"}))
    assert res["status"] == "updated"
    assert res["rows"] == 1500
    assert res["catalog_max_update"] == "2026-06-01"
    assert open(os.path.join(data_dir, "hwc.csv"), "rb").read() == new
    backup = open(os.path.join(data_dir, "hwc.csv.bak"), "rb").read()
    assert b"Old-0 b" in backup


def test_update_unchanged_when_hash_matches(data_dir):
    same = open(os.path.join(data_dir, "hwc.csv"), "rb").read()
    first = cu.update_catalog(
        "hwc", data_dir, force=True,
        fetcher=lambda u, h, t: FakeResponse(200, same, {"ETag": '"x"'}))
    assert first["status"] == "unchanged"
    assert not os.path.exists(os.path.join(data_dir, "hwc.csv.bak"))


def test_ttl_skips_fresh_check_and_304_refreshes(data_dir, monkeypatch):
    monkeypatch.setenv("LIFESEARCH_CATALOG_TTL_HOURS", "24")
    calls = []

    def fetcher(url, headers, timeout):
        calls.append(headers)
        return FakeResponse(304)

    # First check records metadata (304 path needs a prior etag to be
    # realistic, but the updater must handle it regardless).
    res = cu.update_catalog("hwc", data_dir, force=True,
                            fetcher=fetcher, now=1_000_000.0)
    assert res["status"] == "unchanged"
    # Within TTL: no new download.
    res = cu.update_catalog("hwc", data_dir,
                            fetcher=fetcher, now=1_000_000.0 + 3600)
    assert res["status"] == "skipped_fresh"
    assert len(calls) == 1
    # After TTL: checks again.
    res = cu.update_catalog("hwc", data_dir,
                            fetcher=fetcher, now=1_000_000.0 + 25 * 3600)
    assert res["status"] == "unchanged"
    assert len(calls) == 2


@pytest.mark.parametrize("fetcher", [
    lambda u, h, t: (_ for _ in ()).throw(ConnectionError("down")),
    lambda u, h, t: FakeResponse(503, b"unavailable"),
    lambda u, h, t: FakeResponse(
        200, b"<!DOCTYPE html><title>One moment, please...</title>"),
    lambda u, h, t: FakeResponse(200, b"P_NAME\nonly-one\n"),
])
def test_any_failure_keeps_bundled_catalog(data_dir, fetcher):
    before = open(os.path.join(data_dir, "hwc.csv"), "rb").read()
    res = cu.update_catalog("hwc", data_dir, force=True, fetcher=fetcher)
    assert res["status"] == "failed_fallback"
    assert open(os.path.join(data_dir, "hwc.csv"), "rb").read() == before


def test_hzgallery_spec_and_auto_update_switch(monkeypatch):
    spec = cu.CATALOGS["hzgallery"]
    header = "PLANET,OHZIN,CHZIN,CHZOUT,OHZOUT,TEQA"
    body = ("\n".join([header] + [f"P-{i} b,0.9,1.0,1.8,1.9,255"
                                   for i in range(1500)]) + "\n").encode()
    rows, _ = cu.validate_catalog_bytes(body, spec)
    assert rows == 1500

    monkeypatch.setenv("LIFESEARCH_CATALOG_AUTO_UPDATE", "0")
    assert cu.auto_update_enabled() is False
    monkeypatch.setenv("LIFESEARCH_CATALOG_AUTO_UPDATE", "1")
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "x")
    assert cu.auto_update_enabled() is False  # never in tests
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    assert cu.auto_update_enabled() is True


def test_bundled_catalogs_pass_validation():
    """The snapshots shipped in the repo satisfy the update validator."""
    data_dir = os.path.join(os.path.dirname(__file__), "..",
                            "lifesearch", "data")
    for name, spec in cu.CATALOGS.items():
        with open(os.path.join(data_dir, spec["filename"]), "rb") as fh:
            rows, _ = cu.validate_catalog_bytes(fh.read(), spec)
        assert rows >= spec["min_rows"], name
