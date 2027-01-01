"""Robustness: bizarre planets and insufficient data must never crash.

Pulsar planets, mass-only / radius-only entries, extreme giants, planets
without a characterized star and names with special characters go through
the Astrobiology tab and the individual/summary/combined reports.  Missing
or invalid data becomes "Not enough data to calculate", never a crash and
never a misleading numeric score.
"""
import copy
import math
import os
import re

import pytest
from jinja2 import Environment, FileSystemLoader

from lifesearch.astrobiology import calculate_abi
from lifesearch.lifesearch_main import (
    INSUFFICIENT_DATA_TEXT,
    calculate_esi_score,
    calculate_phi_score,
    calculate_sephi,
    calculate_sph_score,
    classify_planet,
    process_planet_data,
)
from lifesearch import reports

W = {"habitability": {"Size": 1.0, "Density": 1.0, "Habitable Zone": 1.0},
     "phi": {"Solid Surface": 0.25, "Stable Energy": 0.25,
             "Life Compounds": 0.25, "Stable Orbit": 0.25}}
NAN = float("nan")
INF = float("inf")

BIZARRE = {
    # Pulsar planets: mass/period/orbit, no radius/temperature/star type.
    "PSR B1257+12 b": dict(pl_name="PSR B1257+12 b", hostname="PSR B1257+12",
                           pl_masse=0.02, pl_orbper=25.26, pl_orbsmax=0.19,
                           pl_orbeccen=0.0, sy_dist=710),
    "PSR B1257+12 c": dict(pl_name="PSR B1257+12 c", hostname="PSR B1257+12",
                           pl_masse=4.3, pl_orbper=66.54, pl_orbsmax=0.36,
                           pl_orbeccen=0.0186, sy_dist=710),
    "PSR B1257+12 d": dict(pl_name="PSR B1257+12 d", hostname="PSR B1257+12",
                           pl_masse=3.9, pl_orbper=98.22, pl_orbsmax=0.46,
                           pl_orbeccen=0.0252, sy_dist=710),
    "PSR B1620-26 b": dict(pl_name="PSR B1620-26 b", hostname="PSR B1620-26",
                           pl_bmassj=2.5, pl_orbsmax=23.0, sy_dist=3800),
    "MassOnly b": dict(pl_name="MassOnly b", pl_masse=5.0),
    "RadiusOnly b": dict(pl_name="RadiusOnly b", pl_rade=1.5),
    "Empty b": dict(pl_name="Empty b"),
    "AllNaN b": dict(pl_name="AllNaN b", pl_masse=NAN, pl_rade=NAN,
                     pl_dens=NAN, pl_eqt=NAN, pl_orbper=NAN, pl_orbsmax=NAN,
                     pl_orbeccen=NAN, st_spectype=NAN, st_age=NAN,
                     st_mass=NAN, st_rad=NAN, st_teff=NAN, st_met=NAN,
                     hostname=NAN, sy_dist=NAN),
    "GiantExtreme b": dict(pl_name="GiantExtreme b", pl_masse=5000,
                           pl_bmassj=15.7, pl_rade=30, pl_dens=0.05,
                           pl_eqt=2500, pl_orbper=0.5, pl_orbsmax=0.01,
                           pl_orbeccen=0.9, st_spectype="A0V", st_age=0.1,
                           st_mass=2.5, st_rad=2.0, st_teff=9500, sy_dist=100),
    "Tiny b": dict(pl_name="Tiny b", pl_masse=0.001, pl_rade=0.1, pl_eqt=50,
                   pl_orbper=10000, pl_orbsmax=10, pl_orbeccen=0.99,
                   st_spectype="M8V", st_age=12, st_mass=0.1, st_rad=0.12,
                   st_teff=2600, sy_dist=5),
    "NoStar b": dict(pl_name="NoStar b", pl_masse=1, pl_rade=1, pl_eqt=288,
                     pl_orbper=365, pl_orbsmax=1),
    "ZeroValues b": dict(pl_name="ZeroValues b", pl_masse=0, pl_rade=0,
                         pl_dens=0, pl_eqt=0, pl_orbper=0, pl_orbsmax=0,
                         pl_orbeccen=0, st_age=0, st_mass=0, st_rad=0,
                         st_teff=0, sy_dist=0, st_spectype=""),
    "Negative b": dict(pl_name="Negative b", pl_masse=-1, pl_rade=-2,
                       pl_eqt=-100, pl_orbper=-5, pl_orbsmax=-1,
                       pl_orbeccen=-0.5, st_age=-1, st_teff=-100,
                       sy_dist=-10),
    "Inf b": dict(pl_name="Inf b", pl_masse=INF, pl_rade=INF, pl_eqt=INF,
                  pl_orbper=INF, pl_orbsmax=INF, sy_dist=INF, st_teff=INF,
                  st_rad=INF, st_mass=INF, st_age=INF),
    "Stringy b": dict(pl_name="Stringy b", pl_masse="bad", pl_rade="1,5",
                      pl_eqt="hot", st_spectype=123, hostname=456,
                      sy_dist="far", discoverymethod=123, pl_bmassj="bad"),
    "BD+20 594 b": dict(pl_name="BD+20 594 b", hostname="BD+20 594",
                        pl_masse=1, pl_rade=1, pl_eqt=288),
    "O'Brien <b> b": dict(pl_name="O'Brien <b> b", pl_masse=1, pl_rade=1,
                          pl_eqt=288),
    "../Traversal b": dict(pl_name="../Traversal b", pl_masse=1, pl_rade=1,
                           pl_eqt=288),
    "Emoji 🪐 b": dict(pl_name="Emoji 🪐 b", pl_masse=1, pl_rade=1,
                       pl_eqt=288),
}


