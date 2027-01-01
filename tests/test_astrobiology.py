"""Astrobiology Index (ABI): separate opt-in layer, estimated factors,
toggles, assumed scores, coverage badge, report rendering."""
import os
import tempfile

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from lifesearch import reports
from lifesearch.astrobiology import calculate_abi, sanitize_abi_config
from lifesearch.lifesearch_main import process_planet_data

EARTH = dict(pl_name="Earth", pl_rade=1.0, pl_masse=1.0, pl_dens=5.51,
             pl_eqt=255, pl_orbper=365.25, pl_orbeccen=0.017,
             st_spectype="G2V", st_teff=5778, st_age=4.6, st_met=0.0,
             st_rotp=25.0)
LHS1140B = dict(pl_name="LHS 1140 b", pl_rade=1.73, pl_masse=5.6,
                pl_dens=5.96, pl_eqt=226, pl_orbper=24.7, pl_orbeccen=0.0,
                st_spectype="M4.5V", st_teff=3096, st_age=5.0, st_met=-0.1)
WEIGHTS = {"habitability": {"Size": 1.0, "Density": 1.0, "Habitable Zone": 1.0},
           "phi": {k: 0.25 for k in ("Solid Surface", "Stable Energy",
                                     "Life Compounds", "Stable Orbit")}}


def factor(abi, key):
    return next(f for f in abi["factors"] if f["key"] == key)


def test_earth_abi_all_factors_estimated_and_enabled():
    abi = calculate_abi(EARTH)
    assert abi["enabled_count"] == 7 and abi["total_factors"] == 9
    # Chemical disequilibrium has no estimate: born disabled, no data.
    assert all(f["state"] == "estimated" for f in abi["factors"]
               if f["key"] not in ("chemical_disequilibrium", "presence_of_moons"))
    assert all(f["included"] for f in abi["factors"]
               if f["key"] not in ("chemical_disequilibrium", "presence_of_moons"))
    assert abi["score"] == pytest.approx(
        sum(f["score"] for f in abi["factors"] if f["included"]) / 7,
        abs=0.01)
    assert "based on 7 of 9 factors" in abi["display"]
    # Hand-checked factor values
    assert factor(abi, "life_compounds")["score"] == 90.0
    assert factor(abi, "long_term_stability")["score"] == 90.0
    assert factor(abi, "tidal_locking")["score"] == 95.0
    assert factor(abi, "evolutionary_time")["score"] == 95.0


def test_k_star_long_term_stability_bonus():
    abi = calculate_abi({**EARTH, "st_spectype": "K2V", "st_teff": 4900})
    assert factor(abi, "long_term_stability")["score"] == 100.0


def test_tidal_locking_penalises_close_in_m_dwarf():
    abi = calculate_abi(LHS1140B)
    tidal = factor(abi, "tidal_locking")
    assert tidal["score"] == 35.0  # 50 (15-30 d) - 15 (M dwarf)
    assert tidal["state"] == "estimated"


def test_no_data_factor_starts_disabled_not_zero():
    abi = calculate_abi({"pl_name": "Mystery", "pl_eqt": 280})
    compounds = factor(abi, "life_compounds")
    assert compounds["score"] is None
    assert compounds["state"] == "no_data"
    assert compounds["enabled"] is False
    assert compounds["included"] is False
    assert compounds["display"] == "Not enough data to calculate"
    # Only liquid water could be estimated
    assert abi["enabled_count"] == 1
    assert "based on 1 of 9 factors" in abi["display"]


def test_no_factors_at_all_is_insufficient_data():
    abi = calculate_abi({})
    assert abi["score"] is None
    assert abi["display"] == "Not enough data to calculate"
    assert abi["enabled_count"] == 0


def test_toggle_off_excludes_factor_from_mean():
    full = calculate_abi(EARTH)
    toggled = calculate_abi(EARTH, {"enabled": {"tidal_locking": False}})
    assert toggled["enabled_count"] == 6
    assert factor(toggled, "tidal_locking")["included"] is False
    expected = (full["score"] * 7 - 95.0) / 6
    assert toggled["score"] == pytest.approx(expected, abs=0.02)


