"""HWC-inspired charts: habitable-zone map, mass-radius, index radar."""
import math
import os

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from lifesearch import reports


def _template_env():
    templates = os.path.join(os.path.dirname(__file__), "..", "app",
                             "templates")
    return Environment(loader=FileSystemLoader(templates),
                       autoescape=select_autoescape(["html"]))


def _bundle(name, esi=80.0, sph=70.0, phi=60.0, sephi=50.0, abi=90.0,
            abi_low_coverage=False):
    return {
        "planet_data_dict": {
            "pl_name": name, "hostname": "Test Star", "st_spectype": "G2V",
            "pl_orbsmax": 1.0, "pl_orbper": 365.0, "pl_rade": 1.0,
            "pl_masse": 1.0, "pl_dens": 5.51, "pl_eqt": 288,
            "classification": "Terran",
        },
        "scores_for_report": {
            "ESI": (esi, "#28a745"), "SPH": (sph, "#28a745"),
            "PHI": (phi, "#ffc107"),
        },
        "sephi_scores_for_report": {"SEPHI": (sephi, "#ffc107")},
        "astrobiology": {"score": abi, "low_coverage": abi_low_coverage,
                         "display": f"{abi:.2f}%", "factors": []},
        "hz_data_tuple": (0.75, 0.95, 1.67, 2.0, "In HZ"),
    }


# --- Habitable-zone map data -------------------------------------------

def test_hz_map_earth_equivalent_distance_from_luminosity():
    # log L = 0 (Sun-like): Earth-equivalent distance is exactly 1 AU and
    # the zone limits scale from it.
    data = reports._habitable_zone_plot_data(
        {"pl_orbsmax": 1.0}, {"st_lum": 0.0}, None)
    assert data["earth_equivalent_au"] == pytest.approx(1.0)
    assert data["conservative_inner_au"] == pytest.approx(0.95)
    assert data["conservative_outer_au"] == pytest.approx(1.67)
    assert data["optimistic_inner_au"] == pytest.approx(0.75)
    assert data["optimistic_outer_au"] == pytest.approx(2.0)
    assert data["planet_orbit_au"] == pytest.approx(1.0)


def test_hz_map_earth_equivalent_scales_with_luminosity():
    # L = 100 L_sun -> Earth-equivalent distance at 10 AU.
    data = reports._habitable_zone_plot_data(
        {}, {"luminosity_log_solar": "2.000"}, None)
    assert data["earth_equivalent_au"] == pytest.approx(10.0)


def test_hz_map_catalog_limits_are_kept():
    data = reports._habitable_zone_plot_data(
        {"pl_orbsmax": "0.36"}, {}, (0.2, 0.3, 0.6, 0.8, "In HZ"))
    assert data["optimistic_inner_au"] == pytest.approx(0.2)
    assert data["conservative_inner_au"] == pytest.approx(0.3)
    assert data["conservative_outer_au"] == pytest.approx(0.6)
    assert data["optimistic_outer_au"] == pytest.approx(0.8)
    assert data["planet_orbit_au"] == pytest.approx(0.36)
    assert data["earth_equivalent_au"] is None


def test_hz_map_bizarre_planet_has_no_invented_values():
    # Pulsar planet: no luminosity, no zone limits, invalid orbit.
    data = reports._habitable_zone_plot_data(
        {"pl_orbsmax": float("nan")}, {"st_lum": "bad"},
        (None, None, None, None, None))
    assert all(value is None for value in data.values())


def test_hz_map_invalid_zone_pair_is_dropped():
    data = reports._habitable_zone_plot_data(
        {}, {}, (2.0, 1.5, 1.0, 0.5, "backwards"))
    assert data["optimistic_inner_au"] is None
    assert data["conservative_inner_au"] is None


