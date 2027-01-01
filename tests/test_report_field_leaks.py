"""Regression tests for raw catalog values leaking into report fields.

Seen live on 2027-01-01: K2-18 b's individual report showed Surface
Gravity 284.00 (its equilibrium temperature), and the summary report
showed Habitable Zone Position 627.3 / 375.8 (HZGallery TEQA numbers)
instead of a readable position.  The same audit found metallicity
"N/A dex" next to a 90% score (st_met vs legacy st_metfe) and literal
"None" star types.
"""
import math
import os

from jinja2 import Environment, FileSystemLoader

from lifesearch import reports
from lifesearch.reports import (
    habitable_zone_description,
    surface_gravity_display,
)

INSUFFICIENT = "Not enough data to calculate"

K218B = {
    "pl_name": "K2-18 b", "hostname": "K2-18", "pl_masse": 8.92,
    "pl_rade": 2.37, "pl_dens": 4.11, "pl_eqt": 284.0,
    "pl_orbsmax": 0.1429, "pl_orbper": 32.94, "pl_orbeccen": 0.20,
    "st_spectype": "M2.5 V", "st_teff": 3457, "st_rad": 0.41,
    "st_mass": 0.36, "st_lum": -1.60, "sy_dist": 38.0,
    "classification": "Superterran | Mesoplanet",
}
KEPLER22B = {
    "pl_name": "Kepler-22 b", "hostname": "Kepler-22", "pl_masse": 9.1,
    "pl_rade": 2.10, "pl_dens": 5.20, "pl_eqt": 279.0,
    "pl_orbsmax": 0.849, "pl_orbper": 289.9, "pl_orbeccen": 0.72,
    "st_spectype": "G5 V", "st_teff": 5518, "st_rad": 0.98,
    "st_mass": 0.97, "st_lum": -0.03, "st_age": 7.0, "st_met": -0.26,
    "sy_dist": 195.0, "classification": "Superterran",
}
# HZGallery rows: (OHZIN, CHZIN, CHZOUT, OHZOUT, TEQA).  TEQA is a raw
# temperature number, not a description.
K218B_HZ = (0.120, 0.153, 0.297, 0.313, 375.8)
KEPLER22B_HZ = (0.619, 0.784, 1.389, 1.465, 627.3)


def _env():
    templates = os.path.join(os.path.dirname(__file__), "..", "app",
                             "templates")
    return Environment(loader=FileSystemLoader(templates),
                       autoescape=True)


def _entry(planet, hz_tuple, hz_score):
    return {
        "planet_data_dict": dict(planet),
        "scores_for_report": {
            "ESI": (80.0, "#28a745"),
            "Habitable Zone Position": (hz_score, "#28a745"),
            "Star Metallicity": (90.0, "#28a745"),
        },
        "sephi_scores_for_report": {},
        "hz_data_tuple": hz_tuple,
    }


def test_surface_gravity_is_mass_over_radius_squared():
    # 8.92 / 2.37^2 = 1.59 Earth g, not the 284 K temperature.
    assert surface_gravity_display(K218B) == "1.59"
    assert surface_gravity_display(
        {"pl_bmassj": 1.0, "pl_rade": 11.2}) == "2.53"


def test_surface_gravity_insufficient_without_mass_or_radius():
    assert surface_gravity_display({"pl_eqt": 284.0}) == INSUFFICIENT
    assert surface_gravity_display(
        {"pl_masse": 8.92, "pl_eqt": 284.0}) == INSUFFICIENT
    assert surface_gravity_display(
        {"pl_masse": "bad", "pl_rade": 0}) == INSUFFICIENT
    assert surface_gravity_display(
        {"pl_masse": -1, "pl_rade": float("inf")}) == INSUFFICIENT


def test_individual_report_gravity_row_is_not_temperature(tmp_path):
    path = reports.generate_planet_report_html(
        dict(K218B), {"ESI": (79.8, "#28a745")}, {}, {}, _env(),
        str(tmp_path), "k218b")
    html = open(path, encoding="utf-8").read()
    assert "Surface Gravity (Earth g)</td><td>1.59</td>" in html
    assert "Equilibrium Temperature (K)</td><td>284.00</td>" in html
    assert "Surface Gravity (Earth g)</td><td>284" not in html


