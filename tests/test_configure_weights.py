"""Configure Weights page, end to end.

Regression tests for the inconsistencies found when changing weights on
/configure:
- sliders started at per-planet "initial" similarity values while the
  scores were computed with the global defaults, and saving filtered out
  every untouched slider, so untouched weights silently reverted to the
  defaults in the reports (PHI did not move at all);
- saved weights never reappeared on reload (initial values took priority
  and the saved category key was looked up as 'hab' instead of
  'habitability');
- an empty/invalid field (null, text) crashed the save endpoint, and
  out-of-range weights were accepted;
- resetting one planet cleared every planet's saved weights.

The scientific semantics are unchanged on purpose: ESI still scales each
similarity by weight/max (not the documented S + (1-S)*w/max), PHI is
still a weighted average capped at 60 with Life Compounds at 0, and
SPH/SEPHI are not weighted.
"""
import copy
import os

import pytest

from app import create_app
import app.routes as routes
from lifesearch.lifesearch_main import (
    calculate_esi_score,
    calculate_phi_score,
    process_planet_data,
)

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
DATA = {"LHS 1140 b": LHS1140B, "Kepler-22 b": KEPLER22B}
HAB = ["Habitable Zone", "Size", "Density", "Atmosphere", "Water",
       "Presence of Moons", "Magnetic Activity", "System Age"]
PHI = ["Solid Surface", "Stable Energy", "Life Compounds", "Stable Orbit"]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "fetch_exoplanet_data_api",
                        lambda name: copy.deepcopy(DATA[name]))
    app = create_app()
    app.config.update(TESTING=True, WTF_CSRF_ENABLED=False,
                      SECRET_KEY="test_secret", RESULTS_DIR=str(tmp_path))
    with app.test_client() as test_client:
        test_client.post("/api/save-planets-to-session",
                         json={"planet_names": list(DATA)})
        yield test_client


def slider_payload(norm, hab_overrides=None, phi_overrides=None):
    """What the page sends: every slider, starting from the defaults."""
    hab = {key: 1.0 for key in HAB}
    hab.update(hab_overrides or {})
    phi = {key: 0.25 for key in PHI}
    phi.update(phi_overrides or {})
    return {"use_individual_weights": True,
            "planet_weights": {norm: {"habitability": hab, "phi": phi}}}


def reference(client):
    with client.session_transaction() as sess:
        saved = copy.deepcopy(sess.get("planet_weights") or {})
    resp = client.post("/api/planets/reference_values", json={
        "use_individual_weights": bool(saved), "planet_weights": saved})
    return {p["name"]: p for p in resp.json["planets"]}


def test_configure_page_loads_with_reference_values(client):
    resp = client.get("/configure")
    assert resp.status_code == 200
    assert b"87.77" in resp.data and b"79.47" in resp.data
    assert reference(client)["LHS 1140 b"]["phi"] == pytest.approx(42.5)


def test_changing_one_weight_moves_only_that_score(client):
    client.get("/configure")
    base = reference(client)
    # Size weight 1.0 -> 0.0 and PHI only Solid Surface counts.
    resp = client.post("/api/save-planet-weights", json=slider_payload(
        "lhs1140b", {"Size": 0.0},
        {"Stable Energy": 0.0, "Life Compounds": 0.0, "Stable Orbit": 0.0}))
    assert resp.status_code == 200
    after = reference(client)
    assert after["LHS 1140 b"]["esi"] == pytest.approx(63.35, abs=0.1)
    assert after["LHS 1140 b"]["esi"] < base["LHS 1140 b"]["esi"]
    # Solid Surface factor is 0.8, so PHI becomes 80 (ceiling semantics kept).
    assert after["LHS 1140 b"]["phi"] == pytest.approx(80.0)
    # The other planet is untouched.
    assert after["Kepler-22 b"] == base["Kepler-22 b"]


def test_saved_weights_reappear_on_reload(client):
    client.get("/configure")
    client.post("/api/save-planet-weights",
                json=slider_payload("lhs1140b", {"Size": 0.1}))
    page = client.get("/configure").data.decode()
    assert '"Size": 0.1' in page  # CURRENT_PLANET_SPECIFIC_WEIGHTS
    # Sliders read the saved 'habitability' category, not 'hab'.
    assert "savedCategory" in page