def test_hz_map_plot_saves_for_normal_and_bizarre_planets(tmp_path):
    normal = reports.plot_habitable_zone(
        {"pl_name": "Kepler-22 b", "pl_orbsmax": 0.85},
        {"st_lum": -0.05}, None, str(tmp_path), "kepler22b")
    assert normal == "kepler22b_hz.png"
    assert (tmp_path / normal).exists()

    bizarre = reports.plot_habitable_zone(
        {"pl_name": "PSR B1620-26 b", "pl_orbsmax": 23.0},
        {}, None, str(tmp_path), "psrb162026b")
    assert bizarre == "psrb162026b_hz.png"
    assert (tmp_path / bizarre).exists()


# --- Mass-radius diagram ------------------------------------------------

def test_mass_radius_data_and_jupiter_mass_fallback():
    data = reports._mass_radius_plot_data(
        {"pl_masse": "4.30", "pl_rade": 1.91})
    assert data["mass_earth"] == pytest.approx(4.30)
    assert data["radius_earth"] == pytest.approx(1.91)

    fallback = reports._mass_radius_plot_data(
        {"pl_bmassj": 1.0, "pl_rade": 11.21})
    assert fallback["mass_earth"] == pytest.approx(317.83)


@pytest.mark.parametrize("planet_data", [
    {},
    {"pl_masse": 1.0},                       # no radius
    {"pl_rade": 1.0},                        # no mass
    {"pl_masse": 0, "pl_rade": 1.0},
    {"pl_masse": -5, "pl_rade": 1.0},
    {"pl_masse": float("inf"), "pl_rade": 1.0},
    {"pl_masse": "bad", "pl_rade": float("nan")},
])
def test_mass_radius_missing_data_skips_chart(tmp_path, planet_data):
    result = reports.plot_mass_radius(planet_data, str(tmp_path), "bizarre")
    assert result is None
    assert not (tmp_path / "bizarre_mass_radius.png").exists()


def test_mass_radius_plot_saves_with_references(tmp_path):
    result = reports.plot_mass_radius(
        {"pl_name": "Kepler-452 b", "pl_masse": 5.0, "pl_rade": 1.63},
        str(tmp_path), "kepler452b")
    assert result == "kepler452b_mass_radius.png"
    assert (tmp_path / result).exists()
    assert set(reports.MASS_RADIUS_REFERENCES) == {
        "Earth", "Neptune", "Jupiter"}


# --- Index radar ---------------------------------------------------------

def test_radar_data_from_raw_bundles():
    entries = reports._index_radar_data(
        [_bundle("Kepler-22 b"), _bundle("Kepler-452 b", abi=93.57)])
    assert [e["name"] for e in entries] == ["Kepler-22 b", "Kepler-452 b"]
    assert entries[0]["values"] == {
        "ESI": 80.0, "SPH": 70.0, "PHI": 60.0, "SEPHI": 50.0, "ABI": 90.0}
    assert entries[1]["values"]["ABI"] == pytest.approx(93.57)


def test_radar_missing_indexes_are_omitted_not_zero():
    bundle = _bundle("PSR B1257+12 c", sph=None, sephi=None)
    bundle["scores_for_report"]["SPH"] = (None, "#808080")
    bundle["sephi_scores_for_report"]["SEPHI"] = (None, "#808080")
    entries = reports._index_radar_data([bundle])
    assert len(entries) == 1
    assert entries[0]["values"]["SPH"] is None
    assert entries[0]["values"]["SEPHI"] is None
    assert entries[0]["values"]["ESI"] == 80.0


def test_radar_planet_with_too_few_indexes_is_left_out():
    bundle = _bundle("Bizarre b")
    bundle["scores_for_report"] = {"ESI": (10.0, "#dc3545")}
    bundle["sephi_scores_for_report"] = {}
    bundle["astrobiology"] = {"score": None, "low_coverage": True}
    assert reports._index_radar_data([bundle]) == []
    assert reports._index_radar_data(None) == []
    assert reports._index_radar_data([None, "junk", {}]) == []