def test_assumed_score_replaces_estimate_and_fills_gap():
    abi = calculate_abi({"pl_eqt": 280},
                        {"assumed": {"life_compounds": 80,
                                     "liquid_water": "60,5"}})
    compounds = factor(abi, "life_compounds")
    assert compounds["score"] == 80.0
    assert compounds["state"] == "assumed"
    assert compounds["state_label"] == "assumed by user"
    assert compounds["included"] is True  # assumed value enables the factor
    water = factor(abi, "liquid_water")
    assert water["score"] == 60.5 and water["state"] == "assumed"


def test_assumed_but_toggled_off_stays_out():
    abi = calculate_abi(EARTH, {"enabled": {"liquid_water": False},
                                "assumed": {"liquid_water": 100}})
    assert factor(abi, "liquid_water")["included"] is False
    assert abi["enabled_count"] == 6


def test_measured_score_state():
    abi = calculate_abi({**EARTH, "abi_measured_scores": {"liquid_water": 88}})
    water = factor(abi, "liquid_water")
    assert water["score"] == 88.0 and water["state"] == "measured"


def test_sanitize_config_drops_garbage():
    clean = sanitize_abi_config(
        '{"enabled": {"liquid_water": false, "bogus": true, "tidal_locking": "yes"},'
        ' "assumed": {"life_compounds": 250, "nope": 10, "liquid_water": "x"}}')
    assert clean["enabled"] == {"liquid_water": False}
    assert clean["assumed"] == {"life_compounds": 100.0}  # clamped
    assert sanitize_abi_config("not json") == {"enabled": {}, "assumed": {}}
    assert sanitize_abi_config(None) == {"enabled": {}, "assumed": {}}


def test_abi_does_not_change_existing_indices():
    plain = process_planet_data("Earth", dict(EARTH), dict(WEIGHTS))
    with_abi = process_planet_data(
        "Earth", dict(EARTH),
        {**WEIGHTS, "astrobiology": {"enabled": {"liquid_water": False},
                                     "assumed": {"life_compounds": 10}}})
    for key in ("ESI", "SPH", "PHI"):
        assert plain["scores_for_report"][key] == with_abi["scores_for_report"][key]
    assert plain["sephi_scores_for_report"] == with_abi["sephi_scores_for_report"]
    assert with_abi["astrobiology"]["enabled_count"] == 6
    assert with_abi["scores_for_report"]["ABI"][0] == with_abi["astrobiology"]["score"]


def _template_env():
    templates = os.path.join(os.path.dirname(__file__), "..", "app", "templates")
    return Environment(loader=FileSystemLoader(templates),
                       autoescape=select_autoescape(["html"]))


def test_abi_in_individual_summary_and_combined_reports():
    processed = [process_planet_data("Earth", dict(EARTH), dict(WEIGHTS)),
                 process_planet_data("LHS 1140 b", dict(LHS1140B), dict(WEIGHTS))]
    with tempfile.TemporaryDirectory() as tmp:
        env = _template_env()
        individual = reports.generate_planet_report_html(
            processed[0]["planet_data_dict"], processed[0]["scores_for_report"],
            processed[0]["sephi_scores_for_report"], {}, env, tmp, "earth",
            astrobiology=processed[0]["astrobiology"])
        summary = reports.generate_summary_report_html(processed, env, tmp)
        combined = reports.generate_combined_report_html(processed, env, tmp)
        for path in (individual, summary, combined):
            html = open(path, encoding="utf-8").read()
            assert "Astrobiology Index (ABI)" in html
            assert "based on" in html and "of 9 factors" in html
            assert "estimated" in html
            assert "Liquid Water Potential" in html
            assert "Tidal Locking" in html


