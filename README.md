<p align="center">
  <img src="app/static/logo-mark.png" alt="LifeSearch logo" width="260">
</p>

# LifeSearch Web Application

LifeSearch Web is a Flask-based application for analyzing exoplanet habitability.  
It integrates [NASA Exoplanet Archive](https://exoplanetarchive.ipac.caltech.edu) data with the [HWC](https://phl.upr.edu/hwc), [HZGallery](https://www.hzgallery.org) and [ExoAtmospheres (IAC)](https://research.iac.es/proyecto/exoatmospheres) catalogs, and generates detailed reports with visualizations.

## Project Structure

```
.
├── CONTRIBUTING.md              # Guidelines for contributing to the project
├── LICENSE                      # Project license information
├── README.md                    # This README file
├── app/                         # Flask application source code
│   ├── __init__.py            # Initializes the Flask app, registers blueprints
│   ├── forms.py               # Defines WTForms for user input
│   ├── routes.py              # Defines all application routes and API endpoints
│   ├── static/                # Static assets like CSS, JS, and images
│   │   ├── favicon.png        # Browser favicon (transparent)
│   │   └── logo-mark.png      # Official logo: telescope emblem, transparent PNG
│   └── templates/             # Jinja2 HTML templates for rendering pages
│       ├── base.html          # Base template for consistent page structure
│       ├── combined_template.html # Template for combined planet reports
│       ├── configure.html     # Page to configure habitability weights
│       ├── error.html         # Template for error pages (404, 500)
│       ├── index.html         # Home page with planet search form
│       ├── report_template.html # Template for individual planet reports
│       ├── results.html       # Page displaying links to generated reports
│       └── summary_template.html # Template for the summary report
├── cache/                       # Directory for caching external API data
│   └── cache.txt                # Placeholder file for cache directory
├── docs/                        # MkDocs documentation source files
│   ├── about.md               # About page for the documentation
│   ├── api/                   # API documentation
│   │   ├── data.md            # Documentation for data handling functions
│   │   ├── lifesearch_main.md # Documentation for main logic functions
│   │   ├── reports.md         # Documentation for report generation functions
│   │   └── routes.md          # Documentation for API routes
│   ├── formulas_lifesearch.md # Documentation on LifeSearch formulas
│   ├── index.md               # Main index page for the documentation
│   ├── sources.md             # Documentation on data sources
│   └── user_guide.md          # User guide for the application
├── lifesearch/                  # Core logic and data processing for LifeSearch
│   ├── __init__.py            # Initializes the lifesearch module
│   ├── cache/                 # Internal cache for lifesearch module
│   │   └── cache.txt          # Placeholder file
│   ├── data/                  # Local data files (CSV)
│   │   ├── hwc.csv            # Habitable Worlds Catalog data
│   │   └── table-hzgallery.csv # Habitable Zone Gallery data
│   ├── data.py                # Functions for data retrieval and processing
│   ├── lifesearch_main.py     # Main calculations and logic for planet analysis
│   └── reports.py             # Functions for generating reports and plots
├── lifesearch-docker.dockerfile # Dockerfile for building the application image
├── lifesearch-docker.dockerignore # Files to ignore when building Docker image
├── lifesearch_results/          # Directory where generated reports and charts are saved
│   └── lifesearch_results_YYYYMMDD_HHMMSS/ # Example session-specific subdirectory
│       ├── charts/            # Charts generated for this session
│       └── *.html             # HTML reports for this session
├── mkdocs.yml                   # MkDocs configuration file
├── requirements-dev.txt         # Development dependencies (e.g., for MkDocs, testing)
├── requirements.txt             # Production dependencies for the Flask application
├── run.py                       # Entry point to run the Flask development server
├── tests/                       # Unit and integration tests for the application
│   ├── conftest.py            # Pytest configuration and fixtures
│   ├── test_data.py           # Tests for data handling functions
│   ├── test_forms.py          # Tests for WTForms
│   ├── test_lifesearch_main.py # Tests for main calculation logic
│   ├── test_reports.py        # Tests for report generation
│   └── test_routes.py         # Tests for Flask routes and API endpoints
└── todo.md                      # Development task list
```

## Try it online or run it locally

**Just want to try LifeSearch without installing anything?** A hosted demo runs on Render's free plan, deployed from this repository via `render.yaml`. Open [lifesearch-8a20.onrender.com](https://lifesearch-8a20.onrender.com/) in your browser and start searching planets right away, with no Python and no setup. Note that free instances sleep after a period of inactivity, so the first visit may take 30–60 seconds to wake up.

**Prefer to run it yourself?** You need Python 3.10+ (3.12 recommended). From the project root:

```bash
python3 -m venv .venv
source .venv/bin/activate        # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Then open <http://127.0.0.1:8000/> in your browser.

Environment variables (all optional for local development):

| Variable | Purpose | Default |
| --- | --- | --- |
| `PORT` | Port the server listens on | `8000` |
| `FLASK_SECRET_KEY` | Flask session secret; set a strong random value in production (required on Render) | development fallback locally |
| `FLASK_DEBUG` | Set to `1` to enable Flask debug mode and the reloader locally | off |
| `RESULTS_RETENTION_HOURS` | Generated report runs older than this are deleted automatically | `24` |
| `RESULTS_MAX_RUNS` | Maximum number of generated report runs kept on disk | `50` |
| `LIFESEARCH_CATALOG_AUTO_UPDATE` | Set to `0` to disable automatic HWC/HZGallery catalog updates | on |
| `LIFESEARCH_CATALOG_TTL_HOURS` | Hours between automatic catalog update checks | `168` (7 days) |
| `LIFESEARCH_CHART_DPI` | Resolution (dpi) of the PNG charts in generated reports; raise it (e.g. `200` or `300`) for larger/print-quality charts, lower it for faster, smaller reports | `120` |

Report charts are rendered at `LIFESEARCH_CHART_DPI` (default `120`, down from the previous fixed `150`, so reports generate faster and the PNGs are smaller while staying crisp on screen). If you want bigger charts (for print, slides, or zooming in), set `LIFESEARCH_CHART_DPI=200` (or `300`) before starting the app; only the PNG resolution changes, never the chart data or calculations. The ESI histogram's catalog distribution is precomputed once and cached until `hwc.csv` changes, instead of re-reading and re-binning the catalog for every report.

The bundled Habitable Worlds Catalog (`lifesearch/data/hwc.csv`) and HZGallery (`lifesearch/data/table-hzgallery.csv`) snapshots refresh themselves: on startup, a background thread re-downloads them from upstream (PHL @ UPR Arecibo and hzgallery.org) when the last check is older than `LIFESEARCH_CATALOG_TTL_HOURS`. A download is only accepted after validation (expected columns, plausible planet count, no drastic shrink), replacement is atomic with the previous file kept as `.bak`, and any failure keeps the bundled snapshot as fallback, so startup never blocks on the network. To update on demand, run `python -m lifesearch.catalog_update --force`.

Generated reports are cleaned up automatically so the server does not fill up: on startup and after each new report, runs older than `RESULTS_RETENTION_HOURS` are deleted and only the `RESULTS_MAX_RUNS` most recent runs are kept. The report you just generated is never deleted by the cleanup.

For a production-style local run, use Gunicorn instead of the development server:

```bash
FLASK_SECRET_KEY=change-me gunicorn run:app --bind 0.0.0.0:8000 --workers 1 --threads 4 --timeout 120
```

## Configuration and Execution

1.  **Prerequisites**:
    *   Python 3.8 or higher
    *   `pip` to install dependencies
    *   Postman (for API tests)
    *   Docker (for containerized deployment)

2.  **Clone the repository (or extract files from ZIP)**:
    Navigate to the directory where you want to save the project.

3.  **Create and Activate a Virtual Environment (Recommended)**:
    ```bash
    python3 -m venv lifesearch_env
    source lifesearch_env/bin/activate   # On Linux/macOS
    # lifesearch_env\Scripts\activate    # On Windows
    ```

4.  **Install Dependencies**:
    In the project's root directory (where `requirements.txt` is located), run:
    ```bash
    pip install -r requirements.txt
    ```

5.  **Install Development Dependencies (for MkDocs and other dev tools)**:
    ```bash
    pip install -r requirements-dev.txt
    ```

6.  **Run MkDocs Documentation (Optional)**:
    After installing development dependencies, you can serve the documentation locally:
    ```bash
    mkdocs serve -a 0.0.0.0:8000
    ```
    The documentation will be accessible at `http://0.0.0.0:8000/` in your browser.

7.  **Configure Flask Secret Key (Optional for Development)**:
    The application uses a default secret key for development. For production, it is highly recommended to set a `FLASK_SECRET_KEY` environment variable with a secure value.

8.  **Run the Application**:
    In the project's root directory, run:
    ```bash
    python run.py
    ```
    The application will be accessible at `http://127.0.0.1:8000/` in your browser (set the `PORT` environment variable to use a different port).

9.  **Run API Tests (Optional)**:
    To run the API tests using Postman:
    *   Import the `lifesearch_api_tests.json` collection into Postman.
    *   Ensure the Flask application is running locally (step 8).
    *   Set the `base_url` environment variable in Postman to `http://127.0.0.1:5000`.
    *   Run the collection or individual requests within Postman.

## Docker Deployment

To build and run the application using Docker:

1.  **Build the Docker image**:
    ```bash
    docker build -t lifesearch-app -f lifesearch-docker.dockerfile .
    ```

2.  **Run the Docker container**:
    ```bash
    docker run -p 5000:5000 lifesearch-app
    ```
    The application will be accessible at `http://localhost:5000/`.

## Features

*   **Home Page (`/`)**: Allows the user to enter exoplanet names (separated by comma or newline) and, optionally, override specific parameters for each planet.
*   **Configuration Page (`/configure`)**: Allows the user to adjust weights for different habitability factors (ESI, SPH) and for PHI components. These weights are saved in the user's session.
*   **Results Page (`/results`)**: After the search, this page displays links to the generated reports:
    *   Individual reports for each processed planet.
    *   Summary report (if multiple planets are processed).
    *   Combined report (if multiple planets are processed).
*   **Reports**: HTML reports include detailed information about the planet, star, orbit, habitability scores (ESI, SPH, PHI), and charts (habitable-zone map with an Earth-equivalent-distance reference, mass-radius diagram against Earth/Neptune/Jupiter, equilibrium temperature vs insolation with habitable-zone flux bands, ESI histogram against the whole Habitable Worlds Catalog, score comparison, and an ESI/SPH/PHI/SEPHI/ABI index radar in the summary/combined reports).
*   **Optional scenarios**: Each planet card can export or import a JSON scenario with parameters, ABI factor toggles and supposed scores. This is only a convenience and is never required.
*   **Cache**: NASA Exoplanet Archive API data is cached to improve performance and reduce the number of API calls. The cache expires after 24 hours.
*   **Logging**: The application logs information about its operation, including API calls, data processing, and errors.

## How to Use


## 🌐 Web Interface Instructions

### 1. Access the Home Page
Open the application in your browser. You’ll see a search form for planet names.

### 2. Enter Planet Names
Type the names of the exoplanets you want to analyze.  
- You can separate them with commas **or** enter one per line.  
- Example:  
Kepler-452 b, TRAPPIST-1 e


### 3. (Optional) Configure Habitability Weights
Click **Configure Weights** to adjust the importance of various habitability metrics:  
- ESI (Earth Similarity Index)  
- PHI (Planetary Habitability Index)  
- SPH (Standard Primary Habitability)  
- SEPHI (Standard Exoplanet Habitability Index)  

Default values:  
- General habitability factors → `1.0`  
- PHI factors → `0.25`

### 4. (Optional) Override Planetary Parameters Orbital, Physical and Star Factors ESI and PHI values
You can input custom values for planets using the **Parameters** field.  

### 5. Click **Search Planets**
The system will:
- Fetch data from the NASA Exoplanet Archive (with local caching in `lifesearch/cache`)  
- Merge it with the HWC (`hwc.csv`), HZGallery (`table-hzgallery.csv`) and ExoAtmospheres (`exoatmospheres.csv`, molecular detections) catalogs  
- Apply your weight configuration  
- Generate detailed reports with charts and metrics  

### 6. View Results
You’ll be redirected to a results page with links to:
- **Individual Planet Reports** → One per planet  
- **Summary Report** → Aggregated metrics in a single view  
- **Combined Report** → Direct comparison of planets across multiple factors  

## Notes

*   Charts are saved as PNG images in the `lifesearch_results/session_name_YYYYMMDD_HHMMSS/charts/` directory and are referenced in the HTML reports.
*   For production deployment, use a WSGI server like Gunicorn or Waitress instead of the Flask development server.

## Recent calculation fixes and test coverage

- **Equilibrium temperature (Teq):** when `pl_eqt` is missing, the stellar radius is converted from solar radii to AU (1 R☉ = 0.00465047 AU) before applying Teq = Teff · sqrt(R*/(2a)) · (1−A)^0.25. Earth without a measured `pl_eqt` now yields ≈255 K.
- **HWC temperature fallback:** the Habitable Worlds Catalog column `P_TEMP_EQUIL` (already in Kelvin, e.g. Kepler-22 b = 243.87 K) fills `pl_eqt` when the NASA Exoplanet Archive has no value; NASA values still take precedence.
- **Missing data:** scores that cannot be computed for lack of input data display **"Not enough data to calculate"** (grey) instead of a misleading 0%. Genuinely low scores remain numeric.
- **Planet comparison:** searching 4–5 planets produces individual, summary and combined reports side by side (verified end to end with Earth, Kepler-22 b, LHS 1140 b, Jupiter and Kepler-186 f).
- **Tests:** the suite currently has **213 tests**, including golden tests (`tests/test_golden_planets.py`) pinning hand-checked ESI/SPH/PHI/SEPHI values for Earth, Kepler-22b, LHS 1140 b and Jupiter, and `tests/test_insufficient_data.py` for the missing-data behaviour. Run them with `python -m pytest -q`.


## Author

Pedro Gabriel Pissarra is not a professional astronomer. He is a citizen scientist who thinks outside the box, follows a thousand questions at once, and had the nerve to take those ideas to people at the top of the field, who stopped to reflect on them. He writes about astronomy and cosmic signals on [Medium](https://medium.com/@pedro.pissarra).