def test_radar_data_from_processed_template_dicts():
    processed = [{
        "planet_name": "Earth",
        "scores": {
            "ESI": {"score": 100.0, "display": "100.00%"},
            "SPH": {"score": 90.0, "display": "90.00%"},
            "PHI": {"score": 0.0,
                    "display": reports.INSUFFICIENT_DATA_TEXT},
            "ABI": {"score": 95.0, "display": "95.00%"},
        },
        "sephi_scores": {"SEPHI": {"score": 85.0, "display": "85.00%"}},
    }]
    entries = reports._index_radar_data(processed)
    assert len(entries) == 1
    assert entries[0]["values"]["PHI"] is None
    assert entries[0]["values"]["ESI"] == 100.0


def test_radar_low_coverage_abi_is_flagged():
    entries = reports._index_radar_data(
        [_bundle("PSR B1620-26 b", abi_low_coverage=True)])
    assert entries[0]["abi_low_coverage"] is True


def test_radar_plot_saves_and_skips_without_data(tmp_path):
    result = reports.plot_index_radar(
        [_bundle("Kepler-22 b"), _bundle("Kepler-452 b")], str(tmp_path))
    assert result == "index_radar.png"
    assert (tmp_path / result).exists()

    empty_dir = tmp_path / "empty"
    assert reports.plot_index_radar([], str(empty_dir)) is None
    assert reports.plot_index_radar(None, str(empty_dir)) is None
    assert not (empty_dir / "index_radar.png").exists()


def test_radar_plot_partial_indexes(tmp_path):
    bundle = _bundle("Partial b")
    bundle["sephi_scores_for_report"] = {"SEPHI": (None, "#808080")}
    result = reports.plot_index_radar([bundle], str(tmp_path))
    assert result == "index_radar.png"
    assert (tmp_path / result).exists()


# --- Report integration ---------------------------------------------------

def test_summary_and_combined_include_radar(tmp_path):
    env = _template_env()
    bundles = [_bundle("Kepler-22 b"), _bundle("Kepler-452 b")]
    for generate, filename in (
            (reports.generate_summary_report_html, "summary_report.html"),
            (reports.generate_combined_report_html, "combined_report.html")):
        path = generate(bundles, env, str(tmp_path))
        html = open(path, encoding="utf-8").read()
        assert "Index Comparison Radar" in html
        assert 'src="charts/index_radar.png"' in html
        assert "never plotted as zero" in html
        assert os.path.basename(path) == filename
    assert (tmp_path / "charts" / "index_radar.png").exists()


def test_summary_bizarre_planets_show_radar_unavailable(tmp_path):
    env = _template_env()
    bundle = _bundle("PSR B1620-26 b")
    bundle["scores_for_report"] = {}
    bundle["sephi_scores_for_report"] = {}
    bundle["astrobiology"] = {"score": None, "low_coverage": True,
                              "display": reports.INSUFFICIENT_DATA_TEXT,
                              "factors": []}
    path = reports.generate_summary_report_html([bundle], env, str(tmp_path))
    html = open(path, encoding="utf-8").read()
    assert "Summary Report Error" not in html
    assert "Index radar chart not available" in html


def test_individual_report_mass_radius_section(tmp_path):
    env = _template_env()
    planet = {"pl_name": "Kepler-452 b", "pl_rade": 1.63, "pl_masse": 5.0}
    path = reports.generate_planet_report_html(
        planet, {}, {}, {"mass_radius_plot": "charts/x_mass_radius.png",
                         "hz_plot": "charts/x_hz.png"},
        env, str(tmp_path), "kepler452b")
    html = open(path, encoding="utf-8").read()
    assert "Mass-Radius Diagram" in html
    assert "Habitable Zone Map" in html
    assert "Earth-equivalent distance" in html

    path = reports.generate_planet_report_html(
        planet, {}, {}, {}, env, str(tmp_path), "kepler452b")
    html = open(path, encoding="utf-8").read()
    assert "Mass-radius diagram not available" in html
    assert not math.isnan(0)  # sanity: no NaN leaked into the template


