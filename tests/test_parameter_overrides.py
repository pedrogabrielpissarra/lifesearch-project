"""Editable-field overrides: supposing/editing values before the reports.

Regression tests for the inconsistencies found when a user fills a missing
parameter (or edits an existing one) in the "Edit Planet Parameters" fields:
- supposed mass did not change ESI (density was missing/stale);
- editing mass/radius kept the old density and pl_bmassj;
- clearing a field was silently refilled by the HWC catalog;
- a decimal comma ("5,6") or any non-numeric text crashed the results page.
"""
import copy
import os
import tempfile

import pytest

from lifesearch.data import (
    apply_parameter_overrides,
    load_hwc_catalog,
    load_hzgallery_catalog,
    merge_data_sources,
    normalize_name,
    parse_parameter_overrides,
)
from lifesearch.lifesearch_main import classify_planet, process_planet_data
from lifesearch import reports

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "lifesearch", "data")
WEIGHTS = {
    "habitability": {"Size": 1.0, "Density": 1.0, "Habitable Zone": 1.0},
    "phi": {k: 1.0 for k in
            ("Solid Surface", "Stable Energy", "Life Compounds", "Stable Orbit")},
}

LHS1140B = dict(pl_name="LHS 1140 b", hostname="LHS 1140", pl_rade=1.73,
                pl_masse=5.6, pl_bmassj=5.6 / 317.83, pl_dens=5.96,
                pl_eqt=226, pl_orbper=24.7, pl_orbsmax=0.0946,
                pl_orbeccen=0.0, st_teff=3096, st_rad=0.216, st_mass=0.184,
                st_age=5.0, st_spectype="M4.5V", sy_dist=15.0)
KEPLER22B = dict(pl_name="Kepler-22 b", hostname="Kepler-22", pl_rade=2.38,
                 pl_masse=9.1, pl_dens=3.72, pl_eqt=262, pl_orbper=289.9,
                 pl_orbsmax=0.849, pl_orbeccen=0.0, st_teff=5518,
                 st_rad=0.979, st_mass=0.97, st_age=4.0,
                 st_spectype="G5V", sy_dist=190.0)


@pytest.fixture(scope="module")
def catalogs():
    return (load_hwc_catalog(os.path.join(DATA_DIR, "hwc.csv")),
            load_hzgallery_catalog(os.path.join(DATA_DIR, "table-hzgallery.csv")))


def run_flow(api_data, typed_name, overrides_text, catalogs):
    """Mirror routes.results: merge catalogs, then apply editable overrides."""
    hwc_df, hz_df = catalogs
    api = copy.deepcopy(api_data)
    normalized = normalize_name(api.get("pl_name", typed_name))
    combined = merge_data_sources(api, hwc_df, hz_df, normalized)
    overrides = parse_parameter_overrides(overrides_text)
    current = overrides.get(normalize_name(typed_name)) or overrides.get(normalized, {})
    if current:
        combined = apply_parameter_overrides(combined, current)
    return combined, process_planet_data(normalized, combined, WEIGHTS)


def esi(result):
    return result["scores_for_report"]["ESI"][0]


def test_parse_decimal_comma_and_cleared_field():
    parsed = parse_parameter_overrides("LHS 1140 b: pl_masse=5,6; pl_eqt=")
    assert parsed["lhs1140b"] == {"pl_masse": 5.6, "pl_eqt": None}


def test_supposed_mass_recalculates_esi_and_sephi(catalogs):
    api = {**LHS1140B, "pl_masse": None, "pl_bmassj": None, "pl_dens": None}
    _, supposed = run_flow(api, "LHS 1140 b", "LHS 1140 b: pl_masse=5.6", catalogs)
    _, different = run_flow(api, "LHS 1140 b", "LHS 1140 b: pl_masse=1.0", catalogs)
    # Density is derived from the supposed mass, so ESI actually moves.
    assert esi(supposed) == pytest.approx(87.77, abs=0.1)
    assert esi(different) < esi(supposed) - 10
    assert supposed["sephi_scores_for_report"]["SEPHI"][0] == pytest.approx(95.33, abs=0.5)