def test_abi_tab_reaches_interface_for_kepler22b_and_kepler452b(monkeypatch):
    """Regression: the Astrobiology tab button existed but its pane was
    never rendered, so the tab opened empty even though the API returned
    planet.astrobiology with all factors."""
    import copy

    from app import create_app
    import app.routes as routes

    data = {
        "Kepler-22 b": dict(pl_name="Kepler-22 b", hostname="Kepler-22",
                            pl_rade=2.38, pl_masse=9.1, pl_dens=3.72,
                            pl_eqt=262, pl_orbper=289.9, pl_orbsmax=0.849,
                            pl_orbeccen=0.0, st_teff=5518, st_rad=0.979,
                            st_mass=0.97, st_age=4.0, st_spectype="G5V",
                            sy_dist=190.0),
        "Kepler-452 b": dict(pl_name="Kepler-452 b", hostname="Kepler-452",
                             pl_rade=1.63, pl_eqt=265, pl_orbper=384.8,
                             pl_orbsmax=1.046, pl_orbeccen=0.0, st_teff=5757,
                             st_rad=1.11, st_mass=1.037, st_age=6.0,
                             st_spectype="G2V", sy_dist=430.0),
    }
    monkeypatch.setattr(routes, "fetch_exoplanet_data_api",
                        lambda name: copy.deepcopy(data[name]))
    app = create_app()
    app.config.update(TESTING=True, WTF_CSRF_ENABLED=False,
                      SECRET_KEY="test_secret")
    with app.test_client() as client:
        resp = client.post("/api/planets/parameters",
                           json={"planet_names": list(data)})
    assert resp.status_code == 200
    planets = {p["pl_name"]: p for p in resp.json["planets"]}
    for name in data:
        abi = planets[name]["astrobiology"]
        assert abi["score"] is not None
        assert len(abi["factors"]) == 9
        assert abi["enabled_count"] >= 1
        assert "of 9 factors" in abi["display"]
    # The card template must render the pane the tab button targets and
    # actually call the field builder with the planet payload.
    template = open(os.path.join(os.path.dirname(__file__), "..", "app",
                                 "templates", "index.html"),
                    encoding="utf-8").read()
    assert 'data-bs-target="#astrobiology-${index}"' in template
    assert 'id="astrobiology-${index}"' in template
    assert "${createAstrobiologyFields(planet)}" in template


def test_manual_toggles_and_assumed_scores_flow_to_all_reports(monkeypatch):
    """Manual use: toggle factors off, suppose own scores, generate the
    individual/summary/combined reports.  ABI and coverage must recalculate
    identically in all three, without touching ESI/SPH/PHI/SEPHI."""
    import copy
    import json
    import re

    from app import create_app
    import app.routes as routes

    data = {
        "Kepler-22 b": dict(pl_name="Kepler-22 b", hostname="Kepler-22",
                            pl_rade=2.38, pl_masse=12.7, pl_dens=5.20,
                            pl_eqt=279, pl_orbper=289.9, pl_orbsmax=0.849,
                            pl_orbeccen=0.0, pl_insol=1.11, st_teff=5518,
                            st_rad=0.979, st_mass=0.97, st_age=7.0,
                            st_met=-0.26, st_vsin=0.6, st_spectype="G5V",
                            sy_dist=190.0),
        "Kepler-452 b": dict(pl_name="Kepler-452 b", hostname="Kepler-452",
                             pl_rade=1.63, pl_masse=3.29, pl_dens=4.17,
                             pl_eqt=265, pl_orbper=384.8, pl_orbsmax=1.046,
                             pl_orbeccen=0.0, pl_insol=1.10, st_teff=5757,
                             st_rad=1.11, st_mass=1.037, st_age=6.0,
                             st_met=0.21, st_spectype="G2V", sy_dist=430.0),
    }
    monkeypatch.setattr(routes, "fetch_exoplanet_data_api",
                        lambda name: copy.deepcopy(data[name]))
    app = create_app()
    app.config.update(TESTING=True, WTF_CSRF_ENABLED=False,
                      SECRET_KEY="test_secret")
    keys = ["liquid_water", "magnetic_activity", "atmosphere_retention",
            "life_compounds", "tidal_locking", "evolutionary_time",
            "long_term_stability"]
    baseline = {name: {"enabled": {k: True for k in keys}, "assumed": {}}
                for name in data}
    manual = copy.deepcopy(baseline)
    manual["Kepler-22 b"]["enabled"].update(tidal_locking=False,
                                            evolutionary_time=False)
    manual["Kepler-22 b"]["assumed"] = {"life_compounds": 40,
                                        "liquid_water": 55}
    manual["Kepler-452 b"]["enabled"]["magnetic_activity"] = False
    manual["Kepler-452 b"]["assumed"] = {"atmosphere_retention": 30,
                                         "long_term_stability": 100}

    def run(config):
        with app.test_client() as client:
            resp = client.post("/", data={
                "planet_names": "Kepler-22 b, Kepler-452 b",
                "parameter_overrides": "",
                "astrobiology_config": json.dumps(config)})
            assert resp.status_code == 302
            results = client.get("/results")
            assert results.status_code == 200
            links = re.findall(r'href="([^"]*lifesearch_results[^"]*)"',
                               results.get_data(as_text=True))
            assert len(links) == 4  # 2 individual + summary + combined
            return {link.rsplit("/", 1)[-1]:
                    client.get(link).get_data(as_text=True) for link in links}

    def abi_displays(html):
        return sorted(set(re.findall(
            r"[\d.]+% \(based on \d+ of 9 factors\)", html)))

    def index_values(html):
        text = re.sub(r"<[^>]+>", " ", html)
        return {key: re.findall(key + r"\b[^%]{0,40}?([\d.]+)%", text)
                for key in ("ESI", "SPH", "PHI", "SEPHI")}

    base_reports = run(baseline)
    manual_reports = run(manual)
    # Hand-checked: K22 (55+90+90+40+90)/5, K452 (100+30+97.35+95+95+100)/6
    expected = {"kepler22b_report.html": ["73.00% (based on 5 of 9 factors)"],
                "kepler452b_report.html": ["86.23% (based on 6 of 9 factors)"]}
    for filename, displays in expected.items():
        assert abi_displays(manual_reports[filename]) == displays
        assert manual_reports[filename].count("assumed by user") == 2
        # Existing indices identical with and without ABI edits
        assert index_values(manual_reports[filename]) == \
            index_values(base_reports[filename])
    both = sorted(sum(expected.values(), []))
    for filename in ("summary_report.html", "combined_report.html"):
        assert abi_displays(manual_reports[filename]) == both
        assert manual_reports[filename].count("assumed by user") == 4