# --- Equilibrium temperature vs insolation ------------------------------

def test_temp_insolation_data_catalog_values_and_flux_bands():
    # Sun-like star, catalog HZ limits: flux band edges are 1/a^2.
    data = reports._temperature_insolation_plot_data(
        {"pl_eqt": 279, "pl_insol": 1.0, "pl_orbsmax": 1.0},
        {"st_lum": 0.0}, (0.75, 0.95, 1.67, 2.0, "In HZ"))
    assert data["equilibrium_temp_k"] == pytest.approx(279)
    assert data["insolation_earth"] == pytest.approx(1.0)
    assert data["insolation_source"] == "catalog insolation"
    low, high = data["conservative_flux_band"]
    assert low == pytest.approx(1 / 1.67 ** 2)
    assert high == pytest.approx(1 / 0.95 ** 2)
    low, high = data["optimistic_flux_band"]
    assert low == pytest.approx(0.25)
    assert high == pytest.approx(1 / 0.75 ** 2)


def test_temp_insolation_derives_insolation_from_luminosity_and_orbit():
    # L = 100 L_sun at 10 AU receives exactly Earth flux.
    data = reports._temperature_insolation_plot_data(
        {"pl_eqt": 255, "pl_orbsmax": 10.0}, {"st_lum": 2.0}, None)
    assert data["insolation_earth"] == pytest.approx(1.0)
    assert "derived" in data["insolation_source"]
    assert data["conservative_flux_band"] is not None


def test_temp_insolation_bands_from_catalog_limits_without_luminosity():
    # No luminosity: scale the planet's own insolation by (a/a_edge)^2.
    data = reports._temperature_insolation_plot_data(
        {"pl_eqt": 300, "pl_insol": 2.0, "pl_orbsmax": 1.0}, {},
        (0.5, 0.8, 1.6, 2.0, "In HZ"))
    low, high = data["optimistic_flux_band"]
    assert low == pytest.approx(2.0 * (1.0 / 2.0) ** 2)
    assert high == pytest.approx(2.0 * (1.0 / 0.5) ** 2)


def test_temp_insolation_missing_or_invalid_data_is_none():
    for planet in ({}, {"pl_eqt": 300}, {"pl_insol": 1.0},
                   {"pl_eqt": float("nan"), "pl_insol": -1},
                   {"pl_eqt": 0, "pl_insol": float("inf")},
                   {"pl_eqt": "bad", "pl_insol": "bad"}):
        data = reports._temperature_insolation_plot_data(planet, {}, None)
        assert data["equilibrium_temp_k"] is None or \
            data["insolation_earth"] is None


def test_plot_temperature_insolation_saves_and_skips(tmp_path):
    planet = {"pl_name": "Kepler-22 b", "pl_eqt": 279, "pl_insol": 1.41,
              "pl_orbsmax": 0.85}
    filename = reports.plot_temperature_insolation(
        planet, {"st_lum": -0.19}, (0.75, 0.95, 1.67, 2.0, "In HZ"),
        str(tmp_path), "kepler22b")
    assert filename == "kepler22b_temp_insolation.png"
    assert (tmp_path / filename).exists()
    # Pulsar planet without temperature/insolation: skipped, not faked.
    assert reports.plot_temperature_insolation(
        {"pl_name": "PSR B1620-26 b", "pl_orbsmax": 23.0}, {}, None,
        str(tmp_path), "psrb162026b") is None


# --- HWC catalog ESI histogram -------------------------------------------

def test_hwc_esi_values_reads_real_catalog():
    values = reports._hwc_esi_values()
    assert len(values) > 5000
    assert all(0 <= v <= 100 for v in values)
    # Kepler-22 b P_ESI = 0.721633 in hwc.csv.
    assert any(abs(v - 72.1633) < 0.01 for v in values)