def test_supposed_temperature_wins_over_hwc(catalogs):
    api = {**KEPLER22B, "pl_eqt": None}  # HWC would fill 243.87 K
    combined, result = run_flow(api, "Kepler-22 b", "Kepler-22 b: pl_eqt=262", catalogs)
    assert combined["pl_eqt"] == 262.0
    assert result["scores_for_report"]["SPH"][0] == 40
    assert esi(result) == pytest.approx(79.47, abs=0.1)


def test_clearing_a_field_is_respected_not_refilled(catalogs):
    combined, result = run_flow(KEPLER22B, "Kepler-22 b", "Kepler-22 b: pl_eqt=", catalogs)
    assert combined["pl_eqt"] is None
    assert result["scores_for_report"]["SPH"][0] is None  # Not enough data


def test_editing_mass_recomputes_density_and_bmassj(catalogs):
    combined, result = run_flow(LHS1140B, "LHS 1140 b", "LHS 1140 b: pl_masse=1.0", catalogs)
    assert combined["pl_dens"] == pytest.approx(5.51 / 1.73 ** 3, rel=1e-6)
    assert combined["pl_bmassj"] == pytest.approx(1.0 / 317.83, rel=1e-6)
    assert result["planet_data_dict"]["pl_dens"] == "1.06"
    assert esi(result) == pytest.approx(66.54, abs=0.1)


def test_explicit_density_override_is_kept(catalogs):
    combined, _ = run_flow(
        LHS1140B, "LHS 1140 b", "LHS 1140 b: pl_masse=1.0; pl_dens=5.51", catalogs)
    assert combined["pl_dens"] == 5.51


def test_non_numeric_override_does_not_crash(catalogs):
    combined, result = run_flow(
        LHS1140B, "LHS 1140 b", "LHS 1140 b: pl_masse=abc; pl_eqt=xyz", catalogs)
    assert combined["pl_masse"] == 5.6  # invalid edits ignored, originals kept
    assert esi(result) == pytest.approx(87.77, abs=0.1)
    assert classify_planet("abc", "xyz", None).startswith("Unknown")


def test_decimal_comma_override_end_to_end(catalogs):
    api = {**LHS1140B, "pl_masse": None, "pl_bmassj": None, "pl_dens": None}
    combined, result = run_flow(api, "LHS 1140 b", "LHS 1140 b: pl_masse=5,6", catalogs)
    assert combined["pl_masse"] == 5.6
    assert esi(result) == pytest.approx(87.77, abs=0.1)


def test_reports_agree_with_supposed_values(catalogs):
    from app import create_app
    from app.routes import get_template_env

    _, lhs = run_flow({**LHS1140B, "pl_masse": None, "pl_bmassj": None, "pl_dens": None},
                      "LHS 1140 b", "LHS 1140 b: pl_masse=5.6", catalogs)
    _, kep = run_flow({**KEPLER22B, "pl_eqt": None},
                      "Kepler-22 b", "Kepler-22 b: pl_eqt=262", catalogs)
    app = create_app()
    with app.app_context():
        env = get_template_env()
        with tempfile.TemporaryDirectory() as tmp:
            paths = [
                reports.generate_planet_report_html(
                    lhs["planet_data_dict"], lhs["scores_for_report"],
                    lhs["sephi_scores_for_report"], {}, env, tmp, "lhs1140b"),
                reports.generate_summary_report_html([lhs, kep], env, tmp),
                reports.generate_combined_report_html([lhs, kep], env, tmp),
            ]
            htmls = [open(p, encoding="utf-8", errors="ignore").read() for p in paths]
    for html in htmls:  # same ESI/SEPHI in individual, summary and combined
        assert "87.77" in html and "95.33" in html
    assert "79.47" in htmls[1] and "79.47" in htmls[2]
