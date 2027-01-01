"""Missing data must not masquerade as a genuine 0% score.

Gabriel's request: when there is not enough data to calculate, show
"Not enough data to calculate" instead of a misleading 0.
Numeric scores stay numeric when calculable; insufficient ones are None
(grey) and the report layer exposes the phrase via ``display``/``text``.
"""
import os
import tempfile

from jinja2 import Environment, FileSystemLoader

from lifesearch.lifesearch_main import (
    INSUFFICIENT_DATA_TEXT,
    calculate_detailed_habitability_scores,
    calculate_esi_score,
    calculate_phi_score,
    calculate_sph_score,
    process_planet_data,
)
from lifesearch.data import (
    load_hwc_catalog,
    load_hzgallery_catalog,
    merge_data_sources,
    normalize_name,
)
from lifesearch.reports import generate_combined_report_html, get_score_info

W = {"habitability": {"Size": 1.0, "Density": 1.0, "Habitable Zone": 1.0},
     "phi": {"Solid Surface": 0.25, "Stable Energy": 0.25,
             "Life Compounds": 0.25, "Stable Orbit": 0.25}}


def test_scores_are_none_without_data():
    empty = {"pl_name": "Sem Dados"}
    assert calculate_esi_score(empty, W["habitability"])[0] is None
    assert calculate_sph_score(empty, W["habitability"])[0] is None
    assert calculate_phi_score(empty, W["phi"])[0] is None


def test_genuine_low_score_is_not_none():
    # A hot gas giant has data and scores low -- that is a real score.
    jupiter = {"pl_name": "Jupiter", "pl_rade": 11.21, "pl_dens": 1.33,
               "pl_eqt": 110, "classification": "Jovian",
               "st_spectype": "G2V", "st_age": 4.6, "pl_orbeccen": 0.049}
    assert calculate_esi_score(jupiter, W["habitability"])[0] > 0
    assert calculate_sph_score(jupiter, W["habitability"])[0] == 10
    assert calculate_phi_score(jupiter, W["phi"])[0] > 0


def test_detailed_scores_none_without_inputs():
    scores = calculate_detailed_habitability_scores(
        {"pl_name": "Sem Dados", "classification": "Unknown"}, None, W)
    for key in ("Size", "Density", "Mass", "Atmosphere Potential",
                "Liquid Water Potential", "Habitable Zone Position",
                "Host Star Type", "System Age", "Star Metallicity",
                "Orbital Eccentricity"):
        assert scores[key][0] is None, key


def test_report_display_phrase():
    info = get_score_info({"ESI": (None, "#757575")}, "ESI")
    assert info["display"] == INSUFFICIENT_DATA_TEXT
    assert info["text"] == INSUFFICIENT_DATA_TEXT
    info = get_score_info({"ESI": (87.77, "#4CAF50")}, "ESI")
    assert info["display"] == "87.77%"


def test_hwc_fallback_fills_missing_api_fields():
    """NASA API is primary; HWC fills gaps (mass/radius/age/ESI)."""
    repo = os.path.join(os.path.dirname(__file__), "..")
    hwc = load_hwc_catalog(os.path.join(repo, "lifesearch/data/hwc.csv"))
    hz = load_hzgallery_catalog(
        os.path.join(repo, "lifesearch/data/table-hzgallery.csv"))
    # API returned the planet but without mass/radius/age.
    api = {"pl_name": "LHS 1140 b", "pl_eqt": 226.0}
    merged = merge_data_sources(api, hwc, hz, normalize_name("LHS 1140 b"),
                                 "LHS 1140 b")
    assert merged["pl_masse"] == 5.6          # from HWC P_MASS
    assert merged["pl_rade"] == 1.73          # from HWC P_RADIUS
    assert merged["pl_esi_hwc"] > 60          # HWC P_ESI x100
    assert merged["hz_teqa"] is not None      # from HZGallery
    assert merged["pl_eqt"] == 226.0          # API value kept (primary)


def test_combined_report_five_planets_and_insufficient_data():
    planets = [
        ("Earth", dict(pl_name="Earth", pl_rade=1.0, pl_masse=1.0,
                       pl_dens=5.51, pl_eqt=255, pl_orbper=365.25,
                       pl_orbsmax=1.0, pl_orbeccen=0.017, st_spectype="G2V",
                       st_age=4.6, st_mass=1.0, st_rad=1.0, st_teff=5778,
                       hostname="Sun", sy_dist=0)),
        ("Kepler-22 b", dict(pl_name="Kepler-22 b", pl_rade=2.1,
                             pl_masse=9.1, pl_dens=5.0, pl_eqt=279,
                             pl_orbper=289.9, pl_orbsmax=0.85,
                             pl_orbeccen=0.0, st_spectype="G5V", st_age=7.0,
                             st_mass=0.97, st_rad=1.1, st_teff=5518,
                             hostname="Kepler-22", sy_dist=190)),
        ("LHS 1140 b", dict(pl_name="LHS 1140 b", pl_rade=1.73, pl_masse=5.6,
                            pl_dens=5.96, pl_eqt=226, pl_orbper=24.7,
                            pl_orbsmax=0.094, pl_orbeccen=0.0,
                            st_spectype="M4.5V", st_age=5.0, st_mass=0.184,
                            st_rad=0.216, st_teff=3096, hostname="LHS 1140",
                            sy_dist=15)),
        ("Jupiter", dict(pl_name="Jupiter", pl_rade=11.21, pl_masse=317.8,
                         pl_dens=1.33, pl_eqt=110, pl_orbper=4333,
                         pl_orbsmax=5.2, pl_orbeccen=0.049,
                         st_spectype="G2V", st_age=4.6, st_mass=1.0,
                         st_rad=1.0, st_teff=5778, hostname="Sun", sy_dist=0)),
        ("Kepler-186 f", dict(pl_name="Kepler-186 f", pl_rade=1.17,
                              pl_masse=1.71, pl_dens=5.9, pl_eqt=177,
                              pl_orbper=129.9, pl_orbsmax=0.43,
                              pl_orbeccen=0.04, st_spectype="M1V",
                              st_age=4.0, st_mass=0.54, st_rad=0.52,
                              st_teff=3788, hostname="Kepler-186",
                              sy_dist=151)),
        ("Planeta Sem Dados", dict(pl_name="Planeta Sem Dados")),
    ]
    processed = [process_planet_data(name, data, W) for name, data in planets]
    for res in processed[:5]:
        assert res["scores_for_report"]["ESI"][0] is not None
    assert processed[5]["scores_for_report"]["ESI"][0] is None

    templates = os.path.join(os.path.dirname(__file__), "..",
                             "app", "templates")
    env = Environment(loader=FileSystemLoader(templates))
    with tempfile.TemporaryDirectory() as out:
        path = generate_combined_report_html(processed, env, out)
        html = open(path, encoding="utf-8").read()
    for name, _ in planets:
        assert name in html
    assert INSUFFICIENT_DATA_TEXT in html