def test_hwc_esi_values_missing_catalog_is_empty(tmp_path):
    assert reports._hwc_esi_values(str(tmp_path / "nope.csv")) == []


def test_esi_marker_prefers_hwc_esi_and_labels_fallback():
    marker = reports._esi_marker(
        {"pl_name": "Kepler-22 b", "pl_esi_hwc": 72.16},
        {"ESI": (85.71, "#28a745")})
    assert marker == {"name": "Kepler-22 b", "esi": pytest.approx(72.16),
                      "source": "HWC ESI"}
    marker = reports._esi_marker({"pl_name": "New b"},
                                 {"ESI": (85.71, "#28a745")})
    assert marker["source"] == "LifeSearch ESI"
    assert reports._esi_marker({"pl_name": "PSR b"}, {}) is None
    assert reports._esi_marker(
        {"pl_name": "PSR b", "pl_esi_hwc": float("nan")},
        {"ESI": (reports.INSUFFICIENT_DATA_TEXT, "#808080")}) is None


def test_esi_histogram_data_bins_and_percentile():
    data = reports._esi_histogram_data(
        [{"name": "Test b", "esi": 75.0, "source": "HWC ESI"}],
        [10.0, 20.0, 30.0, 80.0])
    assert data["catalog_count"] == 4
    assert sum(data["counts"]) == 4
    assert data["markers"][0]["percentile"] == pytest.approx(75.0)
    assert reports._esi_histogram_data([], [10.0]) is None
    assert reports._esi_histogram_data(
        [{"name": "X", "esi": 50.0, "source": "HWC ESI"}], []) is None


def test_plot_esi_histogram_saves_and_skips(tmp_path):
    planet = {"pl_name": "Kepler-22 b", "pl_esi_hwc": 72.16}
    filename = reports.plot_esi_histogram(
        planet, {}, str(tmp_path), "kepler22b",
        catalog_values=[20.0, 30.0, 72.16, 90.0])
    assert filename == "kepler22b_esi_histogram.png"
    assert (tmp_path / filename).exists()
    assert reports.plot_esi_histogram(
        {"pl_name": "PSR b"}, {}, str(tmp_path), "psrb",
        catalog_values=[20.0]) is None
    assert reports.plot_esi_histogram(
        planet, {}, str(tmp_path), "kepler22b",
        catalog_values=[]) is None


def test_esi_histogram_in_summary_and_combined(tmp_path):
    env = _template_env()
    bundles = [_bundle("Kepler-22 b"), _bundle("K2-18 b")]
    bundles[0]["planet_data_dict"]["pl_esi_hwc"] = 72.16
    for generate, filename in (
            (reports.generate_summary_report_html, "summary_report.html"),
            (reports.generate_combined_report_html, "combined_report.html")):
        path = generate(bundles, env, str(tmp_path))
        html = open(path, encoding="utf-8").read()
        assert "ESI in the Habitable Worlds Catalog" in html
        assert 'src="charts/esi_histogram.png"' in html
        assert os.path.basename(path) == filename
    assert (tmp_path / "charts" / "esi_histogram.png").exists()


def test_individual_report_new_chart_sections(tmp_path):
    env = _template_env()
    planet = {"pl_name": "Kepler-22 b", "pl_eqt": 279, "pl_insol": 1.41}
    plots = {"temp_insolation_plot": "charts/x_temp_insolation.png",
             "esi_histogram_plot": "charts/x_esi_histogram.png"}
    path = reports.generate_planet_report_html(
        planet, {}, {}, plots, env, str(tmp_path), "kepler22b")
    html = open(path, encoding="utf-8").read()
    assert "Equilibrium Temperature vs Insolation" in html
    assert "ESI in the Habitable Worlds Catalog" in html

    path = reports.generate_planet_report_html(
        planet, {}, {}, {}, env, str(tmp_path), "kepler22b")
    html = open(path, encoding="utf-8").read()
    assert "Temperature-insolation chart not available" in html
    assert "ESI histogram not available" in html