def _template_env():
    templates = os.path.join(os.path.dirname(__file__), "..", "app",
                             "templates")
    return Environment(loader=FileSystemLoader(templates), autoescape=True)


def test_bizarre_planets_process_and_reports(tmp_path):
    env = _template_env()
    processed = []
    for name, data in BIZARRE.items():
        abi = calculate_abi(copy.deepcopy(data))
        assert len(abi["factors"]) == 9
        assert abi["display"] == INSUFFICIENT_DATA_TEXT or "of 9 factors" in abi["display"]

        result = process_planet_data(name, copy.deepcopy(data), W)
        processed.append(result)
        for score, _color in result["scores_for_report"].values():
            assert score is None or math.isfinite(score), name
        for score, _color in result["sephi_scores_for_report"].values():
            assert score is None or math.isfinite(score), name

        from lifesearch.data import normalize_name
        path = reports.generate_planet_report_html(
            result["planet_data_dict"], result["scores_for_report"],
            result["sephi_scores_for_report"], {}, env, str(tmp_path),
            normalize_name(name), astrobiology=result.get("astrobiology"))
        assert path and os.path.dirname(path) == str(tmp_path)
        html = open(path, encoding="utf-8").read()
        assert "Report Error" not in html
        assert INSUFFICIENT_DATA_TEXT in html
        assert "nan%" not in html.lower() and "inf%" not in html.lower()

    for generate in (reports.generate_summary_report_html,
                     reports.generate_combined_report_html):
        path = generate(processed, env, str(tmp_path))
        html = open(path, encoding="utf-8").read()
        assert "Report Error" not in html
        assert INSUFFICIENT_DATA_TEXT in html
        for name in ("PSR B1257+12 b", "PSR B1620-26 b", "Empty b"):
            assert name in html


