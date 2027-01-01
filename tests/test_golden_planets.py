"""Golden tests: known planets with hand-checked expected values.

Purpose: pin the current scientific behaviour so future changes to the
calculations are deliberate. Values below were computed by hand from the
formulas in the code (ESI similarity = 1 - |(x-earth)/(x+earth)|, averaged
over radius/density/Teq with unit weights; SPH bands on pl_eqt; PHI =
weighted average of factor scores 0.8/0.7/0.0/0.9).

Known quirks pinned here on purpose (see audit notes):
- PHI ceiling is 60 for an Earth twin (Life Compounds is hardcoded 0).
- SPH uses equilibrium temperature, so Earth (Teq 255 K) scores 40.
- Detailed Density score has a gap: a Superterran at 5.96 g/cm3 scores 50.
"""
import tempfile

import pytest

from lifesearch.lifesearch_main import (
    calculate_detailed_habitability_scores,
    calculate_esi_score,
    calculate_phi_score,
    calculate_sephi,
    calculate_sph_score,
    classify_planet,
)
from lifesearch import reports

ESI_WEIGHTS = {"Size": 1.0, "Density": 1.0, "Habitable Zone": 1.0}
PHI_WEIGHTS = {k: 1.0 for k in
               ("Solid Surface", "Stable Energy", "Life Compounds", "Stable Orbit")}

EARTH = dict(pl_name="Earth", pl_rade=1.0, pl_masse=1.0, pl_dens=5.51,
             pl_eqt=255, classification="Terran | Mesoplanet",
             st_spectype="G2V", st_age=4.6, pl_orbeccen=0.017)
KEPLER22B = dict(pl_name="Kepler-22b", pl_rade=2.38, pl_masse=9.1,
                 pl_dens=3.72, pl_eqt=262,
                 classification="Superterran | Mesoplanet",
                 st_spectype="G5V", st_age=4.0, pl_orbeccen=0.0)
LHS1140B = dict(pl_name="LHS 1140 b", pl_rade=1.73, pl_masse=5.6,
                pl_dens=5.96, pl_eqt=226,
                classification="Superterran | Mesoplanet",
                st_spectype="M4.5V", st_age=5.0, pl_orbeccen=0.0)
JUPITER = dict(pl_name="Jupiter", pl_rade=11.21, pl_masse=317.8,
               pl_dens=1.33, pl_eqt=110,
               classification="Jovian | Hypopsychroplanet",
               st_spectype="G2V", st_age=4.6, pl_orbeccen=0.049)


@pytest.mark.parametrize("planet,esi,sph,phi", [
    (EARTH, 100.0, 40, 60.0),        # ESI twin; PHI ceiling (quirk)
    (KEPLER22B, 79.47, 40, 60.0),    # .592/.806/.986 -> 79.5
    (LHS1140B, 87.77, 10, 42.5),     # .733/.961/.940 -> 87.8; M star: no Stable Energy
    (JUPITER, 38.51, 10, 40.0),      # .164/.389/.603 -> 38.5; no Solid Surface
])
def test_golden_esi_sph_phi(planet, esi, sph, phi):
    assert calculate_esi_score(planet, ESI_WEIGHTS)[0] == pytest.approx(esi, abs=0.1)
    assert calculate_sph_score(planet, ESI_WEIGHTS)[0] == sph
    assert calculate_phi_score(planet, PHI_WEIGHTS)[0] == pytest.approx(phi, abs=0.1)


@pytest.mark.parametrize("planet,mass_class", [
    (EARTH, "Terran"), (KEPLER22B, "Superterran"),
    (LHS1140B, "Superterran"), (JUPITER, "Jovian"),
])
def test_golden_classification(planet, mass_class):
    result = classify_planet(planet["pl_masse"], planet["pl_rade"], planet["pl_eqt"])
    assert result.split("|")[0].strip() == mass_class


def test_golden_sephi_earth_is_100():
    assert calculate_sephi(1, 1, 365.25, 1, 1, 5778, 4.6, 5.51, "Earth") == \
        (100.0, 100.0, 100.0, 100.0, 100.0)


def test_golden_sephi_lhs1140b():
    sephi, l1, l2, l3, l4 = calculate_sephi(
        5.6, 1.73, 24.7, 0.184, 0.216, 3096, 5.0, 5.96, "LHS 1140 b")
    assert sephi == pytest.approx(95.33, abs=0.5)
    assert (l3, l4) == (100.0, 100.0)


def test_superterran_does_not_get_terran_size_score():
    # Regression: "Terran" substring used to match "Superterran",
    # giving Size=100 at 1.2 R_earth instead of the Superterran 90.
    scores = calculate_detailed_habitability_scores(
        {"pl_name": "X", "pl_rade": 1.2, "classification": "Superterran | Mesoplanet"},
        None, {})
    assert scores["Size"][0] == 90


def test_eccentricity_colour_high_score_is_good():
    scores = calculate_detailed_habitability_scores(
        {"pl_name": "X", "pl_orbeccen": 0.01}, None, {})
    score, color = scores["Orbital Eccentricity"]
    assert score == 95
    from lifesearch.lifesearch_main import get_color_for_percentage
    assert color == get_color_for_percentage(95)


def test_teq_recalculation_uses_solar_radius_conversion():
    # Earth twin without pl_eqt: Teq = 5778*sqrt(0.00465047/2)*0.7^0.25 ~= 255 K,
    # which lands in the 200-273 K band (score 50), not ~3700 K (score 20).
    result = reports.enrich_atmosphere_water_magnetic_moons(
        {"pl_name": "Earth", "st_teff": 5778, "st_rad": 1.0,
         "pl_orbsmax": 1.0, "pl_masse": 1.0}, "Terran")
    assert result["atmosphere_potential_score"] == 50
    assert result["liquid_water_potential_score"] == 50


def test_habitability_aggregate_not_zero_for_earth_like():
    data = {"planet_data_dict": {**EARTH, "pl_eqt": 288},
            "scores_for_report": {"Size": (100, "#00ff00"),
                                  "Density": (100, "#00ff00"),
                                  "System Age": (90, "#00ff00")}}
    with tempfile.TemporaryDirectory() as tmp:
        result = reports._prepare_data_for_aggregated_reports([data], tmp)
    assert result[0]["scores"]["Habitability"]["score"] > 50


def test_jupiter_mass_not_reported_as_one_earth_mass():
    # pl_bmassj=1.0 must become ~317.83 Earth masses in the template data.
    data = {"planet_data_dict": {"pl_name": "Jupiter-like", "pl_bmassj": 1.0,
                                 "pl_rade": 11.21}}
    with tempfile.TemporaryDirectory() as tmp:
        result = reports._prepare_data_for_aggregated_reports([data], tmp)
    assert float(result[0]["planet_mass_earth"]) == pytest.approx(317.83, abs=0.1)