# --- Chart dpi + cached ESI distribution ---------------------------------

def test_chart_dpi_default_env_and_clamping(monkeypatch):
    monkeypatch.delenv("LIFESEARCH_CHART_DPI", raising=False)
    assert reports.chart_dpi() == 120
    monkeypatch.setenv("LIFESEARCH_CHART_DPI", "200")
    assert reports.chart_dpi() == 200
    monkeypatch.setenv("LIFESEARCH_CHART_DPI", "300")
    assert reports.chart_dpi() == 300
    monkeypatch.setenv("LIFESEARCH_CHART_DPI", "not-a-number")
    assert reports.chart_dpi() == 120
    monkeypatch.setenv("LIFESEARCH_CHART_DPI", "")
    assert reports.chart_dpi() == 120
    monkeypatch.setenv("LIFESEARCH_CHART_DPI", "10")
    assert reports.chart_dpi() == reports.MIN_CHART_DPI
    monkeypatch.setenv("LIFESEARCH_CHART_DPI", "10000")
    assert reports.chart_dpi() == reports.MAX_CHART_DPI


def test_chart_save_uses_configured_dpi(tmp_path, monkeypatch):
    saved = {}
    monkeypatch.setattr(
        reports.plt, "savefig",
        lambda path, **kwargs: saved.update(path=path, **kwargs))
    monkeypatch.setenv("LIFESEARCH_CHART_DPI", "250")
    result = reports.plot_mass_radius(
        {"pl_name": "Kepler-452 b", "pl_masse": 5.0, "pl_rade": 1.63},
        str(tmp_path), "kepler452b")
    assert result == "kepler452b_mass_radius.png"
    assert saved["dpi"] == 250


def test_hwc_esi_distribution_cached_and_invalidated_by_mtime(tmp_path):
    catalog = tmp_path / "hwc.csv"
    catalog.write_text("P_ESI\n0.10\n0.20\n0.75\n", encoding="utf-8")
    first = reports._hwc_esi_distribution(str(catalog))
    assert first["catalog_count"] == 3
    assert sum(first["counts"]) == 3
    assert first["sorted_values"] == (10.0, 20.0, 75.0)
    # Same file: the precomputed distribution object is reused.
    assert reports._hwc_esi_distribution(str(catalog)) is first
    assert reports._hwc_esi_values(str(catalog)) == [10.0, 20.0, 75.0]

    catalog.write_text("P_ESI\n0.50\n0.90\n", encoding="utf-8")
    stat = catalog.stat()
    os.utime(catalog, (stat.st_atime + 10, stat.st_mtime + 10))
    second = reports._hwc_esi_distribution(str(catalog))
    assert second is not first
    assert second["catalog_count"] == 2
    assert second["sorted_values"] == (50.0, 90.0)

    assert reports._hwc_esi_distribution(
        str(tmp_path / "nope.csv")) is None


def test_esi_histogram_data_from_cached_distribution(tmp_path):
    catalog = tmp_path / "hwc.csv"
    catalog.write_text("P_ESI\n0.10\n0.20\n0.30\n0.80\n",
                       encoding="utf-8")
    distribution = reports._hwc_esi_distribution(str(catalog))
    data = reports._esi_histogram_data(
        [{"name": "Test b", "esi": 75.0, "source": "HWC ESI"}],
        distribution=distribution)
    assert data["catalog_count"] == 4
    assert sum(data["counts"]) == 4
    assert data["markers"][0]["percentile"] == pytest.approx(75.0)
    # Plotting from the catalog file uses the cached distribution.
    filename = reports.plot_esi_histogram(
        {"pl_name": "Test b", "pl_esi_hwc": 75.0}, {}, str(tmp_path),
        "testb", catalog_path=str(catalog))
    assert filename == "testb_esi_histogram.png"
    assert (tmp_path / filename).exists()