def test_abi_tab_manual_input_hooks():
    """Supposing a score auto-enables its toggle, decimal commas parse, and
    the ABI preview recalculates live in the tab."""
    template = open(os.path.join(os.path.dirname(__file__), "..", "app",
                                 "templates", "index.html"),
                    encoding="utf-8").read()
    assert 'class="abi-display"' in template
    assert "parseAssumedScore" in template
    assert "replace(',', '.')" in template
    assert "toggle.checked = true" in template
    assert "based on ${included.length} of ${total} factors" in template


def test_exoatmospheres_measured_factors_k218b():
    """K2-18 b has CH4+CO2 detections: measured factors, disequilibrium 100."""
    abi = calculate_abi({"pl_name": "K2-18 b", "pl_eqt": 284,
                         "st_spectype": "M2.5V", "st_age": 3.4,
                         "st_met": 0.12, "pl_orbper": 32.94,
                         "pl_masse": 8.6, "pl_rade": 2.6, "pl_dens": 2.5})
    factors = {f["key"]: f for f in abi["factors"]}
    assert factors["chemical_disequilibrium"]["score"] == 100.0
    assert factors["chemical_disequilibrium"]["state"] == "measured"
    assert "CH4 + CO2" in factors["chemical_disequilibrium"]["basis"]
    assert factors["life_compounds"]["state"] == "measured"
    assert "CH4" in factors["life_compounds"]["basis"]
    assert abi["total_factors"] == 9


def test_exoatmospheres_no_detection_is_no_data_not_zero():
    """Kepler-22 b has no atmospheric detections: disequilibrium disabled."""
    abi = calculate_abi({"pl_name": "Kepler-22 b", "pl_eqt": 262,
                         "st_spectype": "G5V", "st_age": 4.0, "st_met": -0.29,
                         "pl_orbper": 289.9, "pl_masse": 36.0,
                         "pl_rade": 2.38, "pl_dens": 1.4})
    factors = {f["key"]: f for f in abi["factors"]}
    assert factors["chemical_disequilibrium"]["score"] is None
    assert factors["chemical_disequilibrium"]["enabled"] is False
    assert factors["life_compounds"]["state"] == "estimated"