def test_hz_description_never_prints_teqa_number():
    kepler = habitable_zone_description(
        KEPLER22B, KEPLER22B_HZ, {"score": 95.0, "display": "95.00%"})
    assert kepler.startswith("In conservative habitable zone")
    assert "95.00%" in kepler
    assert "627.3" not in kepler

    k218 = habitable_zone_description(
        K218B, K218B_HZ, {"score": 65.0, "display": "65.00%"})
    assert k218.startswith("In optimistic habitable zone")
    assert "65.00%" in k218
    assert "375.8" not in k218

    assert habitable_zone_description({}, (None,) * 5) == INSUFFICIENT
    # A genuine legacy description is preserved, a numeric one is not.
    assert habitable_zone_description(
        {}, (0.8, 0.9, 1.5, 1.6, "In Conservative Habitable Zone")
    ) == "In Conservative Habitable Zone"


def test_aggregated_reports_hz_metallicity_and_gravity(tmp_path):
    prepared = reports._prepare_data_for_aggregated_reports(
        [_entry(KEPLER22B, KEPLER22B_HZ, 95.0),
         _entry(K218B, K218B_HZ, 65.0)], str(tmp_path))
    kepler, k218 = prepared
    assert kepler["habitable_zone_description"].startswith(
        "In conservative habitable zone")
    assert k218["habitable_zone_description"].startswith(
        "In optimistic habitable zone")
    # Metallicity value comes from st_met, the field the score reads.
    assert kepler["star_info"]["metallicity_dex"] == "-0.26"
    assert kepler["scores"]["Star_Metallicity"]["display"] == "90.00%"
    assert k218["surface_gravity_g"] == "1.59"

    for generator in (reports.generate_summary_report_html,
                      reports.generate_combined_report_html):
        path = generator(
            [_entry(KEPLER22B, KEPLER22B_HZ, 95.0),
             _entry(K218B, K218B_HZ, 65.0)], _env(), str(tmp_path))
        html = open(path, encoding="utf-8").read()
        assert "627.3" not in html
        assert "375.8" not in html
        assert "95.00%" in html and "65.00%" in html


def test_other_raw_value_leaks_are_normalized(tmp_path):
    planet = {
        "pl_name": "Leak b", "st_spectype": None, "classification": None,
        "disc_year": 2003.0, "discoverymethod": None,
        "disc_facility": float("nan"), "rastr": None,
        "pl_rade": -2, "pl_eqt": "bad", "pl_orbeccen": -0.5,
    }
    entry = {
        "planet_data_dict": planet,
        "scores_for_report": {"ESI": (627.3, "#28a745")},
        "sephi_scores_for_report": {"SEPHI": (float("nan"), "#808080")},
        "hz_data_tuple": None,
    }
    prepared = reports._prepare_data_for_aggregated_reports(
        [entry], str(tmp_path))[0]
    assert prepared["star_type"] == "N/A"
    assert prepared["classification"] == "Unknown"
    assert prepared["discovery_year"] == "2003"
    assert prepared["discovery_method"] == "N/A"
    assert prepared["discovery_facility"] == "N/A"
    assert prepared["right_ascension"] == "N/A"
    assert prepared["planet_radius_earth"] == "N/A"
    assert prepared["equilibrium_temp_k"] == "N/A"
    assert prepared["eccentricity"] == "N/A"
    assert prepared["surface_gravity_g"] == INSUFFICIENT
    assert prepared["habitable_zone_description"] == INSUFFICIENT
    # Scores are percentages: clipped, never a raw catalog number.
    assert prepared["scores"]["ESI"]["display"] == "100.00%"
    assert prepared["sephi_scores"]["SEPHI"]["display"] == INSUFFICIENT
    assert not math.isnan(prepared["sephi_scores"]["SEPHI"]["score"])