def test_missing_and_invalid_data_is_insufficient_not_zero():
    for name in ("Empty b", "AllNaN b", "Inf b", "Negative b"):
        result = process_planet_data(name, copy.deepcopy(BIZARRE[name]), W)
        scores = result["scores_for_report"]
        assert scores["ESI"][0] is None, name
        assert scores["SPH"][0] is None, name
        assert scores["PHI"][0] is None, name
        assert result["astrobiology"]["display"] == INSUFFICIENT_DATA_TEXT or name == "Negative b"

    zero = process_planet_data("ZeroValues b",
                               copy.deepcopy(BIZARRE["ZeroValues b"]), W)
    assert zero["scores_for_report"]["ESI"][0] is None
    assert zero["scores_for_report"]["SPH"][0] is None
    assert zero["astrobiology"]["display"] == INSUFFICIENT_DATA_TEXT

    # Direct calculators agree.
    assert calculate_esi_score({"pl_rade": 0}, {})[0] is None
    assert calculate_sph_score({"pl_eqt": -100}, {})[0] is None
    assert calculate_phi_score(
        {"classification": "Unknown Mass Class | Unknown Temperature Class"},
        W["phi"])[0] is None
    assert calculate_phi_score({"classification": 123}, W["phi"])[0] is None


def test_sephi_extreme_inputs_do_not_crash():
    assert calculate_sephi(1e308, 1e308, 1e308, 1e308, 1e308, 1e308,
                           1e308, 1e308, "huge") == (None,) * 5
    assert calculate_sephi(1e-308, 1e-308, 1e-308, 1e-308, 1e-308, 1,
                           1, 1, "tiny") == (None,) * 5
    assert calculate_sephi(1, 1, 365, 1, 1, 5778, 5, "bad",
                           "density") is not None
    assert classify_planet(5000, 30, 2500).startswith("Jovian")
    assert classify_planet(INF, INF, INF).startswith("Unknown")


def test_report_slug_cannot_traverse(tmp_path):
    env = _template_env()
    result = process_planet_data("../Traversal b",
                                 copy.deepcopy(BIZARRE["../Traversal b"]), W)
    path = reports.generate_planet_report_html(
        result["planet_data_dict"], result["scores_for_report"],
        result["sephi_scores_for_report"], {}, env, str(tmp_path),
        "../../evil", astrobiology=result.get("astrobiology"))
    assert os.path.dirname(os.path.abspath(path)) == str(tmp_path)


def test_bizarre_planets_through_flask(monkeypatch):
    """Full flow: parameters API (Astrobiology tab payload), autocomplete
    with regex characters in names, and all generated reports."""
    from app import create_app
    import app.routes as routes

    monkeypatch.setattr(routes, "fetch_exoplanet_data_api",
                        lambda name: copy.deepcopy(BIZARRE.get(name)))
    app = create_app()
    app.config.update(TESTING=True, WTF_CSRF_ENABLED=False,
                      SECRET_KEY="test_secret")
    with app.test_client() as client:
        resp = client.post("/api/planets/parameters",
                           json={"planet_names": list(BIZARRE)})
        assert resp.status_code == 200
        planets = resp.json["planets"]
        assert len(planets) == len(BIZARRE)
        for planet in planets:
            assert len(planet["astrobiology"]["factors"]) == 9

        # Autocomplete is a literal search: '+' in pulsar/BD names works.
        for term, expected in (("1257+12", "PSR B1257+12"),
                               ("bd+20", "BD+20 594 b")):
            resp = client.get("/api/planets/autocomplete",
                              query_string={"term": term})
            assert resp.status_code == 200
            assert any(expected in item["value"] for item in resp.json)

        resp = client.post("/", data={
            "planet_names": ", ".join(BIZARRE),
            "parameter_overrides": "", "astrobiology_config": ""})
        assert resp.status_code == 302
        results = client.get("/results")
        assert results.status_code == 200
        links = re.findall(r'href="([^"]*lifesearch_results[^"]*)"',
                           results.get_data(as_text=True))
        assert len(links) == len(BIZARRE) + 2  # individual + summary/combined
        for link in links:
            assert ".." not in link
            page = client.get(link)
            assert page.status_code == 200
            html = page.get_data(as_text=True)
            assert "Report Error" not in html
            assert INSUFFICIENT_DATA_TEXT in html
