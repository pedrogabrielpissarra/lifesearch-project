import json
import logging
import math
import os
from datetime import datetime

import pandas as pd
from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from jinja2 import Environment, FileSystemLoader

from lifesearch.data import (
    apply_parameter_overrides,
    fetch_exoplanet_data_api,
    load_hwc_catalog,
    load_hzgallery_catalog,
    merge_data_sources,
    normalize_name,
    parse_parameter_overrides,
)
from lifesearch.astrobiology import calculate_abi, sanitize_abi_config
from lifesearch.lifesearch_main import process_planet_data
from lifesearch.reports import (
    generate_combined_report_html,
    generate_planet_report_html,
    generate_summary_report_html,
    plot_esi_histogram,
    plot_habitable_zone,
    plot_mass_radius,
    plot_scores_comparison,
    plot_temperature_insolation,
)
from .forms import HabitabilityWeightsForm, PHIWeightsForm, PlanetSearchForm
from .results_cleanup import cleanup_old_results

logger = logging.getLogger(__name__)

# Blueprint for routes
routes_bp = Blueprint("routes", __name__)


def replace_nan_with_none(obj):
    """Recursively replaces float NaN values with None in a nested data structure.

    Args:
        obj (dict, list, float, or other): The object to process. Can be a dictionary,
                                            list, or a single value.

    Returns:
        The processed object with NaN values replaced by None.
    """
    if isinstance(obj, dict):
        return {k: replace_nan_with_none(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [replace_nan_with_none(elem) for elem in obj]
    elif isinstance(obj, float) and math.isnan(obj):
        return None
    return obj


def prepare_planet_dataset(planet_name, api_data, hwc_df, hz_gallery_df, logger=None):
    """Prepare combined planet data even when the external API is unavailable."""
    import logging
    logger = logger or logging.getLogger(__name__)

    normalized_planet_name = None

    if api_data is not None:
        if "pl_name" not in api_data or pd.isna(api_data.get("pl_name")):
            api_data["pl_name"] = planet_name
        normalized_planet_name = normalize_name(api_data.get("pl_name", planet_name))
    else:
        logger.warning(
            "Could not fetch API data for %s. Falling back to local catalogues for reference values.",
            planet_name,
        )
        normalized_planet_name = normalize_name(planet_name)

    combined_data = merge_data_sources(api_data, hwc_df, hz_gallery_df, normalized_planet_name)

    if not combined_data:
        logger.warning("No combined data available for %s after attempting fallbacks.", planet_name)
        return None, None

    combined_data.setdefault("pl_name", planet_name)
    sources = []
    if api_data is not None:
        sources.append("NASA Exoplanet Archive")
    if combined_data.get("pl_esi_hwc") is not None or combined_data.get("hwc_esi") is not None:
        sources.append("Habitable Worlds Catalog (HWC)")
    if not sources:
        sources = ["Habitable Worlds Catalog (HWC)", "HZGallery"]
    elif api_data is None:
        sources.append("HZGallery")
    combined_data["data_sources_used"] = sources
    combined_data["data_sources_text"] = "Data obtained from " + ", ".join(sources[:-1]) + (" and " if len(sources)>1 else "") + sources[-1] + "."
    return normalized_planet_name, combined_data


def get_template_env():
    """Initializes and returns a Jinja2 template environment.

    Configures the template loader to look for templates in the 'templates'
    directory relative to the application's root path. Enables autoescaping
    for security.

    Returns:
        jinja2.Environment: The configured Jinja2 environment.
    """
    template_loader = FileSystemLoader(searchpath=os.path.join(current_app.root_path, "templates"))
    return Environment(loader=template_loader, autoescape=True)  # Added autoescape for security


DEFAULT_HABITABILITY_WEIGHTS = {
    "Habitable Zone": 1.0, "Size": 1.0, "Density": 1.0, "Atmosphere": 1.0,
    "Water": 1.0, "Presence of Moons": 1.0, "Magnetic Activity": 1.0, "System Age": 1.0
}
DEFAULT_PHI_WEIGHTS = {
    "Solid Surface": 0.25, "Stable Energy": 0.25,
    "Life Compounds": 0.25, "Stable Orbit": 0.25
}


def _coerce_weight_value(value, fallback):
    """Attempt to convert a stored weight value into a float.

    Args:
        value: The weight value retrieved from the session or request payload.
        fallback (float or None): Value to return when conversion fails.

    Returns:
        float or None: The converted value or the fallback when conversion is not
        possible.
    """
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _merge_weights_with_defaults(defaults, overrides):
    """Combine default weights with overrides, coercing values to floats."""
    merged = {key: defaults[key] for key in defaults}
    if overrides and isinstance(overrides, dict):
        for key, value in overrides.items():
            fallback = merged.get(key)
            coerced = _coerce_weight_value(value, fallback)
            if coerced is not None:
                merged[key] = coerced
    return merged


def get_effective_weights(session_key, defaults):
    """Retrieve weight configuration from the session, falling back to defaults.

    Ensures that the session always keeps a baseline copy of the defaults so
    that other routes relying on the session (e.g., via AJAX) can reuse the
    same reference values without recalculating them.
    """
    defaults_dict = dict(defaults)
    stored_weights = session.get(session_key)
    if stored_weights is None:
        session[session_key] = dict(defaults_dict)
        session.modified = True
        return defaults_dict
    if not isinstance(stored_weights, dict):
        logger.warning(
            "Expected dict for session key '%s', got %s. Falling back to defaults.",
            session_key,
            type(stored_weights),
        )
        return defaults_dict
    return _merge_weights_with_defaults(defaults_dict, stored_weights)


def calculate_initial_habitability_weights(planet_data, esi_val):
    """Compute baseline habitability weights for a planet based on its ESI."""
    earth_params = {"pl_rade": 1.0, "pl_dens": 5.51, "pl_eqt": 255.0}
    esi_factors_map = {"pl_rade": "Size", "pl_dens": "Density", "pl_eqt": "Habitable Zone"}
    similarities = {}
    total_similarity = 0.0
    num_esi_params = 0

    for param_key, weight_key in esi_factors_map.items():
        planet_val = planet_data.get(param_key)
        earth_val = earth_params.get(param_key)
        if pd.notna(planet_val) and pd.notna(earth_val) and earth_val != 0:
            try:
                planet_val_fl = float(planet_val)
                earth_val_fl = float(earth_val)
                if (planet_val_fl + earth_val_fl) == 0:
                    similarity_component = 0.0
                else:
                    similarity_component = 1.0 - abs((planet_val_fl - earth_val_fl) / (planet_val_fl + earth_val_fl))
                if similarity_component < 0:
                    similarity_component = 0.0
                similarities[weight_key] = similarity_component
                total_similarity += similarity_component
                num_esi_params += 1
                logger.debug(
                    "Similarity for %s (%s): %s", param_key, weight_key, similarity_component
                )
            except (ValueError, TypeError) as exc:
                logger.warning("Could not compute similarity for %s: %s", param_key, exc)
                similarities[weight_key] = 0.0
        else:
            logger.warning(
                "Missing or invalid data for %s: planet_val=%s, earth_val=%s",
                param_key,
                planet_val,
                earth_val,
            )
            similarities[weight_key] = 0.0

    esi_target = esi_val / 100.0 if esi_val and esi_val > 0 else 0.0
    initial_weights = {key: 0.0 for key in esi_factors_map.values()}
    if num_esi_params > 0 and total_similarity > 0:
        for weight_key in esi_factors_map.values():
            initial_weights[weight_key] = similarities.get(weight_key, 0.0)
            logger.debug("Initial ESI weight for %s: %s", weight_key, initial_weights[weight_key])
    elif num_esi_params > 0:
        fallback = esi_target / num_esi_params if num_esi_params else 0.0
        for weight_key in esi_factors_map.values():
            initial_weights[weight_key] = fallback
        logger.warning("No valid similarities calculated. Using fallback for ESI weights.")
    return initial_weights


def calculate_initial_phi_weights(planet_data, phi_val):
    """Compute baseline PHI weights for a planet based on derived factors."""
    phi_factors = {
        "Solid Surface": 0.0,
        "Stable Energy": 0.0,
        "Life Compounds": 0.0,
        "Stable Orbit": 0.0,
    }

    classification = planet_data.get("classification", "") or ""
    if "Terran" in classification or "Superterran" in classification:
        phi_factors["Solid Surface"] = 0.8

    st_spectype = planet_data.get("st_spectype", "")
    st_age = planet_data.get("st_age")
    if isinstance(st_spectype, str) and st_spectype and pd.notna(st_age):
        try:
            st_age_float = float(st_age.strip()) if isinstance(st_age, str) else float(st_age)
            if 1.0 < st_age_float < 8.0 and (
                st_spectype.startswith("G") or st_spectype.startswith("K")
            ):
                phi_factors["Stable Energy"] = 0.7
        except (ValueError, TypeError, AttributeError) as exc:
            logger.warning("st_age could not be converted to float for Stable Energy: %s", exc)

    pl_orbeccen = planet_data.get("pl_orbeccen")
    if pd.notna(pl_orbeccen):
        try:
            pl_orbeccen_float = (
                float(pl_orbeccen.strip()) if isinstance(pl_orbeccen, str) else float(pl_orbeccen)
            )
            if pl_orbeccen_float < 0.2:
                phi_factors["Stable Orbit"] = 0.9
        except (ValueError, TypeError, AttributeError) as exc:
            logger.warning(
                "pl_orbeccen could not be converted to float for Stable Orbit: %s", exc
            )

    total_factor_score = sum(phi_factors.values())
    positive_factor_count = sum(1 for score in phi_factors.values() if score > 0)
    phi_target = phi_val / 100.0 if phi_val and phi_val > 0 else 0.0
    initial_weights = {key: 0.0 for key in phi_factors}
    if positive_factor_count > 0 and total_factor_score > 0 and phi_target > 0:
        for factor_name, factor_score in phi_factors.items():
            initial_weights[factor_name] = (factor_score / 4.0) * phi_target
            logger.debug(
                "Initial PHI weight for %s: %s", factor_name, initial_weights[factor_name]
            )
    elif phi_target > 0 and positive_factor_count > 0:
        fallback = phi_target / positive_factor_count
        for factor_name in phi_factors:
            initial_weights[factor_name] = fallback
        logger.warning("No valid PHI factors calculated. Using fallback for PHI weights.")
    return initial_weights


@routes_bp.app_context_processor
def inject_global_vars():
    """Injects global variables into the template context.

    Makes the current year and the datetime object available in all templates.

    Returns:
        dict: A dictionary of variables to inject into the template context.
    """
    return {
        "current_year": datetime.now().year,
        "datetime": datetime  # Make datetime object available for templates if needed
    }



def _parse_abi_config_input(raw):
    """Parse the Astrobiology tab JSON into {normalized_planet: config}."""
    parsed = {}
    if not raw:
        return parsed
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        logger.warning("Invalid astrobiology_config JSON; ignoring it.")
        return parsed
    if isinstance(data, dict):
        for planet_name, config in data.items():
            clean = sanitize_abi_config(config)
            if clean["enabled"] or clean["assumed"]:
                parsed[normalize_name(planet_name)] = clean
    return parsed


@routes_bp.route("/", methods=["GET", "POST"])
@routes_bp.route("/index", methods=["GET", "POST"], endpoint="index")
def index():
    """Handles the main page for planet search.

    Displays the planet search form. On GET request with 'restore=1' parameter,
    it restores planet names and parameter overrides from the session.
    On POST request (form submission), it validates the input, stores
    planet names and overrides in the session, and redirects to the results page.

    Returns:
        werkzeug.wrappers.response.Response: Renders the index.html template or
                                             redirects to the results page.
    """
    logger.info(f"Index: Initial session content: {dict(session)}")
    form = PlanetSearchForm()

    # Recovery session data via ?restore=1
    if request.method == "GET" and request.args.get("restore") == "1":
        planet_names_list = session.get("planet_names_list", [])
        parameter_overrides_input = session.get("parameter_overrides_input", "")

        logger.info(f"Index: Restoring session - planet_names_list={planet_names_list}, parameter_overrides_input={parameter_overrides_input}")

        if planet_names_list:
            form.planet_names.data = ", ".join(planet_names_list)
        if parameter_overrides_input:
            form.parameter_overrides.data = parameter_overrides_input

    # If is a form post submission (POST)
    if form.validate_on_submit():
        planet_names_input = form.planet_names.data
        parameter_overrides_input = form.parameter_overrides.data

        planet_names_list = [name.strip() for name in planet_names_input.replace(",", "\n").split("\n") if name.strip()]

        if not planet_names_list:
            flash("Please enter valid planet names.", "danger")
            logger.info("Index: No valid planet names provided")
            return render_template("index.html", form=form, title="LifeSearch Web")

        session["planet_names_list"] = planet_names_list
        session["parameter_overrides_input"] = parameter_overrides_input
        session["astrobiology_config"] = _parse_abi_config_input(
            form.astrobiology_config.data)
        session.modified = True
        logger.info(f"Index: Updated session with planet_names_list={planet_names_list}, parameter_overrides_input={parameter_overrides_input}")
        logger.info(f"Index: Session after update: {dict(session)}")

        return redirect(url_for("routes.results"))

    logger.info(f"Index: Rendering index.html with session: {dict(session)}")
    return render_template("index.html", form=form, title="LifeSearch Web")


@routes_bp.route("/how-to-use", methods=["GET"])
def how_to_use():
    """Renders the How to Use page explaining LifeSearch to new users."""
    return render_template("how_to_use.html", title="How to Use")


@routes_bp.route("/configure", methods=["GET", "POST"])
def configure():
    """Handles the configuration page for habitability and PHI weights.

    Displays forms for setting global and potentially planet-specific weights.
    Retrieves planet names from the session and fetches their reference ESI/PHI
    values based on current global weights for display.

    Returns:
        werkzeug.wrappers.response.Response: Renders the configure.html template.
    """
    planet_names_list = session.get("planet_names_list", [])
    logger.info(f"Configure: Full session content: {dict(session)}")
    logger.info(f"Configure: planet_names_list na sessão = {planet_names_list}")

    hab_form = HabitabilityWeightsForm(prefix="hab")
    phi_form = PHIWeightsForm(prefix="phi")

    default_hab_weights = dict(
        current_app.config.get("DEFAULT_HABITABILITY_WEIGHTS", DEFAULT_HABITABILITY_WEIGHTS)
    )
    default_phi_weights = dict(
        current_app.config.get("DEFAULT_PHI_WEIGHTS", DEFAULT_PHI_WEIGHTS)
    )
    current_global_hab_weights = get_effective_weights("habitability_weights", default_hab_weights)
    current_global_phi_weights = get_effective_weights("phi_weights", default_phi_weights)
    current_planet_specific_weights = session.get("planet_weights", {})
    use_individual = session.get("use_individual_weights", False)

    reference_values = []
    initial_hab_weights = {
        key: dict(value)
        for key, value in session.get("initial_hab_weights", {}).items()
        if isinstance(value, dict)
    }
    initial_phi_weights = {
        key: dict(value)
        for key, value in session.get("initial_phi_weights", {}).items()
        if isinstance(value, dict)
    }
    initial_hab_changed = False
    initial_phi_changed = False
    if planet_names_list:
        hwc_df = load_hwc_catalog(os.path.join(current_app.config["DATA_DIR"], "hwc.csv"))
        hz_gallery_df = load_hzgallery_catalog(os.path.join(current_app.config["DATA_DIR"], "table-hzgallery.csv"))

        for planet_name in planet_names_list:
            logger.info(f"Processing reference values for planet: {planet_name}")
            api_data = fetch_exoplanet_data_api(planet_name)

            normalized_planet_name, combined_data = prepare_planet_dataset(
                planet_name,
                api_data,
                hwc_df,
                hz_gallery_df,
                logger,
            )

            if not normalized_planet_name or not combined_data:
                logger.warning(
                    "Skipping %s because no combined data could be prepared for reference values.",
                    planet_name,
                )
                continue

            logger.debug(f"Combined data for {normalized_planet_name}: {combined_data}")

            habitability_weights_for_planet = dict(current_global_hab_weights)
            phi_weights_for_planet = dict(current_global_phi_weights)
            if use_individual:
                planet_specific_entry = current_planet_specific_weights.get(normalized_planet_name, {})
                if isinstance(planet_specific_entry, dict):
                    hab_overrides = planet_specific_entry.get("habitability")
                    if isinstance(hab_overrides, dict):
                        habitability_weights_for_planet.update(hab_overrides)
                    phi_overrides = planet_specific_entry.get("phi")
                    if isinstance(phi_overrides, dict):
                        phi_weights_for_planet.update(phi_overrides)

            processed_result = process_planet_data(
                normalized_planet_name,
                combined_data,
                {
                    "habitability": habitability_weights_for_planet,
                    "phi": phi_weights_for_planet
                }
            )

            if processed_result:
                planet_data = processed_result.get("planet_data_dict", {})
                scores = processed_result.get("scores_for_report", {})

                logger.info(f"Configure: scores para {normalized_planet_name}: {scores}")

                esi_data = scores.get("ESI")
                if isinstance(esi_data, tuple):
                    esi_val = esi_data[0]
                elif isinstance(esi_data, (float, int)):
                    esi_val = esi_data
                else:
                    esi_val = None

                phi_data = scores.get("PHI")
                if isinstance(phi_data, tuple):
                    phi_val = phi_data[0]
                elif isinstance(phi_data, (float, int)):
                    phi_val = phi_data
                else:
                    phi_val = None

                reference_planet = {
                    "name": planet_data.get("pl_name", normalized_planet_name),
                    "esi": esi_val,
                    "phi": phi_val,
                    "classification": planet_data.get("classification", "Unknown")
                }
                reference_values.append(reference_planet)

                if normalized_planet_name not in initial_hab_weights:
                    initial_hab_weights[normalized_planet_name] = calculate_initial_habitability_weights(
                        planet_data, esi_val
                    )
                    initial_hab_changed = True
                if normalized_planet_name not in initial_phi_weights:
                    initial_phi_weights[normalized_planet_name] = calculate_initial_phi_weights(
                        planet_data, phi_val
                    )
                    initial_phi_changed = True
    if initial_hab_changed or "initial_hab_weights" not in session:
        session['initial_hab_weights'] = initial_hab_weights
        session.modified = True
    if initial_phi_changed or "initial_phi_weights" not in session:
        session['initial_phi_weights'] = initial_phi_weights
        session.modified = True

    logger.info(f"Configure: reference_values = {reference_values}")
    logger.info(f"Configure: initial_hab_weights = {initial_hab_weights}")
    logger.info(f"Configure: initial_phi_weights = {initial_phi_weights}")
    logger.info(f"Configure: initial_hab_weights_json = {json.dumps(initial_hab_weights)}")
    logger.info(f"Configure: initial_phi_weights_json = {json.dumps(initial_phi_weights)}")
    return render_template(
        "configure.html",
        hab_form=hab_form,
        phi_form=phi_form,
        title="Configure Weights",
        reference_values=reference_values,
        default_hab_weights_json=json.dumps(default_hab_weights),
        default_phi_weights_json=json.dumps(default_phi_weights),
        current_global_hab_weights_json=json.dumps(current_global_hab_weights),
        current_global_phi_weights_json=json.dumps(current_global_phi_weights),
        current_planet_specific_weights_json=json.dumps(current_planet_specific_weights),
        use_individual_weights_val=use_individual,
        initial_hab_weights_json=json.dumps(initial_hab_weights),
        initial_phi_weights_json=json.dumps(initial_phi_weights)
    )


@routes_bp.route("/api/planets/reference-values", methods=["GET"])
def get_planet_reference_values_hyphen():
    """
    API endpoint (hyphenated path) to provide reference ESI, PHI, and classification
    for planets currently in the session.

    This endpoint calls `get_planet_reference_values` and is provided for frontend
    compatibility that might prefer hyphenated URLs.

    Returns:
        flask.Response: JSON response containing a list of planets with their
                        reference values.
    """
    return get_planet_reference_values()


@routes_bp.route("/api/planets/reference_values", methods=["GET", "POST"])
def get_planet_reference_values():
    """
    API endpoint to calculate and return reference ESI, PHI, and classification
    for planets in the session.

    On GET, uses global weights from the session or defaults.
    On POST, can accept `use_individual_weights` and `planet_weights` to calculate
    reference values with potentially different weights for each planet, without
    permanently saving these weights to the session from this endpoint.

    Returns:
        flask.Response: JSON response containing a list of planets, each with
                        'name', 'esi', 'phi', and 'classification'.
    """
    logger = current_app.logger
    planet_names_list = session.get("planet_names_list", [])
    logger.info(f"API reference_values: planet_names_list na sessão = {planet_names_list}")

    if not planet_names_list:
        return jsonify({"planets": []})

    # Handle POST data for individual weights without saving to session

    use_individual_weights = False
    planet_weights = {}
    if request.method == "POST":
        data = request.json or {}
        use_individual_weights = data.get("use_individual_weights", False)
        planet_weights = data.get("planet_weights", {})
        logger.info(f"API reference_values - POST data: use_individual_weights={use_individual_weights}, planet_weights={planet_weights}")
        if use_individual_weights and not planet_weights:
            use_individual_weights = False

    default_habitability_weights = dict(
        current_app.config.get("DEFAULT_HABITABILITY_WEIGHTS", DEFAULT_HABITABILITY_WEIGHTS)
    )
    default_phi_weights = dict(
        current_app.config.get("DEFAULT_PHI_WEIGHTS", DEFAULT_PHI_WEIGHTS)
    )
    global_habitability_weights = get_effective_weights("habitability_weights", default_habitability_weights)
    global_phi_weights = get_effective_weights("phi_weights", default_phi_weights)

    logger.info(f"API reference_values - Global weights: hab={global_habitability_weights}, phi={global_phi_weights}")

    hwc_df = load_hwc_catalog(os.path.join(current_app.config["DATA_DIR"], "hwc.csv"))
    hz_gallery_df = load_hzgallery_catalog(os.path.join(current_app.config["DATA_DIR"], "table-hzgallery.csv"))

    reference_planets = []

    for planet_name in planet_names_list:
        logger.info(f"Processing reference values for planet: {planet_name}")
        api_data = fetch_exoplanet_data_api(planet_name)

        normalized_planet_name, combined_data = prepare_planet_dataset(
            planet_name,
            api_data,
            hwc_df,
            hz_gallery_df,
            logger,
        )

        if not normalized_planet_name or not combined_data:
            logger.warning(
                "Skipping %s because no combined data could be prepared for reference values.",
                planet_name,
            )
            continue

        weights = {
            "habitability": dict(global_habitability_weights),
            "phi": dict(global_phi_weights)
        }
        if use_individual_weights:
            planet_specific_weights = planet_weights.get(normalized_planet_name)
            if not planet_specific_weights:
                for raw_name, override_values in planet_weights.items():
                    if normalize_name(raw_name) == normalized_planet_name:
                        planet_specific_weights = override_values
                        break
            if isinstance(planet_specific_weights, dict):
                hab_overrides = planet_specific_weights.get("habitability")
                if isinstance(hab_overrides, dict):
                    weights["habitability"].update(hab_overrides)
                phi_overrides = planet_specific_weights.get("phi")
                if isinstance(phi_overrides, dict):
                    weights["phi"].update(phi_overrides)
                logger.info(f"Using individual weights for {normalized_planet_name}: {planet_specific_weights}")

        processed_result = process_planet_data(
            normalized_planet_name,
            combined_data,
            weights
        )

        if processed_result:
            planet_data = processed_result.get("planet_data_dict", {})
            scores = processed_result.get("scores_for_report", {})

            logger.info(f"API reference_values - Scores for {normalized_planet_name}: {scores}")

            esi_data_api = scores.get("ESI")
            if isinstance(esi_data_api, tuple):
                esi_val_api = esi_data_api[0]
            elif isinstance(esi_data_api, (float, int)):
                esi_val_api = esi_data_api
            else:
                esi_val_api = None

            phi_data_api = scores.get("PHI")
            if isinstance(phi_data_api, tuple):
                phi_val_api = phi_data_api[0]
            elif isinstance(phi_data_api, (float, int)):
                phi_val_api = phi_data_api
            else:
                phi_val_api = None

            reference_planet = {
                "name": planet_data.get("pl_name", normalized_planet_name),
                "esi": esi_val_api,
                "phi": phi_val_api,
                "classification": planet_data.get("classification", "Unknown")
            }

            reference_planets.append(reference_planet)

    return jsonify({"planets": reference_planets})


@routes_bp.route("/results", endpoint="results")
def results():
    """Generates and displays the analysis results for selected planets.

    Retrieves planet names, parameter overrides, and weight configurations
    from the session. For each planet, it fetches data, applies overrides,
    processes it (calculating scores, generating plots), and creates an
    individual HTML report.
    It also generates a summary report and a combined report for all processed planets.
    Reports and charts are saved to a timestamped session directory.

    Returns:
        werkzeug.wrappers.response.Response: Renders the results.html template
                                             with links to the generated reports.
                                             Redirects to index if no planets are in session.
    """
    logger = current_app.logger
    planet_names_list = session.get("planet_names_list", [])
    parameter_overrides_input = session.get("parameter_overrides_input", "")

    logger.info(f"Results: Full session content: {dict(session)}")

    default_habitability_weights = dict(
        current_app.config.get("DEFAULT_HABITABILITY_WEIGHTS", DEFAULT_HABITABILITY_WEIGHTS)
    )
    default_phi_weights = dict(
        current_app.config.get("DEFAULT_PHI_WEIGHTS", DEFAULT_PHI_WEIGHTS)
    )
    global_habitability_weights = get_effective_weights("habitability_weights", default_habitability_weights)
    global_phi_weights = get_effective_weights("phi_weights", default_phi_weights)

    use_individual_weights = session.get('use_individual_weights', False)
    individual_planet_weights_map = session.get('planet_weights', {})
    logger.info(f"Results: use_individual_weights={use_individual_weights}, individual_planet_weights_map={individual_planet_weights_map}")
    logger.info(f"Results: individual_planet_weights_map keys={list(individual_planet_weights_map.keys())}")

    if not planet_names_list:
        flash("No planets to process. Please perform a new search.", "warning")
        return redirect(url_for("routes.index"))

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_results_dir_name = f"lifesearch_results_{timestamp}"
    absolute_session_results_dir = os.path.join(current_app.config["RESULTS_DIR"], session_results_dir_name)

    if not os.path.exists(absolute_session_results_dir):
        os.makedirs(absolute_session_results_dir)

    absolute_charts_output_dir = os.path.join(absolute_session_results_dir, "charts")
    if not os.path.exists(absolute_charts_output_dir):
        os.makedirs(absolute_charts_output_dir)

    template_env = get_template_env()
    hwc_df = load_hwc_catalog(os.path.join(current_app.config["DATA_DIR"], "hwc.csv"))
    hz_gallery_df = load_hzgallery_catalog(os.path.join(current_app.config["DATA_DIR"], "table-hzgallery.csv"))

    all_planets_processed_data_for_summary = []
    report_links = []
    user_overrides = {}

    if parameter_overrides_input:
        try:
            user_overrides = parse_parameter_overrides(parameter_overrides_input)
        except Exception as e:
            logger.error(f"Error parsing parameter overrides: {e}", exc_info=True)
            flash(f"Error processing parameter overrides: {e}", "danger")

    for planet_name in planet_names_list:
        logger.info(f"Processing planet: {planet_name}")
        api_data = fetch_exoplanet_data_api(planet_name)

        if api_data is None:
            logger.warning(f"Could not fetch API data for {planet_name}. Skipping individual report.")
            flash(f"Could not retrieve API data for {planet_name}.", "warning")
            processed_result = {
                "planet_data_dict": {"pl_name": planet_name, "classification": "N/A - API Data Missing", "hostname": "N/A"},
                "scores_for_report": {}, "sephi_scores_for_report": {}, "hz_data_tuple": None, "star_info": {}
            }
            all_planets_processed_data_for_summary.append(processed_result)
            continue

        if "pl_name" not in api_data or pd.isna(api_data.get("pl_name")):
            api_data["pl_name"] = planet_name

        normalized_planet_name = normalize_name(api_data.get("pl_name", planet_name))
        logger.info(f"Normalized planet name: '{planet_name}' -> '{normalized_planet_name}'")
        combined_data = merge_data_sources(api_data, hwc_df, hz_gallery_df, normalized_planet_name)
        _sources = ["NASA Exoplanet Archive"]
        if combined_data.get("pl_esi_hwc") is not None:
            _sources.append("Habitable Worlds Catalog (HWC)")
        combined_data["data_sources_used"] = _sources
        combined_data["data_sources_text"] = "Data obtained from " + " and ".join(_sources) + "."

        # Editable-field overrides go on top of the merged catalog data, so
        # a supposed/edited value always wins and clearing a field is not
        # silently refilled by HWC/HZGallery.
        current_planet_overrides = (
            user_overrides.get(normalize_name(planet_name))
            or user_overrides.get(normalized_planet_name, {})
        )
        if current_planet_overrides:
            logger.info(f"Applying overrides for {planet_name}: {current_planet_overrides}")
            combined_data = apply_parameter_overrides(
                combined_data, current_planet_overrides)
            _sources = list(combined_data.get("data_sources_used") or _sources)
            if "user-supplied values" not in _sources:
                _sources.append("user-supplied values")
            combined_data["data_sources_used"] = _sources
            combined_data["data_sources_text"] = (
                "Data obtained from " + ", ".join(_sources[:-1])
                + " and " + _sources[-1] + ".")

        current_hab_weights = dict(global_habitability_weights)
        current_phi_weights = dict(global_phi_weights)
        if use_individual_weights:
            planet_specific_weights_entry = individual_planet_weights_map.get(normalized_planet_name)
            if planet_specific_weights_entry is None:
                for raw_name, override_values in individual_planet_weights_map.items():
                    if normalize_name(raw_name) == normalized_planet_name:
                        planet_specific_weights_entry = override_values
                        break
            if isinstance(planet_specific_weights_entry, dict):
                logger.info(f"Found individual weights for '{normalized_planet_name}': {planet_specific_weights_entry}")
                hab_overrides = planet_specific_weights_entry.get('habitability')
                if isinstance(hab_overrides, dict):
                    current_hab_weights.update(hab_overrides)
                phi_overrides = planet_specific_weights_entry.get('phi')
                if isinstance(phi_overrides, dict):
                    current_phi_weights.update(phi_overrides)
            else:
                logger.info(
                    f"No individual weights found for '{normalized_planet_name}' or use_individual_weights=False. Using global weights."
                )
        else:
            logger.info(f"No individual weights found for '{normalized_planet_name}' or use_individual_weights=False. Using global weights.")

        logger.info(f"Final habitability weights for '{normalized_planet_name}': {current_hab_weights}")
        logger.info(f"Final PHI weights for '{normalized_planet_name}': {current_phi_weights}")

        abi_config_map = session.get("astrobiology_config", {})
        abi_config = (abi_config_map.get(normalize_name(planet_name))
                      or abi_config_map.get(normalized_planet_name))
        processed_result = process_planet_data(
            normalized_planet_name,
            combined_data,
            {"habitability": current_hab_weights, "phi": current_phi_weights,
             "astrobiology": abi_config}
        )

        if not processed_result:
            logger.warning(f"Processing failed or returned no data for {planet_name}. Creating placeholder.")
            processed_result = {
                "planet_data_dict": {"pl_name": normalized_planet_name, "classification": "N/A - Processing Failed", "hostname": "N/A"},
                "scores_for_report": {}, "sephi_scores_for_report": {}, "hz_data_tuple": None, "star_info": {}
            }
            all_planets_processed_data_for_summary.append(processed_result)
            flash(f"Error processing data for {planet_name}. Check logs for details.", "warning")
            continue

        planet_data_dict = processed_result.get("planet_data_dict", {})
        scores_for_report = processed_result.get("scores_for_report", {})
        sephi_scores_for_report = processed_result.get("sephi_scores_for_report", {})
        hz_data_tuple = processed_result.get("hz_data_tuple")
        star_info = processed_result.get("star_info", {})

        plots = {}
        hz_plot_filename = plot_habitable_zone(
            planet_data_dict, star_info, hz_data_tuple,
            absolute_charts_output_dir, normalized_planet_name
        )
        if hz_plot_filename:
            plots["hz_plot"] = f"charts/{hz_plot_filename}"

        scores_plot_filename = plot_scores_comparison(
            scores_for_report, absolute_charts_output_dir, normalized_planet_name
        )
        if scores_plot_filename:
            plots["scores_plot"] = f"charts/{scores_plot_filename}"

        mass_radius_plot_filename = plot_mass_radius(
            planet_data_dict, absolute_charts_output_dir, normalized_planet_name
        )
        if mass_radius_plot_filename:
            plots["mass_radius_plot"] = f"charts/{mass_radius_plot_filename}"

        temp_insolation_plot_filename = plot_temperature_insolation(
            planet_data_dict, star_info, hz_data_tuple,
            absolute_charts_output_dir, normalized_planet_name
        )
        if temp_insolation_plot_filename:
            plots["temp_insolation_plot"] = (
                f"charts/{temp_insolation_plot_filename}")

        esi_histogram_plot_filename = plot_esi_histogram(
            planet_data_dict, scores_for_report,
            absolute_charts_output_dir, normalized_planet_name
        )
        if esi_histogram_plot_filename:
            plots["esi_histogram_plot"] = (
                f"charts/{esi_histogram_plot_filename}")

        try:
            report_path = generate_planet_report_html(
                planet_data_dict,
                scores_for_report,
                sephi_scores_for_report,
                plots,
                template_env,
                absolute_session_results_dir,
                normalized_planet_name,
                astrobiology=processed_result.get("astrobiology")
            )

            if report_path:
                report_filename = os.path.basename(report_path)
                report_links.append({
                    "name": planet_data_dict.get("pl_name", normalized_planet_name),
                    "url": url_for("routes.serve_generated_file", results_dir=session_results_dir_name, filename=report_filename),
                    "type": "individual"
                })
            else:
                flash(f"Failed to generate individual report for {planet_name}.", "warning")
        except Exception as e:
            logger.error(f"Error generating individual report for {planet_name}: {e}", exc_info=True)
            flash(f"Error generating individual report for {planet_name}: {e}", "warning")

        all_planets_processed_data_for_summary.append(processed_result)

    if all_planets_processed_data_for_summary:
        logger.info(f"Attempting to generate summary and combined reports for {len(all_planets_processed_data_for_summary)} processed planet entries.")

        try:
            summary_report_path = generate_summary_report_html(
                all_planets_processed_data_for_summary,
                template_env,
                absolute_session_results_dir
            )
            if summary_report_path:
                summary_filename = os.path.basename(summary_report_path)
                report_links.append({
                    "name": "Summary Report",
                    "url": url_for("routes.serve_generated_file", results_dir=session_results_dir_name, filename=summary_filename),
                    "type": "summary"
                })
                logger.info(f"Summary report generated: {summary_filename}")
            else:
                logger.warning("Failed to generate summary report.")
                flash("Failed to generate the summary report.", "warning")
        except Exception as e:
            logger.error(f"Error generating summary report: {e}", exc_info=True)
            flash(f"Error generating summary report: {e}", "warning")

        try:
            combined_report_path = generate_combined_report_html(
                all_planets_processed_data_for_summary,
                template_env,
                absolute_session_results_dir
            )
            if combined_report_path:
                combined_filename = os.path.basename(combined_report_path)
                report_links.append({
                    "name": "Combined Report",
                    "url": url_for("routes.serve_generated_file", results_dir=session_results_dir_name, filename=combined_filename),
                    "type": "combined"
                })
                logger.info(f"Combined report generated: {combined_filename}")
            else:
                logger.warning("Failed to generate combined report.")
                flash("Failed to generate the combined report.", "warning")
        except Exception as e:
            logger.error(f"Error generating combined report: {e}", exc_info=True)
            flash(f"Error generating combined report: {e}", "warning")
    else:
        logger.warning("No planet data was processed or all processing attempts failed. Skipping summary and combined reports.")
        flash("No data was processed for any of the planets, or all processing failed. Summary and combined reports could not be generated.", "warning")

    # Flush old generated reports, always keeping the run just created.
    cleanup_old_results(current_app.config["RESULTS_DIR"],
                        keep=absolute_session_results_dir)

    return render_template(
        "results.html",
        title="Exoplanet Analysis Results",
        report_links=report_links,
        planets_data=all_planets_processed_data_for_summary,
        session_dir=session_results_dir_name
    )


@routes_bp.route("/results_archive/<path:results_dir>/<path:filename>")
def serve_generated_file(results_dir, filename):
    """Serves generated report files and charts from the results archive.

    Ensures that files are served only from within the application's
    configured RESULTS_DIR to prevent directory traversal attacks.

    Args:
        results_dir (str): The specific timestamped subdirectory within RESULTS_DIR.
        filename (str): The name of the file to serve.

    Returns:
        werkzeug.wrappers.response.Response: The requested file or a 403 error
                                             if access is denied.
    """
    # Ensure the directory is always relative to RESULTS_DIR and secure
    directory = os.path.normpath(os.path.join(current_app.config["RESULTS_DIR"], results_dir))
    logger.info(f"Attempting to serve file: {filename} from directory: {directory}")

    # Security check: ensure the path is within RESULTS_DIR
    if not directory.startswith(os.path.normpath(current_app.config["RESULTS_DIR"])):
        logger.error(f"Attempt to access file outside of RESULTS_DIR: {directory} (filename: {filename})")
        return "Access denied", 403

    return send_from_directory(directory, filename)


@routes_bp.route('/api/planets/autocomplete')
def planets_autocomplete():
    """API endpoint for planet name autocompletion.

    Searches the local HWC (Habitable Worlds Catalog) CSV file for planet names
    matching the provided 'term' query parameter.

    Query Args:
        term (str): The search term for planet names (minimum 2 characters).

    Returns:
        flask.Response: JSON list of suggestions (up to 20) in the format
                        `[{'value': 'PlanetName'}]`. Returns an empty list
                        if the term is too short or no matches are found.
                        Returns an error JSON on file issues.
    """
    term = request.args.get('term', '').strip().lower()

    if not term or len(term) < 2:
        return jsonify([])

    try:
        hwc_file_path = os.path.join(current_app.config["DATA_DIR"], "hwc.csv")
        hwc_df = load_hwc_catalog(hwc_file_path)

        suggestions = []
        #  Use 'P_NAME' instead 'pl_name'
        if 'P_NAME' in hwc_df.columns:
            #  Filter and select column 'P_NAME'
            # Literal search: planet names contain regex characters
            # (PSR B1257+12, BD+20 594) that must not act as a pattern.
            mask = hwc_df['P_NAME'].astype(str).str.lower().str.contains(term, na=False, regex=False)
            matched_names = hwc_df.loc[mask, 'P_NAME'].unique()

            suggestions = [{'value': name} for name in matched_names]
        else:
            #  Updated log message
            current_app.logger.warning("Column 'P_NAME' not found in HWC DataFrame for autocomplete.")

        return jsonify(suggestions[:20])

    except FileNotFoundError:
        current_app.logger.error(f"HWC catalog file not found at {hwc_file_path} for autocomplete.")
        return jsonify({"error": "Local HWC catalog (hwc.csv) not found"}), 500
    except Exception as e:
        current_app.logger.error(f"Error processing HWC for autocomplete: {e}", exc_info=True)
        return jsonify({"error": "Could not fetch suggestions from local HWC catalog"}), 500


@routes_bp.route('/api/planets/parameters', methods=['POST'])
def get_planet_parameters():
    """API endpoint to fetch raw parameters for a list of planet names.

    Accepts a JSON POST request with a list of 'planet_names'. For each name,
    it fetches data from an external API (e.g., NASA Exoplanet Archive).
    NaN values in the fetched data are replaced with None.

    JSON Request Body:
        {"planet_names": ["Planet1", "Planet2"]}

    Returns:
        flask.Response: JSON response containing a list of 'planets', where each
                        item is a dictionary of parameters for that planet,
                        or an error status if data couldn't be fetched.
    """
    data = request.json
    planet_names = data.get('planet_names', [])

    if not planet_names:
        return jsonify({'error': 'No planet names provided'}), 400

    planets_data_raw = []  # renamed to indicate raw data before cleaning
    hwc_df = load_hwc_catalog(os.path.join(current_app.config["DATA_DIR"], "hwc.csv"))
    hz_gallery_df = load_hzgallery_catalog(os.path.join(current_app.config["DATA_DIR"], "table-hzgallery.csv"))

    for planet_name in planet_names:
        try:
            api_data = fetch_exoplanet_data_api(planet_name)

            if api_data is None:
                planets_data_raw.append({
                    'pl_name': planet_name,
                    'status': 'not_found',
                    'message': 'Planet data not found'
                })
                continue

            if isinstance(api_data, pd.Series):
                api_data = api_data.to_dict()

            # Astrobiology tab preview, from the same merged data the
            # reports will use (estimates labelled as estimates).
            _norm, _combined = prepare_planet_dataset(
                planet_name, dict(api_data), hwc_df, hz_gallery_df, logger)
            if _combined:
                api_data["astrobiology"] = calculate_abi(_combined)

            planets_data_raw.append(api_data)

        except Exception as e:
            logger.error(f"Error fetching data for planet {planet_name}: {e}", exc_info=True)
            planets_data_raw.append({
                'pl_name': planet_name,
                'status': 'error',
                'message': str(e)
            })

    # >>> CALL TO CLEANING FUNCTION <<<
    planets_data_cleaned = replace_nan_with_none(planets_data_raw)

    return jsonify({'planets': planets_data_cleaned})  # Use cleaned data


@routes_bp.route('/api/clear-session', methods=['POST'])
def clear_session():
    """API endpoint to clear specific items from the user's session.

    Specifically removes 'parameter_overrides_input', 'planet_weights',
    and 'use_individual_weights' from the session.

    Returns:
        flask.Response: JSON response indicating the status of the operation.
    """
    logger.info(f"Clear-session called: Before clear, session content: {dict(session)}")
    session.pop("parameter_overrides_input", None)
    session.pop("planet_weights", None)
    session.pop("use_individual_weights", None)
    logger.info(f"Clear-session: After clear, session content: {dict(session)}")
    return jsonify({"status": "partial session cleared"})


@routes_bp.route('/api/save-planet-weights', methods=['POST'])
def save_planet_weights():
    """API endpoint to save planet-specific or global weight configurations to the session.

    Accepts a JSON POST request with `use_individual_weights` (bool) and
    `planet_weights` (dict). Planet names in `planet_weights` are normalized.
    Updates the session with these settings.

    JSON Request Body:
        {
            "use_individual_weights": true,
            "planet_weights": {
                "Planet1": {"habitability": {...}, "phi": {...}},
                ...
            }
        }

    Returns:
        flask.Response: JSON response indicating the status of the operation.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'status': 'error', 'message': 'JSON object expected'}), 400
    use_individual_weights = bool(data.get('use_individual_weights', False))
    planet_weights = data.get('planet_weights', {})
    if not isinstance(planet_weights, dict):
        return jsonify({'status': 'error', 'message': 'planet_weights must be an object'}), 400

    logger.info(f"API save-planet-weights - Raw input: {data}")

    if not use_individual_weights:
        session.pop('planet_weights', None)
        session['use_individual_weights'] = False
        session.modified = True
        return jsonify({'status': 'success', 'saved_weights': {}})

    # Sliders show the effective weights (saved individual, else global).
    # Persist exactly what was shown, dropping only entries equal to the
    # global weight they would merge over anyway. Filtering against the
    # old "initial" similarity values made untouched sliders silently
    # revert to the defaults in the reports.
    global_hab = get_effective_weights(
        "habitability_weights",
        dict(current_app.config.get("DEFAULT_HABITABILITY_WEIGHTS", DEFAULT_HABITABILITY_WEIGHTS)))
    global_phi = get_effective_weights(
        "phi_weights",
        dict(current_app.config.get("DEFAULT_PHI_WEIGHTS", DEFAULT_PHI_WEIGHTS)))

    def _sanitize(raw, defaults, global_weights, max_value):
        clean = {}
        if not isinstance(raw, dict):
            return clean
        for key, value in raw.items():
            if key not in defaults or isinstance(value, bool):
                continue
            try:
                number = float(str(value).replace(",", "."))
            except (TypeError, ValueError):
                continue  # empty/invalid field: ignore, do not crash
            if not math.isfinite(number):
                continue
            number = max(0.0, min(number, max_value))
            if not math.isclose(number, global_weights.get(key, defaults[key]),
                                 rel_tol=1e-9, abs_tol=1e-12):
                clean[key] = number
        return clean

    existing_weights = session.get('planet_weights', {})
    if not isinstance(existing_weights, dict):
        existing_weights = {}
    for planet_name, weights in planet_weights.items():
        normalized_name = normalize_name(planet_name)
        if not isinstance(weights, dict):
            continue
        entry = {}
        hab = _sanitize(weights.get('habitability'), DEFAULT_HABITABILITY_WEIGHTS, global_hab, 1.0)
        phi = _sanitize(weights.get('phi'), DEFAULT_PHI_WEIGHTS, global_phi, 0.25)
        if hab:
            entry['habitability'] = hab
        if phi:
            entry['phi'] = phi
        if entry:
            existing_weights[normalized_name] = entry
        else:
            # Resetting one planet to the global weights clears only that
            # planet, not every other planet's saved weights.
            existing_weights.pop(normalized_name, None)

    session['planet_weights'] = existing_weights
    session['use_individual_weights'] = bool(existing_weights)
    session.modified = True
    logger.info(f"API save-planet-weights - Saved to session: planet_weights={existing_weights}")
    return jsonify({'status': 'success', 'saved_weights': existing_weights})


@routes_bp.route('/api/debug-session', methods=['GET'])
def debug_session():
    """API endpoint for debugging session content.

    Returns a JSON representation of selected session variables, useful for
    development and troubleshooting.

    Returns:
        flask.Response: JSON object with 'planet_names_list', 'use_individual_weights',
                        and 'planet_weights' from the session.
    """
    logger.info(f"Debugging session: planet_names_list={session.get('planet_names_list')}, use_individual_weights={session.get('use_individual_weights')}, planet_weights={session.get('planet_weights')}")
    return jsonify({
        'planet_names_list': session.get('planet_names_list'),
        'use_individual_weights': session.get('use_individual_weights'),
        'planet_weights': session.get('planet_weights')
    })


@routes_bp.app_errorhandler(404)
def page_not_found(e):
    return render_template("error.html", error_code=404, error_message="Page not found."), 404


@routes_bp.app_errorhandler(500)
def internal_server_error(e):
    logger.error(f"Internal server error: {e}", exc_info=True)
    return render_template("error.html", error_code=500, error_message="An internal server error occurred."), 500


@routes_bp.route('/api/save-planets-to-session', methods=['POST'])
def save_planets_to_session():
    """API endpoint to save a list of planet names to the session.

    Accepts a JSON POST request containing a list of 'planet_names'.
    This is typically used by the frontend to update the session when
    planets are added or removed in the UI, for example, on the 'configure' page.

    JSON Request Body:
        {"planet_names": ["Planet1", "Planet2", ...]}

    Returns:
        flask.Response: JSON response indicating 'saved' status or 'no_planets'
                        with a 400 error if the list is empty.
    """
    data = request.get_json()
    planet_names = data.get("planet_names", [])
    if planet_names:
        session["planet_names_list"] = planet_names
        current_app.logger.info(f"Saved planet_names_list to session: {planet_names}")
        return jsonify({"status": "saved"})
    return jsonify({"status": "no_planets"}), 400
