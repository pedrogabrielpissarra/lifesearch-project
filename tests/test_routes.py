import pytest
from app import create_app  # Flask app comes from app/__init__.py


@pytest.fixture
def client():
    app = create_app()
    app.config.update({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "test_secret"
    })
    with app.test_client() as client:
        yield client


class TestRoutes:
    def test_index_get(self, client):
        """GET in /index should return 200 and contain 'LifeSearch Web'"""
        response = client.get("/index")
        assert response.status_code == 200
        assert b"LifeSearch Web" in response.data

    def test_how_to_use_page_and_nav_link(self, client):
        """How to Use page renders its sections and is linked in the header."""
        response = client.get("/how-to-use")
        assert response.status_code == 200
        for marker in (b"How to Use LifeSearch", b"What LifeSearch is for",
                       b"Who it is for", b"Use cases", b"Step by step",
                       b"Astrobiology", b"measured", b"estimated",
                       b"assumed by user", b"no data", b"Configure Weights",
                       b"NASA Exoplanet Archive", b"ExoAtmospheres",
                       b"ESI", b"SPH", b"PHI", b"SEPHI", b"ABI",
                       b"Presence of Moons", b"Likely present",
                       b"Unlikely present", b"Optional scenario JSON",
                       b"download a sample scenario",
                       b"Show the sample scenario JSON",
                       b'"format": "lifesearch-scenario"',
                       b'"presence_of_moons": 85'):
            assert marker in response.data, marker
        for url in (b"https://exoplanetarchive.ipac.caltech.edu",
                    b"https://phl.upr.edu/hwc",
                    b"https://www.hzgallery.org",
                    b"https://research.iac.es/proyecto/exoatmospheres"):
            assert b'href="' + url + b'"' in response.data, url
        assert response.data.count(b'target="_blank" rel="noopener"') >= 4
        assert b'href="/static/sample-scenario.json"' in response.data
        assert b'download="kepler-22-b-lifesearch-scenario.json"' in response.data
        index = client.get("/index")
        assert index.status_code == 200
        assert b'href="/how-to-use"' in index.data
        assert b"How to Use" in index.data

    def test_logo_and_favicon_are_referenced_and_served(self, client):
        """The telescope emblem is the official logo: header, favicon, README."""
        import io
        from pathlib import Path

        from PIL import Image

        response = client.get("/index")
        assert response.status_code == 200
        assert b'/static/logo-mark.png' in response.data
        assert b'<a href="/index" aria-label="LifeSearch home">' in response.data
        assert b'rel="icon"' in response.data
        assert b'/static/favicon.png' in response.data

        readme = Path(__file__).resolve().parents[1].joinpath(
            "README.md").read_text(encoding="utf-8")
        assert 'src="app/static/logo-mark.png"' in readme
        assert 'src="app/static/logo.png"' not in readme

        for filename in ("logo-mark.png", "favicon.png"):
            asset = client.get(f"/static/{filename}")
            assert asset.status_code == 200
            assert asset.mimetype == "image/png"
            assert asset.data.startswith(b"\x89PNG\r\n\x1a\n")
            # Transparent corners, opaque emblem in the middle.
            image = Image.open(io.BytesIO(asset.data)).convert("RGBA")
            alpha = image.getchannel("A")
            assert alpha.getpixel((0, 0)) == 0
            assert alpha.getpixel((image.width - 1, image.height - 1)) == 0
            assert alpha.getpixel((image.width // 2, image.height // 2)) == 255

    def test_sample_scenario_is_valid_downloadable_and_documented(self, client):
        """The sample JSON can be imported and matches the MkDocs copy."""
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        response = client.get("/static/sample-scenario.json")
        assert response.status_code == 200
        assert response.mimetype == "application/json"
        sample = json.loads(response.data)
        assert sample["format"] == "lifesearch-scenario"
        assert sample["version"] == 1
        assert sample["planet_name"] == "Kepler-22 b"
        assert sample["parameters"] == sample["parameter_overrides"]
        assert sample["astrobiology"]["enabled"]["presence_of_moons"] is True
        assert sample["astrobiology"]["assumed"]["presence_of_moons"] == 85

        docs_sample = root.joinpath(
            "docs", "examples", "sample-scenario.json").read_bytes()
        assert docs_sample == response.data
        guide = root.joinpath("docs", "user_guide.md").read_text(
            encoding="utf-8")
        assert "Presence of Moons" in guide
        assert "optional scenario JSON" in guide
        assert "[download the sample scenario](examples/sample-scenario.json)" in guide
        assert '"format": "lifesearch-scenario"' in guide
        assert "—" not in guide

    def test_loading_feedback_on_search_and_generate_reports(self, client):
        """Search/Generate show a spinner and lock against double-clicks."""
        response = client.get("/index")
        assert response.status_code == 200
        html = response.data.decode("utf-8")

        # Generate Reports: spinner in the button + status line below it.
        assert 'id="generate-reports-btn"' in html
        assert 'id="generate-reports-spinner"' in html
        assert 'id="generate-reports-status"' in html
        assert "Generating reports... This may take a few seconds." in html
        # Submit handler locks the button and blocks a second submission,
        # without preventing the first (real) form submission.
        assert "getElementById('parameters-form').addEventListener('submit'" in html
        assert "generateReportsSubmitted" in html
        assert "button.disabled = isLoading" in html
        assert "aria-busy" in html
        # Back-button (bfcache) restore re-enables the buttons.
        assert "addEventListener('pageshow'" in html

        # Search: spinner + disabled state while the request runs.
        assert 'id="search-planets-spinner"' in html
        assert "setSearchLoading(true)" in html
        assert "setSearchLoading(false)" in html
        assert "'Searching...'" in html

    def test_index_post_invalid(self, client):
        """POST in /index without planet names should return 200 and show error message"""
        response = client.post("/index", data={"planet_names": ""})
        assert response.status_code == 200
        assert b"Please enter at least one planet name." in response.data

    def test_clear_session(self, client):
        """POST in /api/clear-session should clear part of the session"""
        response = client.post("/api/clear-session")
        assert response.status_code == 200
        assert response.json["status"] == "partial session cleared"

    def test_debug_session(self, client):
        """GET in /api/debug-session should return session details"""
        response = client.get("/api/debug-session")
        assert response.status_code == 200
        assert "planet_names_list" in response.json
        assert "use_individual_weights" in response.json
        assert "planet_weights" in response.json

    def test_default_weights_do_not_change_reference(self, client, monkeypatch):
        from lifesearch.data import normalize_name

        def mock_process_planet_data(name, combined, weights):
            return {
                'planet_data_dict': {'pl_name': name, 'classification': 'Class'},
                'scores_for_report': {'ESI': (86.76, ''), 'PHI': (60.0, '')}
            }

        monkeypatch.setattr('app.routes.process_planet_data', mock_process_planet_data)
        monkeypatch.setattr('app.routes.fetch_exoplanet_data_api', lambda name: {'pl_name': name})
        monkeypatch.setattr('app.routes.merge_data_sources', lambda api, hwc, hz, norm: api)

        client.post('/api/save-planets-to-session', json={'planet_names': ['Kepler-452 b']})

        norm_name = normalize_name('Kepler-452 b')
        with client.session_transaction() as sess:
            sess['initial_hab_weights'] = {norm_name: {'Size': 1.0, 'Density': 1.0, 'Habitable Zone': 1.0}}
            sess['initial_phi_weights'] = {norm_name: {'Solid Surface': 0.25, 'Stable Energy': 0.25, 'Life Compounds': 0.25, 'Stable Orbit': 0.25}}

        base = client.get('/api/planets/reference_values').json['planets'][0]

        save_payload = {
            'use_individual_weights': True,
            'planet_weights': {
                'Kepler-452 b': {
                    'habitability': {'Size': 1.0, 'Density': 1.0, 'Habitable Zone': 1.0},
                    'phi': {'Solid Surface': 0.25, 'Stable Energy': 0.25, 'Life Compounds': 0.25, 'Stable Orbit': 0.25}
                }
            }
        }
        client.post('/api/save-planet-weights', json=save_payload)

        after = client.post('/api/planets/reference_values', json={'use_individual_weights': False, 'planet_weights': {}}).json['planets'][0]

        assert base == after
        with client.session_transaction() as sess:
            assert sess.get('planet_weights') in (None, {})