def test_resetting_one_planet_keeps_the_other(client):
    client.get("/configure")
    client.post("/api/save-planet-weights",
                json=slider_payload("lhs1140b", {"Size": 0.1}))
    client.post("/api/save-planet-weights",
                json=slider_payload("kepler22b", {"Size": 0.2}))
    # Reset LHS back to defaults: only LHS is cleared.
    client.post("/api/save-planet-weights", json=slider_payload("lhs1140b"))
    with client.session_transaction() as sess:
        assert set(sess["planet_weights"]) == {"kepler22b"}
        assert sess["use_individual_weights"] is True


def test_invalid_and_out_of_range_weights_do_not_crash(client):
    client.get("/configure")
    payload = {"use_individual_weights": True, "planet_weights": {
        "lhs1140b": {"habitability": {"Size": 5, "Density": -1,
                                      "Habitable Zone": None, "Bogus": 1},
                     "phi": {"Solid Surface": 2, "Stable Energy": -1,
                             "Stable Orbit": "0,1"}},
        "kepler22b": "not-a-dict",
    }}
    resp = client.post("/api/save-planet-weights", json=payload)
    assert resp.status_code == 200
    saved = resp.json["saved_weights"]["lhs1140b"]
    # Invalid entries ignored; out-of-range clamped to the UI ranges
    # (Size 5 -> 1.0 and Solid Surface 2 -> 0.25 equal the global weights,
    # so they are dropped; negatives clamp to 0 and are kept).
    assert saved["habitability"] == {"Density": 0.0}
    assert saved["phi"]["Stable Energy"] == 0.0
    assert "Solid Surface" not in saved["phi"]
    assert saved["phi"]["Stable Orbit"] == pytest.approx(0.1)  # decimal comma
    assert client.post("/api/save-planet-weights",
                       data="not json",
                       content_type="application/json").status_code == 400
    assert client.post("/api/save-planet-weights", json={
        "use_individual_weights": True,
        "planet_weights": []}).status_code == 400


def test_reports_agree_with_configured_weights(client, tmp_path):
    client.get("/configure")
    client.post("/api/save-planet-weights", json=slider_payload(
        "lhs1140b", {"Size": 0.0},
        {"Stable Energy": 0.0, "Life Compounds": 0.0, "Stable Orbit": 0.0}))
    resp = client.get("/results")
    assert resp.status_code == 200
    run_dirs = [d for d in tmp_path.iterdir() if d.is_dir()]
    assert len(run_dirs) == 1
    htmls = {}
    for path in run_dirs[0].glob("*.html"):
        htmls[path.name] = path.read_text(encoding="utf-8", errors="ignore")
    individual = next(v for k, v in htmls.items() if "lhs" in k.lower())
    summary = next(v for k, v in htmls.items() if "summary" in k.lower())
    combined = next(v for k, v in htmls.items() if "combined" in k.lower())
    for html in (individual, summary, combined):
        assert "63.35" in html          # ESI with Size weight 0
        assert "95.33" in html          # SEPHI: not weighted, unchanged
    assert "80" in individual           # PHI with only Solid Surface


def test_sephi_and_sph_ignore_weights():
    weights_a = {"habitability": {k: 1.0 for k in HAB},
                 "phi": {k: 0.25 for k in PHI}}
    weights_b = {"habitability": {k: 0.0 for k in HAB},
                 "phi": {k: 0.0 for k in PHI}}
    a = process_planet_data("lhs1140b", copy.deepcopy(LHS1140B), weights_a)
    b = process_planet_data("lhs1140b", copy.deepcopy(LHS1140B), weights_b)
    assert a["sephi_scores_for_report"] == b["sephi_scores_for_report"]
    assert a["scores_for_report"]["SPH"] == b["scores_for_report"]["SPH"]
    assert b["scores_for_report"]["ESI"][0] == 0.0
    assert b["scores_for_report"]["PHI"][0] is None  # all weights zero


def test_core_scores_tolerate_invalid_weights():
    planet = {**LHS1140B, "classification": "Superterran"}
    esi, _ = calculate_esi_score(
        planet, {"Size": None, "Density": "abc", "Habitable Zone": float("nan")})
    assert esi == pytest.approx(87.77, abs=0.1)  # fall back to weight 1.0
    phi, _ = calculate_phi_score(
        planet, {"Solid Surface": float("nan"), "Stable Orbit": 0.25})
    assert phi == pytest.approx(90.0)  # NaN weight skipped, not poisoning
