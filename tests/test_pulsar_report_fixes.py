"""Regression: pulsar-planet summary report (PSR B1620-26 b / B1257+12 c).

Three misleading outputs from the live summary report:
1. PHI 0.00% for a Jovian pulsar planet with no temperature/star data.
2. ABI 90% based on 1 of 9 factors highlighted like a headline score.
3. "Bio Potential: Likely" / "Liquid Water: Likely" with no temperature
   or habitable-zone basis (enrichment invented a benign 278 K).
"""
import copy
import os

from jinja2 import Environment, FileSystemLoader

from lifesearch import reports
from lifesearch.astrobiology import calculate_abi
from lifesearch.lifesearch_main import (
    INSUFFICIENT_DATA_TEXT,
    calculate_phi_score,
    process_planet_data,
)

W = {"habitability": {"Size": 1.0, "Density": 1.0, "Habitable Zone": 1.0},
     "phi": {"Solid Surface": 0.25, "Stable Energy": 0.25,
             "Life Compounds": 0.25, "Stable Orbit": 0.25}}

# As merged from the catalogs in the live report: radius/mass/density and
# orbit, but no equilibrium temperature, spectral type or eccentricity
# for B1620-26 b; B1257+12 c has age/eccentricity but no temperature.
B1620 = dict(pl_name="PSR B1620-26 b", hostname="PSR B1620-26",
             pl_rade=13.30, pl_masse=794.58, pl_dens=1.86,
             pl_orbsmax=23.0, sy_dist=3800)
B1257C = dict(pl_name="PSR B1257+12 c", hostname="PSR B1257+12",
              pl_rade=1.91, pl_masse=4.30, pl_dens=3.39, pl_orbper=66.54,
              pl_orbsmax=0.36, pl_orbeccen=0.02, st_age=3.0, sy_dist=600)


def _env():
    templates = os.path.join(os.path.dirname(__file__), "..", "app",
                             "templates")
    return Environment(loader=FileSystemLoader(templates), autoescape=True)


def test_phi_zero_without_basis_is_insufficient_not_zero():
    # Jovian classification alone does not justify PHI 0.00%: Stable
    # Energy and Stable Orbit are simply unknown here.
    score, _ = calculate_phi_score(
        {"pl_name": "PSR B1620-26 b",
         "classification": "Jovian | Unknown Temperature Class"}, W["phi"])
    assert score is None

    result = process_planet_data("PSR B1620-26 b", copy.deepcopy(B1620), W)
    assert result["scores_for_report"]["PHI"][0] is None

    # A justified zero still exists: every assessable factor assessed
    # and scoring zero (gas giant, M dwarf, eccentric orbit).
    score, _ = calculate_phi_score(
        {"classification": "Jovian | Hot", "st_spectype": "M4V",
         "st_age": 5.0, "pl_orbeccen": 0.5}, W["phi"])
    assert score == 0.0

    # B1257+12 c keeps its real PHI (stable orbit assessed).
    result = process_planet_data("PSR B1257+12 c", copy.deepcopy(B1257C), W)
    assert result["scores_for_report"]["PHI"][0] == 42.5


def test_abi_low_coverage_flagged_and_greyed():
    abi = calculate_abi(copy.deepcopy(B1620))
    assert abi["enabled_count"] < 3
    assert abi["low_coverage"] is True
    assert "low coverage" in abi["display"]
    assert abi["coverage_warning"] == \
        "low coverage - interpret with caution"

    # Full-coverage planets are not flagged.
    earth = calculate_abi(dict(pl_name="Earth", pl_rade=1.0, pl_masse=1.0,
                               pl_dens=5.51, pl_eqt=255, pl_orbper=365.25,
                               st_spectype="G2V", st_teff=5778, st_age=4.6,
                               st_met=0.0))
    assert earth["low_coverage"] is False
    assert earth["coverage_warning"] == ""
    assert "low coverage" not in earth["display"]

    # Interface tab greys low-coverage ABI and warns, live preview too.
    template = open(os.path.join(os.path.dirname(__file__), "..", "app",
                                 "templates", "index.html"),
                    encoding="utf-8").read()
    assert "abi.low_coverage" in template
    assert "low coverage - interpret with caution" in template


def test_enrichment_without_temperature_is_unknown_not_likely():
    for data, classification in ((B1620, "Jovian"),
                                 (B1257C, "Superterran")):
        enriched = reports.enrich_atmosphere_water_magnetic_moons(
            copy.deepcopy(data), classification)
        assert enriched["atmosphere_potential_desc"] == "Unknown"
        assert enriched["liquid_water_potential_desc"] == "Unknown"
        assert enriched["atmosphere_potential_score"] is None
        assert enriched["liquid_water_potential_score"] is None

    bio = reports.get_score_description_bio({}, "Bio Potential", None)
    assert bio["text"] == "Unknown"


def test_pulsar_summary_and_combined_reports(tmp_path):
    env = _env()
    processed = [process_planet_data(name, copy.deepcopy(data), W)
                 for name, data in (("PSR B1620-26 b", B1620),
                                    ("PSR B1257+12 c", B1257C))]
    for generate in (reports.generate_summary_report_html,
                     reports.generate_combined_report_html):
        path = generate(processed, env, str(tmp_path))
        html = open(path, encoding="utf-8").read()
        assert "Report Error" not in html
        # PHI of B1620-26 b is insufficient data, never a bare 0.00%.
        assert INSUFFICIENT_DATA_TEXT in html
        # Low-coverage ABI is greyed and warned about, not highlighted.
        assert "low coverage - interpret with caution" in html
        assert "text-muted" in html
        # No invented Likely bio/water potential without temperature.
        assert "Unknown" in html