def test_exoatmospheres_single_gas_scores_50():
    """WASP-39 b has CO2 but no CH4 detection: disequilibrium 50, measured."""
    abi = calculate_abi({"pl_name": "WASP-39 b"})
    factors = {f["key"]: f for f in abi["factors"]}
    assert factors["chemical_disequilibrium"]["score"] == 50.0
    assert factors["chemical_disequilibrium"]["state"] == "measured"


def test_measured_badge_is_green_in_tab_and_reports():
    """Measured state badge renders green; other states stay grey."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent / "app" / "templates"
    index = (root / "index.html").read_text(encoding="utf-8")
    assert "factor.state === 'measured' ? 'bg-success' : 'bg-secondary'" in index
    for name in ("report_template.html", "summary_template.html",
                 "combined_template.html"):
        template = (root / name).read_text(encoding="utf-8")
        assert "factor.state == 'measured'" in template
        assert "bg-success" in template
        assert "bg-secondary" in template


def test_presence_of_moons_is_assumption_only():
    abi = calculate_abi(EARTH)
    moons = factor(abi, "presence_of_moons")
    assert abi["total_factors"] == 9
    assert moons["score"] is None
    assert moons["state"] == "no_data"
    assert moons["enabled"] is False
    assert moons["included"] is False

    likely = calculate_abi(EARTH, {"assumed": {"presence_of_moons": "likely"}})
    moons = factor(likely, "presence_of_moons")
    assert moons["score"] == 85.0
    assert moons["state"] == "assumed"
    assert moons["included"] is True
    assert likely["enabled_count"] == 8
    assert "based on 8 of 9 factors" in likely["display"]

    unlikely = calculate_abi(EARTH, {"assumed": {"presence_of_moons": "unlikely"}})
    assert factor(unlikely, "presence_of_moons")["score"] == 15.0

    custom = calculate_abi(EARTH, {"assumed": {"presence_of_moons": 62}})
    assert factor(custom, "presence_of_moons")["score"] == 62.0


def test_presence_of_moons_reaches_all_reports_when_assumed():
    weights = {**WEIGHTS,
               "astrobiology": {"assumed": {"presence_of_moons": "likely"}}}
    processed = [process_planet_data("Earth", dict(EARTH), weights),
                 process_planet_data("LHS 1140 b", dict(LHS1140B), dict(WEIGHTS))]
    with tempfile.TemporaryDirectory() as tmp:
        env = _template_env()
        individual = reports.generate_planet_report_html(
            processed[0]["planet_data_dict"], processed[0]["scores_for_report"],
            processed[0]["sephi_scores_for_report"], {}, env, tmp, "earth",
            astrobiology=processed[0]["astrobiology"])
        summary = reports.generate_summary_report_html(processed, env, tmp)
        combined = reports.generate_combined_report_html(processed, env, tmp)
        for path in (individual, summary, combined):
            html = open(path, encoding="utf-8").read()
            assert "Presence of Moons" in html
            assert "of 9 factors" in html
            assert "assumed by user" in html


def test_optional_scenario_json_controls_are_discreet_and_complete():
    template = open(os.path.join(os.path.dirname(__file__), "..", "app",
                                 "templates", "index.html"),
                    encoding="utf-8").read()
    assert "Export scenario (JSON)" in template
    assert "Import scenario (JSON)" in template
    assert "Optional. Save or restore this planet setup." in template
    assert "format: 'lifesearch-scenario'" in template
    assert "parameters: parameters" in template
    assert "parameter_overrides: parameterOverrides" in template
    assert "astrobiology: {enabled: enabled, assumed: assumed, factors: factors}" in template
    assert "function applyScenario(planetName, scenario)" in template
    assert "updateParameterOverrides();" in template
    assert "updateAstrobiologyConfig();" in template
    assert "Likely present (supposed score 85)" in template
    assert "Unlikely present (supposed score 15)" in template
