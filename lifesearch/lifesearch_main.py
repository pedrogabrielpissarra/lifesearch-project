import pandas as pd
import logging
import math

logger = logging.getLogger(__name__)

# Shown instead of a misleading 0% when a score cannot be calculated
# because the underlying data is missing (not because the planet scored 0).
INSUFFICIENT_DATA_TEXT = "Not enough data to calculate"

from lifesearch.astrobiology import calculate_abi


def _finite_float(value):
    """Finite float for a physical quantity, else None.

    Catalogs encode missing data as None/NaN, and bizarre entries can
    carry zero, negative or infinite mass/radius/temperature.  Those are
    not measurements and must become "not enough data", not a score.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


# --- Helper Functions ---
def get_color_for_percentage(value, high_is_good=True):
    """Determines a hex color code based on a percentage value.

    Args:
        value (float or None): The percentage value (0-100).
        high_is_good (bool): True if higher values are better, False if lower values are better.

    Returns:
        str: Hex color code string. Grey for N/A or invalid values.
    """
    value = _finite_float(value)
    if value is None:
        return "#757575"  # Grey for N/A

    if high_is_good:
        if value >= 80:
            return "#4CAF50"  # Green
        elif value >= 60:
            return "#8BC34A"  # Light Green
        elif value >= 40:
            return "#FFC107"  # Amber
        elif value >= 20:
            return "#FF9800"  # Orange
        else:
            return "#F44336"  # Red
    else:  # Low is good
        if value <= 10:
            return "#4CAF50"
        elif value <= 25:
            return "#8BC34A"
        elif value <= 50:
            return "#FFC107"
        elif value <= 75:
            return "#FF9800"
        else:
            return "#F44336"


def format_value(value, precision=2, default_na="N/A"):
    """Helper to format numerical values or return N/A."""
    number = _finite_float(value)
    if number is None:
        if value is not None and not (isinstance(value, float) and value != value):
            logger.debug(f"format_value: Could not convert {value} to float.")
        return default_na
    return f"{number:.{precision}f}"


def calculate_travel_times(distance_ly):
    """Calculates estimated travel times to a celestial body at various speeds.

    Args:
        distance_ly (float or None): The distance to the celestial body in light-years.

    Returns:
        dict: A dictionary containing travel time scenarios and their estimated durations.
              Returns "N/A" for times if distance is invalid.
    """
    logger.debug(f"Calculating travel times for distance: {distance_ly} ly")
    travel_info = {
        "scenario_1_label": "Current tech (~0.0057% c)", "scenario_1_time": "N/A",
        "scenario_2_label": "20% speed of light", "scenario_2_time": "N/A",
        "scenario_3_label": "Near light speed (0.9999c)", "scenario_3_time": "N/A"
    }
    distance_ly = _finite_float(distance_ly)
    if distance_ly is None or distance_ly <= 0:
        logger.debug("Travel times: Distance is N/A or invalid.")
        return travel_info

    speeds = {
        "Current tech (~0.0057% c)": 0.000057,
        "20% speed of light": 0.20,
        "Near light speed (0.9999c)": 0.9999
    }
    i = 1
    for label, v_c in speeds.items():
        if v_c > 0:
            time_years = distance_ly / v_c
            travel_info[f"scenario_{i}_time"] = f"{time_years:.1f} years"
            logger.debug(f"Travel time for {label}: {travel_info[f'scenario_{i}_time']}")
        i += 1
    return travel_info


def classify_planet(mass_earth, radius_earth, temp_k):
    """Classifies a planet based on its mass, radius, and temperature.

    Estimates mass from radius if mass is missing, using simplified power laws.
    Assigns a mass class (e.g., Terran, Jovian) and a temperature class
    (e.g., Mesoplanet, Psychroplanet).

    Args:
        mass_earth (float or None): Planet's mass in Earth masses.
        radius_earth (float or None): Planet's radius in Earth radii.
        temp_k (float or None): Planet's equilibrium temperature in Kelvin.

    Returns:
        str: A string combining the mass class and temperature class.
    """
    # Edited/supposed values may arrive as strings; never crash on them.
    _coerce = _finite_float
    mass_earth = _coerce(mass_earth)
    radius_earth = _coerce(radius_earth)
    temp_k = _coerce(temp_k)
    logger.debug(f"Classifying planet with Mass: {mass_earth}, Radius: {radius_earth}, Temp: {temp_k}")
    # Estimate mass from radius if mass is missing (simplified)
    if pd.isna(mass_earth) and pd.notna(radius_earth) and radius_earth > 0:
        if radius_earth < 1.5:  # Rocky
            mass_earth = (radius_earth / 1.0)**(1 / 0.3)  # Simplified from R ~ M^0.3
            logger.debug(f"Estimated mass for rocky planet: {mass_earth}")
        else:  # Gaseous
            mass_earth = (radius_earth / 1.0)**(1 / 0.5)  # Simplified from R ~ M^0.5
            logger.debug(f"Estimated mass for gaseous planet: {mass_earth}")

    if pd.isna(mass_earth) or mass_earth <= 0:
        mass_class = "Unknown Mass Class"
    elif mass_earth < 0.00001: mass_class = "Asteroidan"
    elif mass_earth < 0.1: mass_class = "Mercurian"
    elif mass_earth < 0.5: mass_class = "Subterran"
    elif mass_earth < 2: mass_class = "Terran"
    elif mass_earth < 10: mass_class = "Superterran"
    elif mass_earth < 50: mass_class = "Neptunian"
    else: mass_class = "Jovian"  # includes extreme/super-Jovian masses
    logger.debug(f"Mass class: {mass_class}")

    if pd.isna(temp_k) or temp_k < 0:
        temp_class = "Unknown Temperature Class"
    elif temp_k < 170: temp_class = "Hypopsychroplanet (Very Cold)"
    elif temp_k < 220: temp_class = "Psychroplanet (Cold)"
    elif temp_k < 273: temp_class = "Mesoplanet (Temperate 1)"
    elif temp_k < 323: temp_class = "Mesoplanet (Temperate 2 - Optimal for Earth Life)"
    elif temp_k < 373: temp_class = "Thermoplanet (Warm)"  # pragma: no cover
    else: temp_class = "Hyperthermoplanet (Hot)"  # pragma: no cover
    logger.debug(f"Temperature class: {temp_class}")

    final_classification = f"{mass_class} | {temp_class}"
    logger.debug(f"Final classification: {final_classification}")
    return final_classification


# --- SEPHI Calculation  ---
def calculate_sephi(*args, **kwargs):
    """SEPHI with a numerical guard: extreme (but finite) inputs from
    bizarre catalog entries must yield "not enough data", not crash the
    report with OverflowError/ZeroDivisionError."""
    try:
        return _calculate_sephi_impl(*args, **kwargs)
    except (OverflowError, ZeroDivisionError, ValueError) as exc:
        logger.warning("SEPHI calculation skipped due to numerical error: %s", exc)
        return None, None, None, None, None


def _calculate_sephi_impl(planet_mass, planet_radius, orbital_period, stellar_mass, stellar_radius, stellar_teff, system_age, planet_density_val, planet_name_for_log):
    """Calculates the Standard Exoplanet Habitability Index (SEPHI) and its components.

    SEPHI is based on four components (L1-L4) representing factors like
    surface conditions, escape velocity, habitable zone position, and potential
    for a magnetic field.

    Args:
        planet_mass (float or None): Planet mass in Earth masses.
        planet_radius (float or None): Planet radius in Earth radii.
        orbital_period (float or None): Planet orbital period in days.
        stellar_mass (float or None): Host star mass in Solar masses.
        stellar_radius (float or None): Host star radius in Solar radii.
        stellar_teff (float or None): Host star effective temperature in Kelvin.
        system_age (float or None): System age in Gyr.
        planet_density_val (float or None): Planet density in g/cm^3.
        planet_name_for_log (str): Name of the planet for logging purposes.

    Returns:
        tuple: (SEPHI_score, L1, L2, L3, L4) all as percentages, or
               (None, None, None, None, None) if core parameters are missing/invalid.
    """
    logger.debug(f"Calculating SEPHI for {planet_name_for_log} with inputs: pm={planet_mass}, pr={planet_radius}, po={orbital_period}, sm={stellar_mass}, sr={stellar_radius}, st={stellar_teff}, sa={system_age}, pdens={planet_density_val}")
    params_to_check = [planet_mass, planet_radius, orbital_period, stellar_mass, stellar_radius, stellar_teff, system_age]
    param_names = ["pl_masse", "pl_rade", "pl_orbper", "st_mass", "st_rad", "st_teff", "st_age"]
    converted_params = {name: _finite_float(p_val)
                        for name, p_val in zip(param_names, params_to_check)}

    pm, pr, po, sm, sr, st, sa = (converted_params["pl_masse"], converted_params["pl_rade"], converted_params["pl_orbper"],
                                  converted_params["st_mass"], converted_params["st_rad"], converted_params["st_teff"], converted_params["st_age"])
    pdens = _finite_float(planet_density_val)
    if pdens is not None and pdens <= 0:
        pdens = None
    logger.debug(f"SEPHI Converted Params: pm={pm}, pr={pr}, po={po}, sm={sm}, sr={sr}, st={st}, sa={sa}, pdens={pdens}")

    if any(p is None for p in [pm, pr, po, sm, sr, st, sa]):
        logger.warning(f"SEPHI calculation skipped for {planet_name_for_log} due to missing core parameters after conversion.")
        return None, None, None, None, None
    # Check for non-positive after ensuring not None
    non_positive_check = [p for p in [pm, pr, po, sm, sr, st, sa] if p is not None and p <= 0]
    if non_positive_check:
        logger.warning(f"SEPHI calculation skipped for {planet_name_for_log} due to non-positive core parameters: {non_positive_check}")
        return None, None, None, None, None

    mu_1_mp = pm ** 0.27
    mu_2_mp = pm ** 0.5
    sigma_1_mp = (mu_2_mp - mu_1_mp) / 3 if (mu_2_mp - mu_1_mp) != 0 else 0.1
    if sigma_1_mp == 0: sigma_1_mp = 0.1  # Avoid division by zero
    if pr <= mu_1_mp: L1 = 1.0
    elif mu_1_mp < pr < mu_2_mp: L1 = math.exp(-0.5 * ((pr - mu_1_mp) / sigma_1_mp) ** 2)
    else: L1 = 0.0  # pragma: no cover

    earth_mass_ref, earth_radius_ref = 1.0, 1.0  # Earth units
    earth_g = earth_mass_ref / (earth_radius_ref ** 2)
    earth_v_e = math.sqrt(earth_g * earth_radius_ref)
    planet_g = pm / (pr ** 2)
    v_e = math.sqrt(planet_g * pr)
    v_e_relative = v_e / earth_v_e if earth_v_e > 0 else 0
    sigma_21, sigma_22 = (1.0 - 0.0) / 3, (8.66 - 1.0) / 3  # Assuming sigma can"t be zero
    if sigma_21 == 0: sigma_21 = 0.1
    if sigma_22 == 0: sigma_22 = 0.1
    if v_e_relative < 1.0: L2 = math.exp(-0.5 * ((v_e_relative - 1.0) / sigma_21) ** 2)
    else: L2 = math.exp(-0.5 * ((v_e_relative - 1.0) / sigma_22) ** 2)

    solar_teff_ref = 5778  # K
    stellar_luminosity = (sr ** 2) * ((st / solar_teff_ref) ** 4)  # L_star / L_sun
    G_const, solar_mass_kg_ref = 6.67430e-11, 1.989e30
    stellar_mass_kg = sm * solar_mass_kg_ref
    orbital_period_seconds = po * 86400
    a_meters = ((G_const * stellar_mass_kg * (orbital_period_seconds ** 2)) / (4 * math.pi ** 2)) ** (1 / 3)
    au_per_meter_val = 6.68459e-12
    semi_major_axis = a_meters * au_per_meter_val  # in AU
    t_eff_diff = st - 5780
    s_eff_sun_rv, a_rv, b_rv, c_rv, d_rv = 1.766, 1.335e-4, 3.151e-9, -3.348e-12, 5.733e-16
    s_eff_rv = s_eff_sun_rv + a_rv * t_eff_diff + b_rv * (t_eff_diff ** 2) + c_rv * (t_eff_diff ** 3) + d_rv * (t_eff_diff ** 4)
    d1 = math.sqrt(stellar_luminosity / s_eff_rv) * 0.68 if s_eff_rv > 0 else 0
    s_eff_sun_rg, a_rg, b_rg, c_rg, d_rg = 1.038, 1.246e-4, 2.874e-9, -3.06e-12, 5.279e-16
    s_eff_rg = s_eff_sun_rg + a_rg * t_eff_diff + b_rg * (t_eff_diff ** 2) + c_rg * (t_eff_diff ** 3) + d_rg * (t_eff_diff ** 4)
    d2_hz = math.sqrt(stellar_luminosity / s_eff_rg) if s_eff_rg > 0 else 0
    s_eff_sun_mg, a_mg, b_mg, c_mg, d_mg = 0.3438, 5.894e-5, 1.628e-9, -1.698e-12, 2.92e-16
    s_eff_mg = s_eff_sun_mg + a_mg * t_eff_diff + b_mg * (t_eff_diff ** 2) + c_mg * (t_eff_diff ** 3) + d_mg * (t_eff_diff ** 4)
    d3_hz = math.sqrt(stellar_luminosity / s_eff_mg) if s_eff_mg > 0 else 0
    s_eff_sun_em, a_em, b_em, c_em, d_em = 0.3179, 5.451e-5, 1.526e-9, -1.598e-12, 2.747e-16
    s_eff_em = s_eff_sun_em + a_em * t_eff_diff + b_em * (t_eff_diff ** 2) + c_em * (t_eff_diff ** 3) + d_em * (t_eff_diff ** 4)
    d4 = math.sqrt(stellar_luminosity / s_eff_em) * 1.35 if s_eff_em > 0 else 0
    mu_31, sigma_31 = d2_hz, (d2_hz - d1) / 3 if (d2_hz - d1) != 0 else 0.1
    mu_32, sigma_32 = d3_hz, (d4 - d3_hz) / 3 if (d4 - d3_hz) != 0 else 0.1
    if sigma_31 == 0: sigma_31 = 0.1
    if sigma_32 == 0: sigma_32 = 0.1
    if d2_hz <= semi_major_axis <= d3_hz: L3 = 1.0
    elif semi_major_axis < d2_hz: L3 = 0.0 if semi_major_axis < d1 else math.exp(-0.5 * ((semi_major_axis - mu_31) / sigma_31) ** 2)
    else: L3 = 0.0 if semi_major_axis > d4 else math.exp(-0.5 * ((semi_major_axis - mu_32) / sigma_32) ** 2)

    earth_density_ref = 5.51  # g/cm^3
    planet_density_actual = pdens if pdens is not None else (earth_density_ref * (pm / (pr ** 3)) if pr > 0 and pm is not None else earth_density_ref)
    t_gyr_norm = sa / 10.0 if sa is not None else 0.5  # Assuming 0.5 if age is unknown
    a_lock = (sm ** (1 / 3)) * ((planet_density_actual / earth_density_ref) ** (-1 / 3)) * (t_gyr_norm ** (1 / 6)) * 0.06 if earth_density_ref > 0 else 0
    is_tidally_locked = semi_major_axis <= a_lock
    beta_1_val = pr
    if L1 > 0.5:
        rho_0n, r_0n, F_n = 1.0, beta_1_val, beta_1_val
        alpha_val = 0.05 if is_tidally_locked else 1.0
    else:
        if pr <= 5.0: rho_0n, r_0n, F_n = 0.45, 1.8 * beta_1_val, 4 * beta_1_val
        elif pr <= 15.0: rho_0n, r_0n, F_n = 0.18, 4.8 * beta_1_val, 20 * beta_1_val
        else: rho_0n, r_0n, F_n = 0.16, 16 * beta_1_val, 100 * beta_1_val  # pragma: no cover
        alpha_val = 1.0
    M_n_val = alpha_val * (rho_0n ** 0.5) * (r_0n ** (10 / 3)) * (F_n ** (1 / 3))
    mu_4, sigma_4 = 1.0, (1.0 - 0.0) / 3
    if sigma_4 == 0: sigma_4 = 0.1
    L4 = 1.0 if M_n_val >= 1.0 else math.exp(-0.5 * ((M_n_val - mu_4) / sigma_4) ** 2)

    sephi_val = (L1 * L2 * L3 * L4) ** (1 / 4) if L1 * L2 * L3 * L4 > 0 else 0.0
    if not all(math.isfinite(v) for v in (sephi_val, L1, L2, L3, L4)):
        logger.warning(f"SEPHI calculation skipped for {planet_name_for_log} due to non-finite result.")
        return None, None, None, None, None
    logger.info(f"SEPHI for {planet_name_for_log}: {sephi_val * 100:.2f} (L1:{L1 * 100:.1f}, L2:{L2 * 100:.1f}, L3:{L3 * 100:.1f}, L4:{L4 * 100:.1f})")
    return sephi_val * 100, L1 * 100, L2 * 100, L3 * 100, L4 * 100


# --- Core Calculation Functions ---
def calculate_esi_score(planet_data, weights):
    """Calculates the Earth Similarity Index (ESI) for a planet.

    The ESI measures similarity to Earth based on radius, density, and
    equilibrium temperature, weighted by the provided weights.

    Args:
        planet_data (dict): Dictionary containing planet parameters like
                            'pl_rade', 'pl_dens', 'pl_eqt'.
        weights (dict): Dictionary of weights for 'Size', 'Density',
                        and 'Habitable Zone' (temperature).

    Returns:
        tuple: (float ESI_score (0-100), str color_code_for_ESI).
               Returns 0.0 if no valid components are found.
    """
    logger.debug(f"Calculating ESI for planet: {planet_data.get('pl_name', 'Unknown')}")
    earth_params = {"pl_rade": 1.0, "pl_dens": 5.51, "pl_eqt": 255.0}
    def _weight(key):
        # An invalid stored weight (null from an empty UI field, text,
        # NaN) must not crash the calculation; fall back to 1.0.
        value = (weights or {}).get(key, 1.0)
        if isinstance(value, bool):
            return 1.0
        try:
            value = float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            return 1.0
        return value if math.isfinite(value) else 1.0

    esi_factors_map = {
        "pl_rade": _weight("Size"),
        "pl_dens": _weight("Density"),
        "pl_eqt": _weight("Habitable Zone")
    }
    esi_components = []
    num_params = 0
    MAX_WEIGHT = 1.0  # Denfine max weight to normalize

    for param_key, weight_val in esi_factors_map.items():
        planet_val = planet_data.get(param_key)
        earth_val = earth_params.get(param_key)

        planet_val_fl = _finite_float(planet_val)
        if planet_val_fl is not None and planet_val_fl > 0:
            try:
                earth_val_fl = float(earth_val)

                # Calculate similarity component
                if (planet_val_fl + earth_val_fl) == 0:
                    similarity_component = 0.0
                else:
                    similarity_component = 1.0 - abs((planet_val_fl - earth_val_fl) / (planet_val_fl + earth_val_fl))
                if similarity_component < 0:
                    similarity_component = 0.0

                # Apply weight and normalize, direct multiplication by weight
                scaled_component = similarity_component * (weight_val / MAX_WEIGHT)  # using MAX_WEIGHT

                esi_components.append(scaled_component)
                num_params += 1
                logger.debug(f"ESI scaled component for {param_key}: {scaled_component}, Similarity: {similarity_component}")
            except (ValueError, TypeError) as e:
                logger.warning(f"Could not convert ESI param {param_key} values to float: {planet_val}, {earth_val}. Error: {e}")

    if not esi_components or num_params == 0:
        logger.warning("No valid ESI components found.")
        return None, get_color_for_percentage(None)

    # Calculate final ESI as the average of components
    final_esi = (sum(esi_components) / num_params) * 100
    final_esi = max(0.0, min(final_esi, 100.0))

    return round(final_esi, 2), get_color_for_percentage(final_esi)


def calculate_sph_score(planet_data, weights):
    """Calculates the Standard Primary Habitability (SPH) score for a planet.

    The SPH is primarily based on the planet's equilibrium temperature (pl_eqt)
    and its suitability for Earth-like life (water in liquid state).
    The 'weights' argument is present for consistency but not directly used
    in the current SPH calculation logic.

    Args:
        planet_data (dict): Dictionary containing planet parameters,
                            especially 'pl_eqt' (equilibrium temperature in K).
        weights (dict): (Currently unused by this function but kept for API consistency).

    Returns:
        tuple: (float SPH_score (0-100), str color_code_for_SPH).
               Returns 0.0 if temperature is N/A.
    """
    logger.debug(f"Calculating SPH for planet: {planet_data.get('pl_name', 'Unknown')}")
    temp_k = planet_data.get("pl_eqt")
    score = 0.0
    temp_k_fl = _finite_float(temp_k)
    if temp_k_fl is not None and temp_k_fl > 0:
        try:
            logger.debug(f"SPH temp_k_fl: {temp_k_fl}")
            if 273.15 <= temp_k_fl <= 323.15:
                mid_optimal = (273.15 + 323.15) / 2
                score = 70 + (1 - abs(temp_k_fl - mid_optimal) / (mid_optimal - 273.15)) * 30
            elif (250 <= temp_k_fl < 273.15) or (323.15 < temp_k_fl <= 373.15):
                score = 40
            else: score = 10
        except (ValueError, TypeError) as e:
            logger.warning(f"Could not convert SPH temp_k to float: {temp_k}. Error: {e}")
            return None, get_color_for_percentage(None)
    else:
        logger.debug("SPH temp_k is N/A.")
        return None, get_color_for_percentage(None)
    final_sph = max(0, min(score, 100))
    logger.info(f"Final SPH for {planet_data.get('pl_name', 'Unknown')}: {final_sph}")
    return round(final_sph, 2), get_color_for_percentage(final_sph)


def calculate_phi_score(planet_data, phi_weights):
    """Calculates a Planetary Habitability Index (PHI) score.

    PHI is based on factors like "Solid Surface", "Stable Energy",
    "Life Compounds" (currently not auto-assessed), and "Stable Orbit".
    These factors are weighted according to phi_weights.

    Args:
        planet_data (dict): Dictionary containing planet and star parameters
                            (e.g., 'classification', 'st_spectype', 'st_age', 'pl_orbeccen').
        phi_weights (dict): Dictionary of weights for PHI factors.

    Returns:
        tuple: (float PHI_score (0-100), str color_code_for_PHI).
               Returns 0.0 if total weight is zero.
    """
    logger.debug(f"Calculating PHI for planet: {planet_data.get('pl_name', 'Unknown')}")

    factors_present_scores = {
        "Solid Surface": 0.0,
        "Stable Energy": 0.0,
        "Life Compounds": 0.0,
        "Stable Orbit": 0.0
    }

    # Assess factors based on available data
    _classification_text = planet_data.get("classification", "")
    if not isinstance(_classification_text, str):
        _classification_text = ""
    if "Terran" in _classification_text or "Superterran" in _classification_text:
        factors_present_scores["Solid Surface"] = 0.8
        logger.debug("Solid Surface detected: score 0.8")

    st_spectype = planet_data.get("st_spectype", "")
    st_age = planet_data.get("st_age")
    if isinstance(st_spectype, str) and (st_spectype.startswith("G") or st_spectype.startswith("K")) and pd.notna(st_age):
        try:
            st_age_float = float(st_age.strip()) if isinstance(st_age, str) else float(st_age)
            if 1.0 < st_age_float < 8.0:
                factors_present_scores["Stable Energy"] = 0.7
                logger.debug("Stable Energy conditions met: score 0.7")
        except (ValueError, TypeError, AttributeError) as e:
            logger.warning(f"st_age could not be converted to float for Stable Energy: {st_age}. Error: {e}")

    pl_orbeccen = planet_data.get("pl_orbeccen")
    pl_orbeccen_float = _finite_float(pl_orbeccen)
    if pl_orbeccen_float is not None and pl_orbeccen_float >= 0:
        try:
            if pl_orbeccen_float < 0.2:
                factors_present_scores["Stable Orbit"] = 0.9
                logger.debug("Stable Orbit detected: score 0.9")
        except (ValueError, TypeError, AttributeError) as e:
            logger.warning(f"pl_orbeccen could not be converted to float for Stable Orbit: {pl_orbeccen}. Error: {e}")

    logger.debug(f"PHI factors_present_scores: {factors_present_scores}")

    total_weighted_score = 0.0
    total_weight_sum = 0.0

    for factor_name, weight_val in phi_weights.items():
        if isinstance(weight_val, bool):
            continue
        try:
            weight_float = float(str(weight_val).replace(",", "."))
        except (TypeError, ValueError):
            logger.warning(
                "PHI weight for '%s' is invalid (%s). Skipping this factor.",
                factor_name,
                weight_val,
            )
            continue

        if not math.isfinite(weight_float) or weight_float <= 0:
            continue

        factor_score = factors_present_scores.get(factor_name, 0.0)
        total_weighted_score += factor_score * weight_float
        total_weight_sum += weight_float

    # No assessable input at all (unknown classification, no star type/age,
    # no eccentricity) means "not enough data", not a genuine PHI of 0.
    _classification = _classification_text.strip()
    _mass_class = _classification.split("|")[0].strip().lower()
    _age_float = _finite_float(st_age)
    _assessable = (
        (_mass_class and _mass_class not in ("unknown", "unknown mass class", "n/a"))
        or (isinstance(st_spectype, str) and st_spectype.strip()
            and _age_float is not None and _age_float >= 0)
        or (pl_orbeccen_float is not None and pl_orbeccen_float >= 0)
    )
    # A PHI of exactly 0 is only justified when every assessable factor
    # was actually assessed and scored zero.  When some factors are simply
    # unknown (e.g. a Jovian pulsar planet with no spectral type, age or
    # eccentricity), 0.00% would be misleading: report insufficient data.
    _solid_assessable = bool(
        _mass_class and _mass_class not in ("unknown", "unknown mass class", "n/a"))
    _energy_assessable = bool(
        isinstance(st_spectype, str) and st_spectype.strip()
        and _age_float is not None and _age_float >= 0)
    _orbit_assessable = pl_orbeccen_float is not None and pl_orbeccen_float >= 0
    _all_assessable = (_solid_assessable and _energy_assessable
                       and _orbit_assessable)
    if total_weight_sum == 0 or not _assessable or (
            total_weighted_score == 0 and not _all_assessable):
        logger.warning("PHI cannot be calculated: insufficient data or zero weights.")
        return None, get_color_for_percentage(None)

    # Calculate final PHI score as weighted average
    final_phi = (total_weighted_score / total_weight_sum) * 100
    final_phi = max(0.0, min(final_phi, 100.0))

    logger.info(f"Final PHI for {planet_data.get('pl_name', 'Unknown')}: {final_phi}")

    return round(final_phi, 2), get_color_for_percentage(final_phi)


# --- Habiitability Score Calculation Function - Lifersearch Project ---
def calculate_detailed_habitability_scores(planet_data_dict, hz_data_tuple, weights_config):
    """Calculates a dictionary of detailed habitability scores for a planet.

    Scores cover aspects like Size, Density, Mass, Atmosphere Potential,
    Liquid Water Potential, Habitable Zone Position, Host Star Type,
    System Age, Star Metallicity, and Orbital Eccentricity.
    The 'weights_config' argument is present for consistency but not
    directly used for individual score calculations here.

    Args:
        planet_data_dict (dict): Dictionary of planet and stellar parameters.
        hz_data_tuple (tuple): Tuple containing habitable zone boundaries
                               (ohz_in, chz_in, chz_out, ohz_out, teqa) or None.
        weights_config (dict): (Currently unused by this function but kept for API consistency).

    Returns:
        dict: A dictionary where keys are score names (e.g., "Size") and
              values are tuples of (score_value, color_code).
    """
    logger.debug(f"Calculating detailed scores for: {planet_data_dict.get('pl_name', 'Unknown')}")
    scores = {}

    def to_float_or_none(val):
        return _finite_float(val)

    def positive_or_none(val):
        number = _finite_float(val)
        return number if number is not None and number > 0 else None

    radius = positive_or_none(planet_data_dict.get("pl_rade"))
    mass = positive_or_none(planet_data_dict.get("pl_masse"))
    density = positive_or_none(planet_data_dict.get("pl_dens"))
    temp_eq = positive_or_none(planet_data_dict.get("pl_eqt"))
    classification = planet_data_dict.get("classification", "Unknown")
    if not isinstance(classification, str):
        classification = "Unknown"
    # Exact mass class ("Terran | Mesoplanet..." -> "Terran"); substring checks
    # would wrongly match "Terran" inside "Superterran"/"Subterran".
    mass_class = str(classification).split("|")[0].strip()
    is_terran = mass_class == "Terran"
    is_superterran = mass_class == "Superterran"
    is_subterran = mass_class in ("Subterran", "Mini-Terran")
    orbit_dist_au = positive_or_none(planet_data_dict.get("pl_orbsmax"))
    st_lum_log = to_float_or_none(planet_data_dict.get("st_lum"))
    st_spectype = planet_data_dict.get("st_spectype", "")
    st_age_gyr = to_float_or_none(planet_data_dict.get("st_age"))
    if st_age_gyr is not None and st_age_gyr <= 0:
        st_age_gyr = None
    st_met_dex = to_float_or_none(planet_data_dict.get("st_met"))
    pl_orbeccen_val = to_float_or_none(planet_data_dict.get("pl_orbeccen"))
    if pl_orbeccen_val is not None and pl_orbeccen_val < 0:
        pl_orbeccen_val = None
    logger.debug(f"Detailed scores inputs: r={radius}, m={mass}, d={density}, T={temp_eq}, class={classification}, orb_dist={orbit_dist_au}, lum={st_lum_log}, spec={st_spectype}, age={st_age_gyr}, met={st_met_dex}, ecc={pl_orbeccen_val}")

    score_val = None
    if radius is not None:
        if is_terran and 0.8 <= radius <= 1.5: score_val = 100
        elif (is_subterran and 0.5 <= radius < 0.8) or \
             (is_terran and 1.5 < radius <= 2.0) or \
             (is_superterran and radius <= 2.5): score_val = 90
        elif (is_superterran and 2.5 < radius <= 4.5) or \
             ("Neptunian" in classification and radius <= 5.0): score_val = 70
        else: score_val = 30
    scores["Size"] = (score_val, get_color_for_percentage(score_val)); logger.debug(f"Size score: {scores['Size']}")

    score_val = None
    if density is not None:
        if is_terran and 4.5 <= density <= 6.5: score_val = 100
        elif (
            ((is_terran or is_superterran) and (3.0 <= density < 4.5))
            or ((is_terran or is_superterran) and (6.5 < density <= 8.0))
        ): score_val = 90
        elif ((is_subterran or is_superterran) and (density < 3.0 or density > 8.0)): score_val = 70
        else: score_val = 50
    scores["Density"] = (score_val, get_color_for_percentage(score_val)); logger.debug(f"Density score: {scores['Density']}")

    score_val = None
    if mass is not None:
        if is_terran and 0.8 <= mass <= 1.5: score_val = 100
        elif (is_subterran and 0.1 <= mass < 0.8) or \
             (is_terran and 1.5 < mass <= 2.0) or \
             (is_superterran and mass <= 5.0): score_val = 90
        elif (is_superterran and 5.0 < mass <= 10.0) or \
             ("Neptunian" in classification and mass <= 20.0): score_val = 70
        else: score_val = 30
    scores["Mass"] = (score_val, get_color_for_percentage(score_val)); logger.debug(f"Mass score: {scores['Mass']}")

    atm_score, water_score = None, None
    if temp_eq is not None:
        if 273.15 < temp_eq <= 373.15: atm_score, water_score = 90, 90
        elif (200 <= temp_eq <= 273.15) or (373.15 < temp_eq <= 450): atm_score, water_score = 50, 50
        else: atm_score, water_score = 20, 20
    scores["Atmosphere Potential"] = (atm_score, get_color_for_percentage(atm_score)); logger.debug(f"Atmosphere score: {scores['Atmosphere Potential']}")
    scores["Liquid Water Potential"] = (water_score, get_color_for_percentage(water_score)); logger.debug(f"Water score: {scores['Liquid Water Potential']}")

    hz_score = None
    if hz_data_tuple and len(hz_data_tuple) == 5 and orbit_dist_au is not None:
        ohz_in, chz_in, chz_out, ohz_out, _ = map(positive_or_none, hz_data_tuple)
        if all(v is not None for v in [ohz_in, chz_in, chz_out, ohz_out]):
            if chz_in <= orbit_dist_au <= chz_out: hz_score = 95
            elif ohz_in <= orbit_dist_au < chz_in or chz_out < orbit_dist_au <= ohz_out: hz_score = 65  # pragma: no cover
            else: hz_score = 20  # pragma: no cover
        else: hz_score = None
    elif st_lum_log is not None and orbit_dist_au is not None:
        lum_linear = 10**st_lum_log
        hz_in_calc = math.sqrt(lum_linear / 1.1)
        hz_out_calc = math.sqrt(lum_linear / 0.53)
        if hz_in_calc <= orbit_dist_au <= hz_out_calc: hz_score = 80
        else: hz_score = 25
    else: hz_score = None
    scores["Habitable Zone Position"] = (hz_score, get_color_for_percentage(hz_score)); logger.debug(f"HZ Position score: {scores['Habitable Zone Position']}")

    star_score = None
    if isinstance(st_spectype, str) and st_spectype:
        if st_spectype.startswith("G"): star_score = 95
        elif st_spectype.startswith("K"): star_score = 85
        elif st_spectype.startswith("F"): star_score = 70
        elif st_spectype.startswith("M"): star_score = 60
        else: star_score = 30
    scores["Host Star Type"] = (star_score, get_color_for_percentage(star_score)); logger.debug(f"Star Type score: {scores['Host Star Type']}")

    age_score = None
    if st_age_gyr is not None:
        if 1.0 <= st_age_gyr <= 8.0: age_score = 90
        elif 0.5 <= st_age_gyr < 1.0 or 8.0 < st_age_gyr <= 10.0: age_score = 60
        else: age_score = 30
    scores["System Age"] = (age_score, get_color_for_percentage(age_score)); logger.debug(f"System Age score: {scores['System Age']}")

    met_score = None
    if st_met_dex is not None:
        if -0.5 <= st_met_dex <= 0.5 : met_score = 90
        elif -1.0 <= st_met_dex < -0.5 or 0.5 < st_met_dex <= 1.0: met_score = 60
        else: met_score = 30
    scores["Star Metallicity"] = (met_score, get_color_for_percentage(met_score)); logger.debug(f"Metallicity score: {scores['Star Metallicity']}")

    ecc_score = None
    if pl_orbeccen_val is not None:
        if pl_orbeccen_val <= 0.1: ecc_score = 95
        elif pl_orbeccen_val <= 0.3: ecc_score = 70
        elif pl_orbeccen_val <= 0.5: ecc_score = 40
        else: ecc_score = 10
    scores["Orbital Eccentricity"] = (ecc_score, get_color_for_percentage(ecc_score))  # ecc_score already high=good (95 for e<=0.1); logger.debug(f"Eccentricity score: {scores['Orbital Eccentricity']}")
    logger.debug(f"All detailed scores calculated: {scores}")
    return scores


# --- Main Data Processing Function ---
def process_planet_data(planet_name, combined_data, weights_config):
    """Processes raw planet data to calculate various metrics and prepare for reporting.

    This function orchestrates calls to:
    - classify_planet
    - calculate_travel_times
    - calculate_esi_score, calculate_sph_score, calculate_phi_score
    - calculate_detailed_habitability_scores
    - calculate_sephi
    It also formats data for display (e.g., star info, orbit info).

    Args:
        planet_name (str): The name of the planet.
        combined_data (pd.Series or dict): Combined data for the planet from various sources.
        weights_config (dict): Configuration for weights used in ESI, SPH, PHI calculations.

    Returns:
        dict: A comprehensive dictionary containing:
              - "planet_data_dict": The processed and enriched planet data.
              - "scores_for_report": Main habitability scores (ESI, SPH, PHI, detailed).
              - "sephi_scores_for_report": SEPHI scores.
              - "hz_data_tuple": Habitable zone data.
              - "star_data_for_plot": Data for plotting star information.
              - "classification_display": Planet classification string.
              - "travel_curiosities": Travel time estimations.
              - "star_info": Formatted stellar parameters.
              - "orbit_info": Formatted orbital parameters.
    """
    logger.info(f"Processing data for planet: {planet_name}")
    logger.debug(f"Initial combined_data for {planet_name}:\n{combined_data}")

    # Conditional conversion to dict
    if hasattr(combined_data, 'to_dict'):
        planet_data_dict = combined_data.to_dict()
        logger.debug(f"Converted combined_data (Series) to dict for {planet_name}.")
    elif isinstance(combined_data, dict):
        planet_data_dict = combined_data.copy()
        logger.debug(f"Copied combined_data (already dict) for {planet_name}.")
    else:
        logger.warning(f"Unexpected type for combined_data: {type(combined_data)} for {planet_name}. Proceeding with an empty dict.")
        planet_data_dict = {}

    logger.debug(f"Type of planet_data_dict for {planet_name}: {type(planet_data_dict)}")
    logger.debug(f"Keys in planet_data_dict for {planet_name}: {list(planet_data_dict.keys()) if isinstance(planet_data_dict, dict) else 'Not a dict'}")

    # Log specific values being accessed
    keys_to_log = [
        "pl_name", "pl_rade", "pl_masse", "pl_dens", "pl_eqt", "st_teff", "st_rad",
        "st_lum", "sy_dist", "pl_orbper", "pl_orbsmax", "st_spectype", "st_age", "pl_orbeccen"
    ]
    for key in keys_to_log:
        value = planet_data_dict.get(key)
        logger.debug(f"Value for key 	'{key}'	 in planet_data_dict for {planet_name}: 	'{value}'	 (Type: {type(value)})")

    if "pl_name" not in planet_data_dict or pd.isna(planet_data_dict.get("pl_name")):
        planet_data_dict["pl_name"] = planet_name

    # Density is often missing even when mass and radius are known (or were
    # supposed by the user in the editable fields): derive it so ESI and the
    # detailed Density score use the same planet the other scores see.
    _dens = planet_data_dict.get("pl_dens")
    try:
        _dens_ok = _dens is not None and float(_dens) > 0
    except (TypeError, ValueError):
        _dens_ok = False
    if not _dens_ok:
        try:
            _mass = float(planet_data_dict.get("pl_masse"))
            _radius = float(planet_data_dict.get("pl_rade"))
            planet_data_dict["pl_dens"] = (
                5.51 * _mass / _radius ** 3 if _mass > 0 and _radius > 0 else None
            )
        except (TypeError, ValueError):
            planet_data_dict["pl_dens"] = None
    logger.debug(f"Final planet_data_dict['pl_name'] for {planet_name}: {planet_data_dict.get('pl_name')}")

    classification_display = classify_planet(
        planet_data_dict.get("pl_masse"),
        planet_data_dict.get("pl_rade"),
        planet_data_dict.get("pl_eqt")
    )
    planet_data_dict["classification"] = classification_display
    logger.debug(f"Classification for {planet_name}: {classification_display}")

    sy_dist_pc = planet_data_dict.get("sy_dist")  # Distance in parsecs
    sy_dist_ly = None
    if pd.notna(sy_dist_pc):
        try: sy_dist_ly = float(sy_dist_pc) * 3.26156
        except (ValueError, TypeError): sy_dist_ly = None
    logger.debug(f"Distance for {planet_name}: {sy_dist_ly} ly (from {sy_dist_pc} pc)")
    travel_curiosities_dict = calculate_travel_times(sy_dist_ly)
    planet_data_dict["travel_curiosities"] = travel_curiosities_dict
    logger.debug(f"Travel curiosities for {planet_name}: {travel_curiosities_dict}")

    star_info_dict = {
        "name": format_value(planet_data_dict.get("hostname"), default_na="N/A"),
        "type": format_value(planet_data_dict.get("st_spectype"), default_na="N/A"),
        "temperature_k": format_value(planet_data_dict.get("st_teff"), precision=0),
        "radius_solar": format_value(planet_data_dict.get("st_rad")),
        "mass_solar": format_value(planet_data_dict.get("st_mass")),
        "luminosity_log_solar": format_value(planet_data_dict.get("st_lum"), precision=3),
        "age_gyr": format_value(planet_data_dict.get("st_age")),
        "metallicity_dex": format_value(planet_data_dict.get("st_met")),
        "distance_ly": format_value(sy_dist_ly)
    }
    planet_data_dict["star_info"] = star_info_dict
    logger.debug(f"Star info for {planet_name}: {star_info_dict}")

    orbit_info_dict = {
        "semi_major_axis_au": format_value(planet_data_dict.get("pl_orbsmax")),
        "eccentricity": format_value(planet_data_dict.get("pl_orbeccen"), precision=3),
        "period_days": format_value(planet_data_dict.get("pl_orbper")),
        "inclination_deg": format_value(planet_data_dict.get("pl_orbincl")),
        "distance_from_star_au": format_value(planet_data_dict.get("pl_orbsmax"))
    }
    planet_data_dict["orbit_info"] = orbit_info_dict
    logger.debug(f"Orbit info for {planet_name}: {orbit_info_dict}")

    hz_data_tuple = (
        planet_data_dict.get("hz_ohzin"), planet_data_dict.get("hz_chzin"),
        planet_data_dict.get("hz_chzout"), planet_data_dict.get("hz_ohzout"),
        planet_data_dict.get("hz_teqa")
    )
    logger.debug(f"HZ data tuple for {planet_name}: {hz_data_tuple}")

    star_data_for_plot = {"st_lum": planet_data_dict.get("st_lum")}
    logger.debug(f"Star data for plot for {planet_name}: {star_data_for_plot}")
    esi_val, esi_color = calculate_esi_score(planet_data_dict, weights_config.get("habitability", {}))
    sph_val, sph_color = calculate_sph_score(planet_data_dict, weights_config.get("habitability", {}))
    phi_val, phi_color = calculate_phi_score(planet_data_dict, weights_config.get("phi", {}))
    scores_for_report = {"ESI": (esi_val, esi_color), "SPH": (sph_val, sph_color), "PHI": (phi_val, phi_color)}
    logger.debug(f"Basic scores for {planet_name}: {scores_for_report}")

    detailed_scores = calculate_detailed_habitability_scores(planet_data_dict, hz_data_tuple, weights_config)
    scores_for_report.update(detailed_scores)
    logger.debug(f"All scores (basic + detailed) for {planet_name}: {scores_for_report}")

    sephi_main, l1, l2, l3, l4 = calculate_sephi(
        planet_data_dict.get("pl_masse"), planet_data_dict.get("pl_rade"),
        planet_data_dict.get("pl_orbper"), planet_data_dict.get("st_mass"),
        planet_data_dict.get("st_rad"), planet_data_dict.get("st_teff"),
        planet_data_dict.get("st_age"), planet_data_dict.get("pl_dens"),
        planet_data_dict.get("pl_name", planet_name)
    )
    sephi_scores_for_report = {}
    if sephi_main is not None:
        sephi_scores_for_report["SEPHI"] = (round(sephi_main, 2), get_color_for_percentage(sephi_main))
        sephi_scores_for_report["L1 (Surface)"] = (round(l1, 1), get_color_for_percentage(l1))
        sephi_scores_for_report["L2 (Escape Velocity)"] = (round(l2, 1), get_color_for_percentage(l2))
        sephi_scores_for_report["L3 (Habitable Zone)"] = (round(l3, 1), get_color_for_percentage(l3))
        sephi_scores_for_report["L4 (Magnetic Field)"] = (round(l4, 1), get_color_for_percentage(l4))
    else:
        sephi_scores_for_report["SEPHI"] = (None, get_color_for_percentage(None))
        for i in range(1, 5): sephi_scores_for_report[f"L{i}"] = (None, get_color_for_percentage(None))
    logger.debug(f"SEPHI scores for {planet_name}: {sephi_scores_for_report}")

    # Astrobiology Index: separate opt-in layer, never feeds ESI/SPH/PHI/SEPHI.
    astrobiology = calculate_abi(planet_data_dict, weights_config.get("astrobiology"))
    planet_data_dict["astrobiology"] = astrobiology
    scores_for_report["ABI"] = (
        astrobiology["score"],
        "#808080" if astrobiology.get("low_coverage")
        else get_color_for_percentage(astrobiology["score"]))
    logger.debug(f"ABI for {planet_name}: {astrobiology['display']}")

    # Add formatted direct values to planet_data_dict for easier template access if needed
    # This ensures that if a template directly accesses e.g. {{ planet_info.pl_rade }},
    # it gets a formatted value or N/A, but keeps numerical fields as floats for calculations.
    fields_to_format_directly = [
        "pl_rade", "pl_masse", "pl_dens", "pl_eqt", "pl_orbper", "pl_orbsmax",
        "sy_dist", "st_teff", "st_rad", "st_mass", "st_lum",
        "discoverymethod", "disc_year", "disc_facility"
    ]
    # Keep these fields as floats for calculations
    numerical_fields_to_preserve = ["pl_orbeccen", "st_age", "st_met"]
    for field in fields_to_format_directly:
        precision = 3 if field in ["st_lum", "st_met"] else 2
        if field == "st_teff" or field == "disc_year": precision = 0
        planet_data_dict[field] = format_value(planet_data_dict.get(field), precision=precision)
    for field in numerical_fields_to_preserve:
        try:
            value = planet_data_dict.get(field)
            planet_data_dict[field] = float(value) if pd.notna(value) else None
        except (ValueError, TypeError):
            planet_data_dict[field] = None
    for field in fields_to_format_directly:
        precision = 3 if field in ["pl_orbeccen", "st_lum", "st_met"] else 2
        if field == "st_teff" or field == "disc_year": precision = 0
        planet_data_dict[field] = format_value(planet_data_dict.get(field), precision=precision)

    logger.info(f"Finished processing data for {planet_name}. Final planet_data_dict keys: {list(planet_data_dict.keys())}")
    return {
        "planet_data_dict": planet_data_dict,
        "scores_for_report": scores_for_report,
        "sephi_scores_for_report": sephi_scores_for_report,
        "astrobiology": astrobiology,
        "hz_data_tuple": hz_data_tuple,
        "star_data_for_plot": star_data_for_plot,
        "classification_display": planet_data_dict.get("classification"),  # Make it directly accessible
        "travel_curiosities": planet_data_dict.get("travel_curiosities"),  # Make it directly accessible
        "star_info": planet_data_dict.get("star_info"),  # Make it directly accessible
        "orbit_info": planet_data_dict.get("orbit_info")  # Make it directly accessible
    }
