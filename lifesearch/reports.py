import bisect
import math
import os
import threading
import pandas as pd
import numpy as np
from datetime import datetime
import logging
from jinja2 import Environment, FileSystemLoader, select_autoescape  # Import select_autoescape
import json  # For logging context and SAVING DATA
import traceback  # For explicit error printing
import matplotlib.pyplot as plt
import matplotlib

matplotlib.use("Agg")  # Set non-interactive backend for matplotlib

logger = logging.getLogger(__name__)

# Chart PNG resolution. 120 dpi keeps report charts crisp on screen
# while rendering noticeably faster (and smaller) than the previous
# 150 dpi; set LIFESEARCH_CHART_DPI higher (e.g. 200 or 300) for
# larger/print-quality charts, or lower for faster generation. Only
# the PNG resolution changes -- chart data and calculations do not.
DEFAULT_CHART_DPI = 120
MIN_CHART_DPI = 50
MAX_CHART_DPI = 600


def chart_dpi():
    """PNG dpi for report charts, from LIFESEARCH_CHART_DPI.

    Invalid values fall back to the default; valid ones are clamped
    to a sane range so a typo cannot produce a gigantic image.
    Read on every save so the setting can change without code edits.
    """
    raw = os.environ.get("LIFESEARCH_CHART_DPI")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_CHART_DPI
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        logger.warning(f"Invalid LIFESEARCH_CHART_DPI={raw!r}; "
                       f"using {DEFAULT_CHART_DPI}.")
        return DEFAULT_CHART_DPI
    if not math.isfinite(value):
        logger.warning(f"Invalid LIFESEARCH_CHART_DPI={raw!r}; "
                       f"using {DEFAULT_CHART_DPI}.")
        return DEFAULT_CHART_DPI
    return int(min(MAX_CHART_DPI, max(MIN_CHART_DPI, round(value))))


def _save_chart(full_plot_path, **kwargs):
    """Save the current figure at the configured chart dpi."""
    kwargs.setdefault("dpi", chart_dpi())
    plt.savefig(full_plot_path, **kwargs)


try:
    from lifesearch.lifesearch_main import INSUFFICIENT_DATA_TEXT
except Exception:  # pragma: no cover
    INSUFFICIENT_DATA_TEXT = "Not enough data to calculate"


# Helper function to create output directories if they don"t exist
def ensure_dir(directory):
    """Ensures that a directory exists, creating it if necessary.

    Logs the creation of the directory if it did not already exist.

    Args:
        directory (str): The path to the directory to check/create.
    """
    if not os.path.exists(directory):
        os.makedirs(directory)
        logger.info(f"Created directory: {directory}")


def get_color_for_percentage(percentage):
    """Determines a hex color code based on a percentage value for reports.

    Colors are based on Bootstrap-like alert levels (success, warning, danger)
    and shades in between.

    Args:
        percentage (float or None): The percentage value. Handles None, NaN,
                                    and unconvertible values by returning grey.

    Returns:
        str: Hex color code string (e.g., "#28a745" for green, "#808080" for grey/N/A).
    """
    if percentage is None or pd.isna(percentage):
        return "#808080"  # Grey for N/A
    try:
        percentage = float(percentage)
    except (ValueError, TypeError):
        return "#808080"  # Grey for invalid

    if percentage >= 80:
        return "#28a745"  # Green (Bootstrap success)
    elif percentage >= 60:
        return "#90ee90"  # Light Green (PaleGreen)
    elif percentage >= 40:
        return "#ffc107"  # Amber (Bootstrap warning)
    elif percentage >= 20:
        return "#fd7e14"  # Orange (Bootstrap orange)
    else:
        return "#dc3545"  # Red (Bootstrap danger)


# Corrected formatting for potentially string numeric values
def format_float_field(value, precision=".2f"):
    """Formats a value as a float string with specified precision, or returns "N/A".

    Handles pandas NaN, None, "N/A" strings, or empty strings by returning "N/A".
    Attempts to convert the value to a float before formatting. If conversion fails,
    the original string representation is returned.

    Args:
        value (any): The value to format.
        precision (str): The precision format string for the float (e.g., ".2f").

    Returns:
        str: The formatted float string, "N/A", or the original string value if
             conversion to float fails.
    """
    if pd.isna(value) or value == "N/A" or str(value).strip() == "":
        return "N/A"
    try:
        number = float(str(value).replace(",", "."))
    except (ValueError, TypeError):
        return str(value)  # Return as string if conversion fails
    if not math.isfinite(number):
        return "N/A"
    return f"{number:{precision}}"


# --- Score Description Functions ---
def get_score_description(scores_dict, field_name, classification):
    score_info = get_score_info(scores_dict, field_name)
    score = score_info["score"]
    if score_info.get("display") == INSUFFICIENT_DATA_TEXT:
        return {"score": score, "color": score_info["color"],
                "text": "Unknown"}
    if score >= 80:
        desc = "Likely"
    elif score >= 50:
        desc = "Possible"
    else:
        desc = "Unlikely"
    return {
        "score": score,
        "color": score_info["color"],
        "text": desc
    }


def get_score_description_bio(scores_dict, field_name, pl_eqt):
    score_info = get_score_info(scores_dict, field_name)
    score = score_info["score"]
    try:
        temp = float(pl_eqt) if pl_eqt is not None else None
        if temp is not None and (not math.isfinite(temp) or temp <= 0):
            temp = None
        if temp is None:
            # No temperature / habitable-zone basis: never guess "Likely".
            desc = "Unknown"
        elif temp > 1000:
            desc = "Unlikely (Too Hot)"
        elif score >= 60:
            desc = "Likely"
        elif score >= 30:
            desc = "Possible"
        else:
            desc = "Unlikely"
    except (ValueError, TypeError):
        desc = "Unknown"
    return {
        "score": score,
        "color": score_info["color"],
        "text": desc
    }


def get_score_description_moons(scores_dict, field_name, classification, planet_data):
    score_info = get_score_info(scores_dict, field_name)
    score = score_info["score"]
    mass = to_float_or_none(planet_data.get("pl_masse"))
    pl_orbsmax = to_float_or_none(planet_data.get("pl_orbsmax"))
    if "Neptunian" in classification or "Jovian" in classification:
        desc = "Likely"
    elif "Terran" in classification or "Superterran" in classification:
        if mass is not None and mass > 0.5 and pl_orbsmax is not None and pl_orbsmax > 1:
            desc = "Highly Possible"
        elif mass is not None and mass > 0.5:
            desc = "Possible"
        else:
            desc = "Unlikely"
    else:
        desc = "Unlikely"
    return {
        "score": score,
        "color": score_info["color"],
        "text": desc
    }


def to_float_or_none(val):
    if val is None or isinstance(val, bool): return None
    try:
        number = float(str(val).replace(",", "."))
    except (ValueError, TypeError):
        return None
    return number if math.isfinite(number) else None


def _safe_slug(slug):
    """Filesystem-safe report slug (special planet names, traversal)."""
    cleaned = "".join(c if c.isalnum() or c in "-_" else "_"
                      for c in str(slug or "")).strip("._-")
    return cleaned or "planet"


# --- Plotting Functions ---
def _positive_or_none(value):
    number = to_float_or_none(value)
    return number if number is not None and number > 0 else None


def _valid_zone(inner, outer):
    inner = _positive_or_none(inner)
    outer = _positive_or_none(outer)
    if inner is None or outer is None or outer <= inner:
        return (None, None)
    return (inner, outer)


def _display_text(value, default="N/A"):
    """Readable text for report fields; never leak None/NaN literals."""
    if value is None or isinstance(value, bool):
        return default
    try:
        if pd.isna(value):
            return default
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if not text or text.lower() in {"none", "nan", "n/a", "null"}:
        return default
    return text


def _positive_display(value, precision=".2f", default="N/A"):
    number = _positive_or_none(value)
    return default if number is None else f"{number:{precision}}"


def _nonnegative_display(value, precision=".2f", default="N/A"):
    number = to_float_or_none(value)
    if number is None or number < 0:
        return default
    return f"{number:{precision}}"


def _finite_display(value, precision=".2f", default="N/A"):
    number = to_float_or_none(value)
    return default if number is None else f"{number:{precision}}"


def _metallicity_display(data):
    """Metallicity from st_met (current NASA field), st_metfe as fallback.

    The detailed Star Metallicity score reads st_met, so the value shown
    next to it must come from the same field; reading only the legacy
    st_metfe produced "N/A dex (90.00%)" in the summary report.
    """
    data = data if isinstance(data, dict) else {}
    for key in ("st_met", "st_metfe"):
        number = to_float_or_none(data.get(key))
        if number is not None:
            return f"{number:.2f}"
    return "N/A"


def _mass_earth_or_none(data):
    raw = data.get("pl_masse")
    if isinstance(raw, str):
        raw = raw.strip().lstrip("<>")
    mass = _positive_or_none(raw)
    if mass is not None:
        return mass
    # pl_bmassj is in Jupiter masses: convert to Earth masses.
    bmassj = _positive_or_none(data.get("pl_bmassj"))
    return bmassj * 317.83 if bmassj is not None else None


def surface_gravity_display(data):
    """Surface gravity in Earth g: M/R^2 from Earth mass and radius.

    Falls back to a legacy pl_grav already expressed in Earth g, and to
    "Not enough data to calculate" when mass or radius is missing or
    invalid.  Never reuse pl_eqt (equilibrium temperature) here: that
    put "284.00" in K2-18 b's gravity field in the individual report.
    """
    data = data if isinstance(data, dict) else {}
    mass = _mass_earth_or_none(data)
    radius = _positive_or_none(data.get("pl_rade"))
    if mass is not None and radius is not None:
        return f"{mass / (radius ** 2):.2f}"
    legacy = _positive_or_none(data.get("pl_grav"))
    if legacy is not None:
        return f"{legacy:.2f}"
    if mass is None and _display_text(data.get("pl_masse")) != "N/A":
        logger.warning(
            "Could not convert mass (%r) or radius (%r) to float for "
            "surface gravity calculation for %s.",
            data.get("pl_masse"), data.get("pl_rade"),
            data.get("pl_name", "Unknown Planet"))
    elif radius is None and _display_text(data.get("pl_rade")) != "N/A":
        logger.warning(
            "Cannot calculate surface gravity for %s: radius is zero or "
            "invalid (%r).", data.get("pl_name", "Unknown Planet"),
            data.get("pl_rade"))
    return INSUFFICIENT_DATA_TEXT


def habitable_zone_description(data, hz_data_tuple, score_info=None):
    """Readable habitable-zone position for the summary report.

    The fifth element of hz_data_tuple is HZGallery's TEQA (a raw
    equilibrium-temperature number), not a description: printing it put
    "627.3" / "375.8" in the summary's Habitable Zone Position column.
    Derive the description from the zone limits and the orbit instead,
    with the same score the combined report shows.
    """
    data = data if isinstance(data, dict) else {}
    orbit = _positive_or_none(data.get("pl_orbsmax"))
    limits = []
    legacy_text = None
    if hz_data_tuple is not None:
        try:
            items = list(hz_data_tuple)
        except TypeError:
            items = []
        limits = [_positive_or_none(v) for v in items[:4]]
        if len(items) > 4 and isinstance(items[4], str):
            candidate = _display_text(items[4])
            # Only a genuine description, never a numeric string.
            if candidate != "N/A" and to_float_or_none(candidate) is None:
                legacy_text = candidate
    while len(limits) < 4:
        limits.append(None)
    ohz_in, chz_in, chz_out, ohz_out = limits

    score = None
    if isinstance(score_info, dict):
        score = to_float_or_none(score_info.get("score"))
        if score_info.get("display") == INSUFFICIENT_DATA_TEXT:
            score = None
    if score is not None:
        score = float(np.clip(score, 0, 100))

    def with_score(text, derived_score):
        shown = score if score is not None else derived_score
        return f"{text} ({shown:.2f}%)" if shown is not None else text

    if (orbit is not None and None not in limits
            and ohz_in <= chz_in < chz_out <= ohz_out):
        if chz_in <= orbit <= chz_out:
            pct = (orbit - chz_in) / (chz_out - chz_in) * 100
            return with_score(
                f"In conservative habitable zone "
                f"({pct:.0f}% of the way across it)", 95.0)
        if ohz_in <= orbit <= ohz_out:
            pct = (orbit - ohz_in) / (ohz_out - ohz_in) * 100
            return with_score(
                f"In optimistic habitable zone "
                f"({pct:.0f}% of the way across it)", 65.0)
        side = ("Inside inner edge of optimistic habitable zone"
                if orbit < ohz_in else
                "Outside outer edge of optimistic habitable zone")
        return with_score(side, 20.0)

    # No catalog limits: same luminosity fallback the detailed score uses.
    log_lum = to_float_or_none(data.get("st_lum"))
    if orbit is not None and log_lum is not None:
        lum_linear = 10 ** log_lum
        hz_in = math.sqrt(lum_linear / 1.1)
        hz_out = math.sqrt(lum_linear / 0.53)
        if hz_in <= orbit <= hz_out:
            pct = (orbit - hz_in) / (hz_out - hz_in) * 100
            return with_score(
                f"In estimated habitable zone "
                f"({pct:.0f}% of the way across it)", 80.0)
        side = ("Inside inner edge of estimated habitable zone"
                if orbit < hz_in else
                "Outside outer edge of estimated habitable zone")
        return with_score(side, 25.0)

    if legacy_text is not None:
        return with_score(legacy_text, None)
    return INSUFFICIENT_DATA_TEXT


def _habitable_zone_plot_data(planet_data, star_data, hz_limits):
    """Resolve the numbers behind the habitable-zone map.

    Returns optimistic/conservative inner and outer limits (AU), the
    planet's semi-major axis and the Earth-equivalent distance: the
    distance from this star where a planet receives the same insolation
    Earth receives from the Sun, sqrt(L/L_sun) AU.  Any value that is
    missing or physically invalid comes back as None, never as zero.
    """
    planet_data = planet_data if isinstance(planet_data, dict) else {}
    star_data = star_data if isinstance(star_data, dict) else {}
    ohz_in = chz_in = chz_out = ohz_out = None
    if hz_limits is not None:
        try:
            ohz_in, chz_in, chz_out, ohz_out = list(hz_limits)[:4]
        except TypeError:
            ohz_in = chz_in = chz_out = ohz_out = None

    # st_lum is log10(L/L_sun).  The routes pass the formatted star_info
    # dict (luminosity_log_solar) while other callers pass st_lum.
    log_lum = None
    for source in (star_data, planet_data):
        for key in ("st_lum", "luminosity_log_solar"):
            log_lum = to_float_or_none(source.get(key))
            if log_lum is not None:
                break
        if log_lum is not None:
            break
    luminosity = None
    if log_lum is not None:
        try:
            luminosity = 10 ** log_lum
        except OverflowError:
            luminosity = None
        if luminosity is not None and (
                not math.isfinite(luminosity) or luminosity <= 0):
            luminosity = None

    earth_equivalent_au = None
    if luminosity is not None:
        root = math.sqrt(luminosity)
        # Same simple scaling the chart always used for the zone limits.
        chz_in = _positive_or_none(chz_in) or 0.95 * root
        chz_out = _positive_or_none(chz_out) or 1.67 * root
        ohz_in = _positive_or_none(ohz_in) or 0.75 * root
        ohz_out = _positive_or_none(ohz_out) or 2.0 * root
        earth_equivalent_au = root

    ohz_in, ohz_out = _valid_zone(ohz_in, ohz_out)
    chz_in, chz_out = _valid_zone(chz_in, chz_out)
    return {
        "optimistic_inner_au": ohz_in,
        "optimistic_outer_au": ohz_out,
        "conservative_inner_au": chz_in,
        "conservative_outer_au": chz_out,
        "planet_orbit_au": _positive_or_none(planet_data.get("pl_orbsmax")),
        "earth_equivalent_au": earth_equivalent_au,
    }


def plot_habitable_zone(planet_data, star_data, hz_limits, output_path, planet_name_slug):
    """Generates and saves a habitable-zone map for a given planet.

    HWC-inspired strip map: optimistic and conservative habitable zones,
    the planet's orbit and an Earth reference marker at the
    Earth-equivalent distance (same insolation Earth receives).  When
    the orbit or the zone limits are unknown the chart is still saved,
    with an explicit "not enough data" note instead of invented values.

    Args:
        planet_data (dict): Planet parameters like 'pl_orbsmax', 'pl_name'.
        star_data (dict): Stellar parameters like 'st_lum' (log L/L_sun).
        hz_limits (tuple or None): (ohz_in, chz_in, chz_out, ohz_out, ...)
                                   in AU, or None to derive from luminosity.
        output_path (str): The directory where the plot will be saved.
        planet_name_slug (str): Slugified planet name for the filename.

    Returns:
        str or None: The filename of the saved plot (e.g., "planet_slug_hz.png")
                     if successful, None otherwise.
    """
    ensure_dir(output_path)
    planet_name_slug = _safe_slug(planet_name_slug)
    plot_filename = f"{planet_name_slug}_hz.png"
    full_plot_path = os.path.join(output_path, plot_filename)
    logger.debug(f"Attempting to plot habitable zone for {planet_name_slug} to {full_plot_path}")

    try:
        data = _habitable_zone_plot_data(planet_data, star_data, hz_limits)
        ohz_in = data["optimistic_inner_au"]
        ohz_out = data["optimistic_outer_au"]
        chz_in = data["conservative_inner_au"]
        chz_out = data["conservative_outer_au"]
        orbit = data["planet_orbit_au"]
        earth_au = data["earth_equivalent_au"]
        planet_name_value = (planet_data.get("pl_name", planet_name_slug)
                             if isinstance(planet_data, dict)
                             else planet_name_slug)

        fig, ax = plt.subplots(figsize=(10, 2.6))
        if ohz_in is not None:
            ax.axvspan(ohz_in, ohz_out, alpha=0.25, color="palegreen",
                       label=f"Optimistic HZ ({ohz_in:.2f}-{ohz_out:.2f} AU)")
        if chz_in is not None:
            ax.axvspan(chz_in, chz_out, alpha=0.45, color="green",
                       label=f"Conservative HZ ({chz_in:.2f}-{chz_out:.2f} AU)")
        if earth_au is not None:
            ax.plot(earth_au, 0.35, marker="D", markersize=8, color="darkgreen",
                    linestyle="None",
                    label=f"Earth-equivalent distance ({earth_au:.2f} AU)")
            ax.annotate("Earth\nreference", (earth_au, 0.35),
                        textcoords="offset points", xytext=(0, 10),
                        ha="center", fontsize=8, color="darkgreen")
        if orbit is not None:
            ax.plot(orbit, 0, "o", markersize=11, color="blue",
                    label=f"{planet_name_value} ({orbit:.2f} AU)")
            ax.annotate(str(planet_name_value), (orbit, 0),
                        textcoords="offset points", xytext=(0, -18),
                        ha="center", fontsize=9, color="blue")
        else:
            logger.warning(f"Orbital semi-major axis (pl_orbsmax) not available or not float for {planet_name_slug}.")

        missing = []
        if ohz_in is None and chz_in is None:
            missing.append("habitable-zone limits")
        if orbit is None:
            missing.append("orbital distance")
        if missing:
            ax.text(0.5, 0.85,
                    f"{INSUFFICIENT_DATA_TEXT}: no {' or '.join(missing)}",
                    transform=ax.transAxes, ha="center", fontsize=10,
                    color="#dc3545", style="italic")

        ax.set_yticks([])
        ax.set_ylim(-0.6, 0.9)
        ax.set_xlabel("Distance from star (AU)")
        ax.set_title(f"Habitable Zone Map for {planet_name_value}")

        x_values = [v for v in (ohz_in, ohz_out, chz_in, chz_out, orbit,
                                earth_au) if v is not None]
        if x_values:
            min_x, max_x = min(x_values), max(x_values)
            if max_x / min_x > 30:
                # Pulsar-planet territory: a linear axis would crush the
                # zone into the left edge.
                ax.set_xscale("log")
                ax.set_xlim(min_x / 1.6, max_x * 1.6)
            else:
                pad = max((max_x - min_x) * 0.15, max_x * 0.05, 0.05)
                ax.set_xlim(max(0.0, min_x - pad), max_x + pad)
        else:
            ax.set_xlim(0, 2)

        ax.legend(loc="upper right", fontsize=8)
        plt.tight_layout()
        _save_chart(full_plot_path)
        plt.close(fig)
        logger.info(f"Habitable zone plot saved to {full_plot_path}")
        return plot_filename
    except Exception as e:
        logger.error(f"Error generating habitable zone plot for {planet_name_slug}: {e}", exc_info=True)
        traceback.print_exc()
        return None


def plot_scores_comparison(scores_data, output_path, planet_name_slug):
    """Generates and saves a horizontal bar chart comparing various habitability scores.

    The plot displays scores as percentages with color-coded bars.
    It filters out non-numeric or invalid score data.

    Args:
        scores_data (dict): A dictionary where keys are score names and values are
                            tuples, typically (score_value, color_code, ...).
                            Only the score_value (first element) and optionally
                            color_code (second element) are used.
        output_path (str): The directory where the plot will be saved.
        planet_name_slug (str): A slugified version of the planet name, used for the filename.

    Returns:
        str or None: The filename of the saved plot (e.g., "planet_slug_scores.png")
                     if successful, None otherwise.
    """
    ensure_dir(output_path)
    planet_name_slug = _safe_slug(planet_name_slug)
    plot_filename = f"{planet_name_slug}_scores.png"
    full_plot_path = os.path.join(output_path, plot_filename)

    if not scores_data or not isinstance(scores_data, dict):
        logger.warning(f"No valid scores data (must be a dict) provided for {planet_name_slug}.")
        return None

    try:
        valid_scores_data = {}
        for k, v_tuple in scores_data.items():
            if isinstance(v_tuple, tuple) and len(v_tuple) > 0:
                float_val = to_float_or_none(v_tuple[0])
                if float_val is None:
                    logger.debug(f"Could not convert score value {v_tuple[0]} for {k} to float.")
                if float_val is not None:
                    valid_scores_data[k] = (float_val, v_tuple[1] if len(v_tuple) > 1 else get_color_for_percentage(float_val))

        if not valid_scores_data:
            logger.warning(f"No valid numeric scores to plot for {planet_name_slug} after filtering.")
            return None

        labels = list(valid_scores_data.keys())
        values = [valid_scores_data[k][0] for k in labels]
        colors = [valid_scores_data[k][1] for k in labels]

        fig, ax = plt.subplots(figsize=(10, max(6, len(labels) * 0.5)))
        bars = ax.barh(labels, values, color=colors)
        ax.set_xlabel("Score (%)")
        ax.set_title(f"Habitability Scores for {planet_name_slug}")
        ax.set_xlim(0, 100)

        for bar in bars:
            width = bar.get_width()
            ax.text(width + 1, bar.get_y() + bar.get_height() / 2., f"{width:.1f}%")

        plt.tight_layout()
        _save_chart(full_plot_path)
        plt.close(fig)
        logger.info(f"Scores comparison plot saved to {full_plot_path}")
        return plot_filename
    except Exception as e:
        logger.error(f"Error generating scores comparison plot for {planet_name_slug}: {e}", exc_info=True)
        traceback.print_exc()
        return None


# --- HWC-inspired charts: mass-radius diagram and index radar ---

# Solar-system reference points: (mass in Earth masses, radius in Earth radii)
MASS_RADIUS_REFERENCES = {
    "Earth": (1.0, 1.0),
    "Neptune": (17.15, 3.88),
    "Jupiter": (317.83, 11.21),
}

RADAR_INDEXES = ("ESI", "SPH", "PHI", "SEPHI", "ABI")


def _mass_radius_plot_data(planet_data):
    """Mass/radius (Earth units) for the diagram, or None values.

    Mass falls back to pl_bmassj (Jupiter masses) converted with the
    same 317.83 factor used elsewhere.  Missing, zero, negative or
    non-finite values come back as None: the chart is then skipped
    instead of plotting an invented point.
    """
    planet_data = planet_data if isinstance(planet_data, dict) else {}
    mass = _positive_or_none(planet_data.get("pl_masse"))
    if mass is None:
        bmassj = _positive_or_none(planet_data.get("pl_bmassj"))
        mass = bmassj * 317.83 if bmassj is not None else None
    return {
        "mass_earth": mass,
        "radius_earth": _positive_or_none(planet_data.get("pl_rade")),
    }


def plot_mass_radius(planet_data, output_path, planet_name_slug):
    """Generates a log-log mass-radius diagram with solar-system references.

    The planet is plotted against Earth, Neptune and Jupiter, with
    constant-density guides (Earth-like density and 1 g/cm3) so rocky
    and gaseous regimes are visible at a glance, HWC style.

    Returns the saved filename, or None when mass or radius is unknown
    (the report then shows a "not available" note instead of a chart).
    """
    ensure_dir(output_path)
    planet_name_slug = _safe_slug(planet_name_slug)
    plot_filename = f"{planet_name_slug}_mass_radius.png"
    full_plot_path = os.path.join(output_path, plot_filename)

    data = _mass_radius_plot_data(planet_data)
    mass, radius = data["mass_earth"], data["radius_earth"]
    if mass is None or radius is None:
        logger.warning(
            f"Mass-radius chart skipped for {planet_name_slug}: "
            f"mass={mass}, radius={radius} (not enough data).")
        return None

    try:
        planet_name_value = (planet_data.get("pl_name", planet_name_slug)
                             if isinstance(planet_data, dict)
                             else planet_name_slug)
        fig, ax = plt.subplots(figsize=(7, 5.5))

        # Constant-density guides: rho = 5.51 * M / R^3 (Earth units),
        # so M = (rho / 5.51) * R^3.
        ref_radii = [r for _, r in MASS_RADIUS_REFERENCES.values()]
        ref_masses = [m for m, _ in MASS_RADIUS_REFERENCES.values()]
        x_min = min([radius] + ref_radii) / 2.5
        x_max = max([radius] + ref_radii) * 2.5
        y_min = min([mass] + ref_masses) / 4
        y_max = max([mass] + ref_masses) * 4
        guide_radii = np.logspace(math.log10(x_min), math.log10(x_max), 50)
        for rho, style, label in (
                (5.51, "--", "Earth-like density (5.51 g/cm3)"),
                (1.0, ":", "Density 1 g/cm3")):
            ax.plot(guide_radii, (rho / 5.51) * guide_radii ** 3,
                    linestyle=style, color="grey", linewidth=1, label=label)

        for name, (ref_mass, ref_radius) in MASS_RADIUS_REFERENCES.items():
            ax.plot(ref_radius, ref_mass, marker="s", markersize=8,
                    color="darkorange", linestyle="None")
            ax.annotate(name, (ref_radius, ref_mass),
                        textcoords="offset points", xytext=(6, 6),
                        fontsize=9, color="darkorange")

        ax.plot(radius, mass, marker="o", markersize=12, color="blue",
                linestyle="None",
                label=f"{planet_name_value} ({mass:.2f} Earth masses, "
                      f"{radius:.2f} Earth radii)")
        ax.annotate(str(planet_name_value), (radius, mass),
                    textcoords="offset points", xytext=(8, -14),
                    fontsize=10, color="blue")

        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlim(x_min, x_max)
        ax.set_ylim(y_min, y_max)
        ax.set_xlabel("Radius (Earth radii)")
        ax.set_ylabel("Mass (Earth masses)")
        ax.set_title(f"Mass-Radius Diagram for {planet_name_value}")
        ax.grid(True, which="both", alpha=0.3)
        ax.legend(loc="upper left", fontsize=8)
        plt.tight_layout()
        _save_chart(full_plot_path)
        plt.close(fig)
        logger.info(f"Mass-radius plot saved to {full_plot_path}")
        return plot_filename
    except Exception as e:
        logger.error(f"Error generating mass-radius plot for {planet_name_slug}: {e}", exc_info=True)
        traceback.print_exc()
        return None


def _score_value_or_none(raw):
    """Numeric score from a tuple/dict/scalar, clipped to 0-100, or None."""
    if isinstance(raw, dict):
        if raw.get("display") == INSUFFICIENT_DATA_TEXT:
            return None
        raw = raw.get("score")
    elif isinstance(raw, (tuple, list)):
        raw = raw[0] if raw else None
    value = to_float_or_none(raw)
    if value is None:
        return None
    return float(np.clip(value, 0, 100))


def _index_radar_data(all_planets_report_data):
    """Per-planet ESI/SPH/PHI/SEPHI/ABI values for the radar chart.

    Accepts the raw bundles routes pass to the aggregated reports
    (planet_data_dict / scores_for_report / sephi_scores_for_report /
    astrobiology) and the processed template dicts (scores /
    sephi_scores).  Missing indexes stay None: they are omitted from
    the chart, never plotted as zero.  Planets with fewer than three
    available indexes cannot form a radar shape and are left out.
    """
    entries = []
    if not isinstance(all_planets_report_data, (list, tuple)):
        return entries
    for entry in all_planets_report_data:
        if not isinstance(entry, dict):
            continue
        planet_data = entry.get("planet_data_dict") or {}
        name = (entry.get("planet_name")
                or planet_data.get("pl_name")
                or "Unknown Planet")
        scores = entry.get("scores_for_report") or entry.get("scores") or {}
        sephi = (entry.get("sephi_scores_for_report")
                 or entry.get("sephi_scores") or {})
        astrobiology = entry.get("astrobiology") or planet_data.get(
            "astrobiology") or {}
        values = {
            "ESI": _score_value_or_none(scores.get("ESI")),
            "SPH": _score_value_or_none(scores.get("SPH")),
            "PHI": _score_value_or_none(scores.get("PHI")),
            "SEPHI": _score_value_or_none(sephi.get("SEPHI")),
            "ABI": _score_value_or_none(
                astrobiology.get("score")
                if isinstance(astrobiology, dict) and astrobiology
                else scores.get("ABI")),
        }
        available = sum(1 for v in values.values() if v is not None)
        if available >= 3:
            entries.append({
                "name": str(name),
                "values": values,
                "abi_low_coverage": bool(
                    isinstance(astrobiology, dict)
                    and astrobiology.get("low_coverage")),
            })
    return entries


def plot_index_radar(all_planets_report_data, output_path,
                     filename="index_radar.png"):
    """Generates a radar chart comparing ESI/SPH/PHI/SEPHI/ABI per planet.

    Missing indexes are omitted (gap in the line, no marker), never
    plotted as zero; the polygon is only filled when all five indexes
    exist.  Returns the saved filename, or None when no planet has at
    least three available indexes.
    """
    ensure_dir(output_path)
    entries = _index_radar_data(all_planets_report_data)
    if not entries:
        logger.warning("Index radar chart skipped: no planet has at "
                       "least three of ESI/SPH/PHI/SEPHI/ABI.")
        return None
    full_plot_path = os.path.join(output_path, filename)

    try:
        angles = np.linspace(0, 2 * np.pi, len(RADAR_INDEXES),
                             endpoint=False)
        fig, ax = plt.subplots(figsize=(7, 6),
                               subplot_kw={"projection": "polar"})
        colors = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e",
                  "#17becf"]
        for i, entry in enumerate(entries):
            color = colors[i % len(colors)]
            label = entry["name"]
            if entry["abi_low_coverage"]:
                label += " (ABI low coverage)"
            points = [(angles[j], entry["values"][index])
                      for j, index in enumerate(RADAR_INDEXES)
                      if entry["values"][index] is not None]
            point_angles = [p[0] for p in points]
            point_values = [p[1] for p in points]
            if len(points) == len(RADAR_INDEXES):
                closed_angles = point_angles + point_angles[:1]
                closed_values = point_values + point_values[:1]
                ax.plot(closed_angles, closed_values, color=color,
                        linewidth=2, label=label)
                ax.fill(closed_angles, closed_values, color=color, alpha=0.12)
            else:
                ax.plot(point_angles, point_values, color=color,
                        linewidth=2, linestyle="--", label=label)
            ax.plot(point_angles, point_values, marker="o", markersize=5,
                    color=color, linestyle="None")

        ax.set_xticks(angles)
        ax.set_xticklabels(list(RADAR_INDEXES))
        ax.set_ylim(0, 100)
        ax.set_yticks([25, 50, 75, 100])
        ax.set_title("Index Comparison (ESI / SPH / PHI / SEPHI / ABI)\n"
                     "Missing indexes are omitted, not zero",
                     pad=24, fontsize=11)
        ax.legend(loc="upper right", bbox_to_anchor=(1.25, 1.1), fontsize=8)
        plt.tight_layout()
        _save_chart(full_plot_path, bbox_inches="tight")
        plt.close(fig)
        logger.info(f"Index radar plot saved to {full_plot_path}")
        return filename
    except Exception as e:
        logger.error(f"Error generating index radar plot: {e}", exc_info=True)
        traceback.print_exc()
        return None


# --- HWC-inspired charts: Teq-insolation and catalog ESI histogram ---

EARTH_EQUILIBRIUM_TEMP_K = 255.0

_HWC_ESI_CACHE = {}
_HWC_ESI_CACHE_LOCK = threading.Lock()
_ESI_HISTOGRAM_BINS = tuple(range(0, 105, 5))


def _temperature_insolation_plot_data(planet_data, star_data=None,
                                      hz_limits=None):
    """Equilibrium temperature / insolation pair for the chart, or Nones.

    Insolation (Earth flux = 1) comes from pl_insol (NASA, or HWC
    P_FLUX merged into it) and falls back to L/a^2 from the stellar
    luminosity and semi-major axis.  The equilibrium temperature must
    be a real pl_eqt value: deriving it from the insolation would put
    the point exactly on the reference curve and disguise an estimate
    as a measurement.  Habitable-zone flux bands are converted from
    the AU limits used by the habitable-zone map (S = L/a^2, or the
    planet's own insolation scaled by (a_planet/a_edge)^2); when they
    cannot be converted they stay None instead of being invented.
    """
    planet_data = planet_data if isinstance(planet_data, dict) else {}
    hz = _habitable_zone_plot_data(planet_data, star_data, hz_limits)
    orbit = hz["planet_orbit_au"]
    earth_au = hz["earth_equivalent_au"]

    insolation = _positive_or_none(planet_data.get("pl_insol"))
    insolation_source = "catalog insolation" if insolation else None
    if insolation is None and earth_au is not None and orbit is not None:
        insolation = (earth_au / orbit) ** 2
        insolation_source = "derived from luminosity and orbit"

    def flux_at(edge_au):
        if edge_au is None:
            return None
        # Anchor the band to the planet's own insolation scale first:
        # catalog insolation and luminosity can disagree, and the band
        # must stay consistent with the plotted point and the AU map.
        if insolation is not None and orbit is not None:
            return insolation * (orbit / edge_au) ** 2
        if earth_au is not None:
            return (earth_au / edge_au) ** 2
        return None

    def band(inner_au, outer_au):
        # Inner edge receives more flux: band is (low flux, high flux).
        high, low = flux_at(inner_au), flux_at(outer_au)
        if low is None or high is None or not low < high:
            return None
        return (low, high)

    return {
        "equilibrium_temp_k": _positive_or_none(planet_data.get("pl_eqt")),
        "insolation_earth": insolation,
        "insolation_source": insolation_source,
        "optimistic_flux_band": band(hz["optimistic_inner_au"],
                                     hz["optimistic_outer_au"]),
        "conservative_flux_band": band(hz["conservative_inner_au"],
                                       hz["conservative_outer_au"]),
    }


def plot_temperature_insolation(planet_data, star_data, hz_limits,
                                output_path, planet_name_slug):
    """Equilibrium temperature vs insolation, HWC style.

    Log insolation axis (Earth flux = 1), optimistic/conservative
    habitable-zone flux bands, the Earth reference point (1, 255 K)
    and the Teq = 255 * S^0.25 reference curve.  Returns the saved
    filename, or None when temperature or insolation is unknown
    (the report then shows a "not available" note instead).
    """
    ensure_dir(output_path)
    planet_name_slug = _safe_slug(planet_name_slug)
    plot_filename = f"{planet_name_slug}_temp_insolation.png"
    full_plot_path = os.path.join(output_path, plot_filename)

    data = _temperature_insolation_plot_data(planet_data, star_data,
                                             hz_limits)
    temp = data["equilibrium_temp_k"]
    insolation = data["insolation_earth"]
    if temp is None or insolation is None:
        logger.warning(
            f"Temperature-insolation chart skipped for "
            f"{planet_name_slug}: Teq={temp}, insolation={insolation} "
            f"(not enough data).")
        return None

    try:
        planet_name_value = (planet_data.get("pl_name", planet_name_slug)
                             if isinstance(planet_data, dict)
                             else planet_name_slug)
        fig, ax = plt.subplots(figsize=(7, 5.5))

        bands = [data["optimistic_flux_band"],
                 data["conservative_flux_band"]]
        x_values = [insolation, 1.0] + [edge for band in bands if band
                                        for edge in band]
        x_min, x_max = min(x_values) / 3, max(x_values) * 3
        if data["optimistic_flux_band"]:
            low, high = data["optimistic_flux_band"]
            ax.axvspan(low, high, alpha=0.25, color="palegreen",
                       label=f"Optimistic HZ flux ({low:.2f}-{high:.2f} "
                             f"Earth flux)")
        if data["conservative_flux_band"]:
            low, high = data["conservative_flux_band"]
            ax.axvspan(low, high, alpha=0.45, color="green",
                       label=f"Conservative HZ flux ({low:.2f}-{high:.2f} "
                             f"Earth flux)")

        curve_x = np.logspace(math.log10(x_min), math.log10(x_max), 100)
        ax.plot(curve_x, EARTH_EQUILIBRIUM_TEMP_K * curve_x ** 0.25,
                linestyle="--", color="grey", linewidth=1,
                label="Teq = 255 K x S^0.25 reference")
        ax.plot(1.0, EARTH_EQUILIBRIUM_TEMP_K, marker="D", markersize=8,
                color="darkgreen", linestyle="None",
                label="Earth (1 Earth flux, 255 K)")
        ax.annotate("Earth", (1.0, EARTH_EQUILIBRIUM_TEMP_K),
                    textcoords="offset points", xytext=(6, 6),
                    fontsize=9, color="darkgreen")
        ax.plot(insolation, temp, marker="o", markersize=12, color="blue",
                linestyle="None",
                label=f"{planet_name_value} ({insolation:.2f} Earth flux, "
                      f"{temp:.0f} K; {data['insolation_source']})")
        ax.annotate(str(planet_name_value), (insolation, temp),
                    textcoords="offset points", xytext=(8, -14),
                    fontsize=10, color="blue")
        if not any(bands):
            ax.text(0.5, 0.92,
                    f"{INSUFFICIENT_DATA_TEXT}: no habitable-zone "
                    f"flux band",
                    transform=ax.transAxes, ha="center", fontsize=9,
                    color="#dc3545", style="italic")

        ax.set_xscale("log")
        ax.set_xlim(x_min, x_max)
        ax.set_xlabel("Insolation (Earth flux = 1, log scale)")
        ax.set_ylabel("Equilibrium temperature (K)")
        ax.set_title(f"Equilibrium Temperature vs Insolation for "
                     f"{planet_name_value}")
        ax.grid(True, which="both", alpha=0.3)
        ax.legend(loc="upper left", fontsize=8)
        plt.tight_layout()
        _save_chart(full_plot_path)
        plt.close(fig)
        logger.info(f"Temperature-insolation plot saved to {full_plot_path}")
        return plot_filename
    except Exception as e:
        logger.error(f"Error generating temperature-insolation plot for "
                     f"{planet_name_slug}: {e}", exc_info=True)
        traceback.print_exc()
        return None


def _esi_distribution_from_values(values):
    """Precomputed ESI histogram distribution from raw percentages.

    Bins/counts for plotting plus the sorted values, so marker
    percentiles are a bisect instead of a scan of the whole catalog
    on every report. Invalid/out-of-range values are dropped, never
    plotted.
    """
    cleaned = sorted(
        float(v) for v in (values or [])
        if to_float_or_none(v) is not None
        and math.isfinite(float(v)) and 0 <= float(v) <= 100)
    counts, _ = np.histogram(cleaned, bins=list(_ESI_HISTOGRAM_BINS))
    return {
        "bins": list(_ESI_HISTOGRAM_BINS),
        "counts": [int(c) for c in counts],
        "sorted_values": tuple(cleaned),
        "catalog_count": len(cleaned),
    }


def _hwc_esi_distribution(catalog_path=None):
    """Cached HWC ESI distribution, invalidated by catalog mtime.

    Reads only the P_ESI column of hwc.csv (0-1 in the catalog) the
    first time, precomputes the histogram bins/counts and sorted
    values, and reuses them until the file changes (mtime/size).
    Missing file, missing column or unreadable CSV returns None:
    the histogram is then skipped, never faked.
    """
    if catalog_path is None:
        catalog_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "data", "hwc.csv")
    try:
        stat = os.stat(catalog_path)
    except OSError:
        return None
    cache_key = (stat.st_mtime_ns, stat.st_size)
    with _HWC_ESI_CACHE_LOCK:
        cached = _HWC_ESI_CACHE.get(catalog_path)
        if cached is not None and cached[0] == cache_key:
            return cached[1]
        try:
            frame = pd.read_csv(catalog_path, usecols=["P_ESI"])
            values = pd.to_numeric(frame["P_ESI"], errors="coerce") * 100
            distribution = _esi_distribution_from_values(
                [float(v) for v in values if pd.notna(v)])
        except Exception as e:
            logger.warning(f"Could not read HWC ESI column from "
                           f"{catalog_path}: {e}")
            return None
        _HWC_ESI_CACHE[catalog_path] = (cache_key, distribution)
        return distribution


def _hwc_esi_values(catalog_path=None):
    """HWC catalog ESI values as percentages (0-100), cached by mtime."""
    distribution = _hwc_esi_distribution(catalog_path)
    if distribution is None:
        return []
    return list(distribution["sorted_values"])


def _esi_marker(planet_data, scores=None):
    """(label, ESI %) marker for one planet, or None.

    Prefers the planet's own HWC ESI (pl_esi_hwc, same catalog and
    formula as the histogram); falls back to the LifeSearch ESI from
    the scores, labelled as such so the two are never confused.
    """
    planet_data = planet_data if isinstance(planet_data, dict) else {}
    name = str(planet_data.get("pl_name") or "Planet")
    hwc_esi = _score_value_or_none(planet_data.get("pl_esi_hwc"))
    if hwc_esi is not None:
        return {"name": name, "esi": hwc_esi, "source": "HWC ESI"}
    if isinstance(scores, dict):
        lifesearch_esi = _score_value_or_none(scores.get("ESI"))
        if lifesearch_esi is not None:
            return {"name": name, "esi": lifesearch_esi,
                    "source": "LifeSearch ESI"}
    return None


def _esi_histogram_data(markers, catalog_values=None, distribution=None):
    """Histogram bins, counts and marker percentiles, or None.

    Uses the precomputed (cached) catalog distribution when given;
    explicit catalog_values are distributed on the fly, for tests and
    one-off data. Percentiles bisect the sorted values.
    """
    markers = [m for m in (markers or [])
               if isinstance(m, dict)
               and _score_value_or_none(m.get("esi")) is not None]
    if distribution is None:
        if catalog_values is None:
            return None
        distribution = _esi_distribution_from_values(catalog_values)
    if not distribution or not distribution.get("catalog_count") \
            or not markers:
        return None
    sorted_values = distribution["sorted_values"]
    catalog_count = distribution["catalog_count"]
    enriched = []
    for marker in markers:
        esi = _score_value_or_none(marker["esi"])
        percentile = 100.0 * bisect.bisect_left(
            sorted_values, esi) / catalog_count
        enriched.append({**marker, "esi": esi, "percentile": percentile})
    return {"bins": list(distribution["bins"]),
            "counts": list(distribution["counts"]),
            "catalog_count": catalog_count, "markers": enriched}


def _plot_esi_histogram(markers, output_path, filename, catalog_path=None,
                        catalog_values=None):
    ensure_dir(output_path)
    if catalog_values is None:
        # Precomputed distribution, cached until hwc.csv changes:
        # no catalog re-read or re-binning per report.
        data = _esi_histogram_data(
            markers, distribution=_hwc_esi_distribution(catalog_path))
    else:
        data = _esi_histogram_data(markers, catalog_values)
    if data is None:
        logger.warning("ESI histogram skipped: no catalog values or no "
                       "planet ESI marker (not enough data).")
        return None
    full_plot_path = os.path.join(output_path, filename)
    try:
        fig, ax = plt.subplots(figsize=(7, 5.5))
        ax.bar(data["bins"][:-1], data["counts"], width=5, align="edge",
               color="steelblue", alpha=0.75, edgecolor="white",
               label=f"HWC catalog ({data['catalog_count']} planets)")
        colors = ["#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf"]
        for i, marker in enumerate(data["markers"]):
            ax.axvline(marker["esi"], color=colors[i % len(colors)],
                       linewidth=2.5,
                       label=f"{marker['name']} ({marker['source']} "
                             f"{marker['esi']:.1f}%, above "
                             f"{marker['percentile']:.1f}% of catalog)")
        ax.axvline(100, color="darkgreen", linestyle="--", linewidth=1.5,
                   label="Earth (ESI 100%)")
        ax.set_xlim(0, 100)
        ax.set_xlabel("Earth Similarity Index - ESI (%)")
        ax.set_ylabel("Number of planets")
        ax.set_title("ESI Distribution in the Habitable Worlds Catalog")
        ax.grid(True, axis="y", alpha=0.3)
        ax.legend(loc="upper right", fontsize=8)
        plt.tight_layout()
        _save_chart(full_plot_path)
        plt.close(fig)
        logger.info(f"ESI histogram saved to {full_plot_path}")
        return filename
    except Exception as e:
        logger.error(f"Error generating ESI histogram: {e}", exc_info=True)
        traceback.print_exc()
        return None


def plot_esi_histogram(planet_data, scores, output_path, planet_name_slug,
                       catalog_path=None, catalog_values=None):
    """HWC catalog ESI histogram with this planet marked.

    Returns the saved filename, or None when the catalog or the
    planet's ESI is unavailable (report shows a note instead).
    """
    planet_name_slug = _safe_slug(planet_name_slug)
    marker = _esi_marker(planet_data, scores)
    return _plot_esi_histogram(
        [marker] if marker else [], output_path,
        f"{planet_name_slug}_esi_histogram.png",
        catalog_path=catalog_path, catalog_values=catalog_values)


def plot_esi_histogram_comparison(all_planets_report_data, output_path,
                                  filename="esi_histogram.png",
                                  catalog_path=None, catalog_values=None):
    """HWC catalog ESI histogram with every compared planet marked."""
    markers = []
    if isinstance(all_planets_report_data, (list, tuple)):
        for entry in all_planets_report_data:
            if not isinstance(entry, dict):
                continue
            planet_data = entry.get("planet_data_dict") or {}
            if entry.get("planet_name") and not planet_data.get("pl_name"):
                planet_data = {**planet_data,
                               "pl_name": entry["planet_name"]}
            scores = (entry.get("scores_for_report")
                      or entry.get("scores") or {})
            marker = _esi_marker(planet_data, scores)
            if marker:
                markers.append(marker)
    return _plot_esi_histogram(markers, output_path, filename,
                               catalog_path=catalog_path,
                               catalog_values=catalog_values)


# --- HTML Report Generation ---
def generate_planet_report_html(planet_data_dict, scores, sephi_scores, plots, template_env, output_dir, planet_name_slug, astrobiology=None):
    """Generates an individual HTML report for a planet.

    Uses a Jinja2 template ("report_template.html") to render the planet's data,
    habitability scores (general and SEPHI), and links to generated plots.

    Args:
        planet_data_dict (dict): Dictionary containing detailed data for the planet.
        scores (dict): Dictionary of general habitability scores and their display colors.
        sephi_scores (dict): Dictionary of SEPHI scores and their display colors.
        plots (dict): Dictionary of plot filenames to be included in the report.
        template_env (jinja2.Environment): The Jinja2 template environment.
        output_dir (str): The directory where the HTML report will be saved.
        planet_name_slug (str): A slugified version of the planet name, used for the filename.

    Returns:
        str or None: The full path to the generated HTML report file if successful,
                     None otherwise.
    """
    ensure_dir(output_dir)
    planet_name_slug = _safe_slug(planet_name_slug)
    report_filename = f"{planet_name_slug}_report.html"
    full_report_path = os.path.join(output_dir, report_filename)
    logger.debug(f"Generating individual report for {planet_name_slug} to {full_report_path}")
    try:
        template = template_env.get_template("report_template.html")

        transformed_scores_list = []
        if isinstance(scores, dict):
            for field, data_tuple in scores.items():
                if isinstance(data_tuple, tuple) and len(data_tuple) >= 2 and to_float_or_none(data_tuple[0]) is not None:
                    transformed_scores_list.append({"field": field, "value": data_tuple[0], "color": data_tuple[1]})

        transformed_sephi_scores_list = []
        if isinstance(sephi_scores, dict):
            for field, data_tuple in sephi_scores.items():
                if isinstance(data_tuple, tuple) and len(data_tuple) >= 2 and to_float_or_none(data_tuple[0]) is not None:
                    transformed_sephi_scores_list.append({"field": field, "value": data_tuple[0], "color": data_tuple[1]})

        # Display copy: physical fields are validated (positive/finite)
        # so raw catalog values never leak into the wrong field, and
        # surface gravity is M/R^2, never the equilibrium temperature.
        planet_data_for_template = dict(planet_data_dict)
        planet_data_for_template["pl_name"] = _display_text(
            planet_data_dict.get("pl_name"), "Unknown Planet")
        planet_data_for_template["pl_rade"] = _positive_display(
            planet_data_dict.get("pl_rade"))
        _mass_earth = _mass_earth_or_none(planet_data_dict)
        planet_data_for_template["pl_masse"] = (
            f"{_mass_earth:.2f}" if _mass_earth is not None else "N/A")
        planet_data_for_template["pl_dens"] = _positive_display(
            planet_data_dict.get("pl_dens"))
        planet_data_for_template["pl_eqt"] = _positive_display(
            planet_data_dict.get("pl_eqt"))
        planet_data_for_template["surface_gravity_g"] = (
            surface_gravity_display(planet_data_dict))

        star_info_for_template = {
            "name": _display_text(planet_data_dict.get("hostname")),
            "type": _display_text(planet_data_dict.get("st_spectype")),
            "temperature_k": _positive_display(planet_data_dict.get("st_teff"), ".0f"),
            "radius_solar": _positive_display(planet_data_dict.get("st_rad")),
            "mass_solar": _positive_display(planet_data_dict.get("st_mass")),
            "luminosity_log_solar": _finite_display(planet_data_dict.get("st_lum")),
            "age_gyr": _positive_display(planet_data_dict.get("st_age")),
            "metallicity_dex": _metallicity_display(planet_data_dict)
        }
        sy_dist_pc = to_float_or_none(planet_data_dict.get("sy_dist"))
        if sy_dist_pc is not None and sy_dist_pc >= 0:
            star_info_for_template["distance_ly"] = f"{sy_dist_pc * 3.26156:.2f}"
        else:
            star_info_for_template["distance_ly"] = "N/A"

        orbit_info_for_template = {
            "semi_major_axis_au": _positive_display(planet_data_dict.get("pl_orbsmax")),
            "period_days": _positive_display(planet_data_dict.get("pl_orbper")),
            "eccentricity": _nonnegative_display(planet_data_dict.get("pl_orbeccen")),
            "inclination_deg": _finite_display(planet_data_dict.get("pl_orbincl"))
        }

        travel_curiosities_for_template = {}
        dist_pc_for_travel = to_float_or_none(planet_data_dict.get("sy_dist"))
        if dist_pc_for_travel is not None and dist_pc_for_travel > 0:
            try:
                dist_ly_f = dist_pc_for_travel * 3.26156
                travel_curiosities_for_template["distance_ly"] = f"{dist_ly_f:.2f}"  # Added for individual report
                travel_curiosities_for_template["scenario_1_label"] = "Current Tech (e.g., Parker Solar Probe ~170 km/s)"
                travel_curiosities_for_template["scenario_1_time"] = f"{dist_ly_f * (299792.458 / 170) / 1000:.1f} thousand years"  # Corrected speed of light
                travel_curiosities_for_template["scenario_2_label"] = "Future Tech (20% speed of light)"
                travel_curiosities_for_template["scenario_2_time"] = f"{dist_ly_f / 0.2:.1f} years"
                travel_curiosities_for_template["scenario_3_label"] = "Relativistic (99% speed of light)"
                travel_curiosities_for_template["scenario_3_time"] = f"{dist_ly_f / 0.99:.1f} years"
            except (ValueError, TypeError):
                logger.warning(f"Could not calculate travel times for {planet_name_slug} due to distance conversion error.")
                travel_curiosities_for_template["distance_ly"] = "N/A"
                travel_curiosities_for_template["scenario_1_time"] = "N/A"
                travel_curiosities_for_template["scenario_2_time"] = "N/A"
                travel_curiosities_for_template["scenario_3_time"] = "N/A"
        else:
            travel_curiosities_for_template["distance_ly"] = "N/A"
            travel_curiosities_for_template["scenario_1_time"] = "N/A"
            travel_curiosities_for_template["scenario_2_time"] = "N/A"
            travel_curiosities_for_template["scenario_3_time"] = "N/A"

        context = {
            "planet_data": planet_data_for_template,
            "planet_info": planet_data_for_template,
            "orbit_info": orbit_info_for_template,
            "star_info": star_info_for_template,
            "travel_curiosities": travel_curiosities_for_template,
            "classification_display": _display_text(
                planet_data_dict.get("classification_final_display")
                or planet_data_dict.get("classification")),
            "scores": transformed_scores_list,
            "sephi_scores": transformed_sephi_scores_list,
            "astrobiology": astrobiology or planet_data_dict.get("astrobiology"),
            "plots": plots,
            "datetime": datetime
        }

        html_content = template.render(context)
        with open(full_report_path, "w", encoding="utf-8") as f:
            f.write(html_content)
        logger.info(f"HTML report for {planet_name_slug} saved to {full_report_path}")
        return full_report_path
    except Exception as e:
        logger.error(f"Error generating HTML report for {planet_name_slug}: {e}", exc_info=True)
        traceback.print_exc()
        return None


def enrich_atmosphere_water_magnetic_moons(data, classification):
    """Estimates potential scores and descriptions for atmosphere, water, magnetic activity, and moons.

    Calculations are based on planet's equilibrium temperature (pl_eqt), mass (pl_masse),
    star's spectral type (st_spectype), and the planet's general classification.
    Temperature is calculated if not directly available.

    Args:
        data (dict): Dictionary containing planet data (e.g., 'pl_eqt', 'st_teff', 'st_rad',
                     'pl_orbsmax', 'pl_masse', 'st_spectype').
        classification (str): The general classification of the planet (e.g., "Terran", "Superterran").

    Returns:
        dict: A dictionary containing scores (0-100) and descriptive strings for:
              - 'atmosphere_potential_score', 'atmosphere_potential_desc'
              - 'liquid_water_potential_score', 'liquid_water_potential_desc'
              - 'magnetic_activity_score', 'magnetic_activity_desc'
              - 'presence_of_moons_score', 'presence_of_moons_desc'
    """
    temp_str = data.get("pl_eqt")  # Obtain temperature as string
    temp = None  # Initialize temp as None

    if temp_str is not None:
        temp = to_float_or_none(temp_str)
        if temp is None or temp <= 0:
            logger.warning(f"Could not convert pl_eqt '{temp_str}' to float. Attempting recalculation or using default value.")
            temp = None  # Will attempt recalculation below

    if temp is None:  # If conversion failed or value was None, try recalculating
        # Try to recalculate temperature using stellar parameters
        st_teff_str = data.get("st_teff")
        st_rad_str = data.get("st_rad")
        pl_orbsmax_str = data.get("pl_orbsmax")
        albedo = 0.3

        st_teff_num = to_float_or_none(st_teff_str)
        st_rad_num = to_float_or_none(st_rad_str)
        pl_orbsmax_num = to_float_or_none(pl_orbsmax_str)
        if any(v is not None and v <= 0
               for v in (st_teff_num, st_rad_num, pl_orbsmax_num)):
            st_teff_num = st_rad_num = pl_orbsmax_num = None
        if st_teff_num is None or st_rad_num is None or pl_orbsmax_num is None:
            logger.warning(f"Could not convert stellar parameters for temperature calculation for planet {data.get('pl_name', 'Unknown')}.")

        if st_teff_num is not None and st_rad_num is not None and pl_orbsmax_num is not None and pl_orbsmax_num > 0:
            # st_rad is in solar radii, pl_orbsmax in AU: convert R_sun -> AU
            # (1 R_sun = 0.00465047 AU) before Teq = Teff*sqrt(R*/(2a))*(1-A)^0.25
            RSUN_AU = 0.00465047
            temp = st_teff_num * (((st_rad_num * RSUN_AU) / (2 * pl_orbsmax_num)) ** 0.5) * ((1 - albedo) ** 0.25)
            logger.info(f"Temperatura calculada para {data.get('pl_name', 'Desconhecido')}: {temp:.2f} K")
        else:
            # No temperature basis at all (e.g. pulsar planets): do not
            # invent a benign 278 K.  Atmosphere/water stay Unknown.
            logger.warning(f"Unable to calculate temperature for {data.get('pl_name', 'Unknown')}; atmosphere/water potential unknown.")
            temp = None

    # Atmosphere & Water (Scores and descriptions)
    if temp is None:
        atmosphere_score = None
        water_score = None
        atmosphere_desc = "Unknown"
        water_desc = "Unknown"
    elif 273 < temp <= 373:
        atmosphere_score = 90
        water_score = 90
        atmosphere_desc = "Likely"
        water_desc = "Likely"
    elif 200 <= temp <= 273 or 373 < temp <= 450:
        atmosphere_score = 50
        water_score = 50
        atmosphere_desc = "Possible"
        water_desc = "Possible"
    else:
        atmosphere_score = 20
        water_score = 20
        atmosphere_desc = "Unlikely"
        water_desc = "Unlikely"

    # Magnetic Activity (Score)
    mass_str = data.get("pl_masse")
    mass = to_float_or_none(mass_str)
    if mass is not None and mass <= 0:
        mass = None
    if mass_str is not None and mass is None:
        logger.warning(f"Could not convert mass '{mass_str}' to float for planet {data.get('pl_name', 'Unknown')}")

    # Missing spectral type arrives as float NaN from the catalogs, and
    # bool(NaN) is True: normalize non-strings to "" so the startswith
    # checks below never run on a float. Same guard for classification.
    st_spectype = data.get("st_spectype")
    if not isinstance(st_spectype, str):
        st_spectype = ""
    if not isinstance(classification, str):
        classification = ""
    magnetic_desc = "Low"  # Default
    magnetic_score = 10.0  # Default
    star_type_condition_met = False

    if isinstance(st_spectype, str) and st_spectype.strip():  # Check if st_spectype is a non-empty string
        if st_spectype.startswith("G") or st_spectype.startswith("K"):
            star_type_condition_met = True
            logger.debug(f"Star type condition met? {star_type_condition_met}")

    if mass is not None:
        if mass > 1 and ("Terran" in classification or "Superterran" in classification):
            magnetic_score = 80
            if st_spectype and st_spectype.startswith("K"):  # Check if st_spectype is not None
                magnetic_score = 90
        elif mass < 0.5:
            magnetic_score = 40
        # else: magnetic_score remains 60 or is set by st_spectype below
    elif st_spectype:  # Check if st_spectype is not None
        if st_spectype.startswith("M"):
            magnetic_score = 40
        elif st_spectype.startswith("G") or st_spectype.startswith("K"):
            magnetic_score = 80
    # else: magnetic_score remains 60 (default)

    # Magnetic Activity (Description)
    magnetic_desc = "Low"  # Default
    if (mass is not None and mass > 1 and ("Terran" in classification or "Superterran" in classification)) or \
       (st_spectype and (st_spectype.startswith("G") or st_spectype.startswith("K"))):
        magnetic_desc = "High"
    elif mass is not None and mass >= 0.5:
        magnetic_desc = "Moderate"

    # Presence of Moons (Score & Description)
    if "Terran" in classification or "Superterran" in classification:
        moons_score = 80
        moons_desc = "Possible"
    else:
        moons_score = 30
        moons_desc = "Unlikely"

    return {
        "atmosphere_potential_score": atmosphere_score,
        "liquid_water_potential_score": water_score,
        "magnetic_activity_score": magnetic_score,
        "presence_of_moons_score": moons_score,
        "atmosphere_potential_desc": atmosphere_desc,
        "liquid_water_potential_desc": water_desc,
        "magnetic_activity_desc": magnetic_desc,
        "presence_of_moons_desc": moons_desc,
    }


def get_score_info(scores_dict, field_name):
    """Extracts score information from a scores dictionary.

    Args:
        scores_dict (dict): Dictionary of scores.
        field_name (str): Name of the field to extract.

    Returns:
        dict: Dictionary with score, color, and text.
    """
    default_numeric_score = 0.0
    default_color = "#808080"
    default_text = INSUFFICIENT_DATA_TEXT

    if not isinstance(scores_dict, dict):
        logger.warning(f"scores_dict is not a dict for field '{field_name}'. Using default score info.")
        return {"score": default_numeric_score, "color": default_color, "text": default_text, "display": default_text}

    # Check if the field exists as a dict
    if isinstance(scores_dict.get(field_name), dict):
        score_dict = scores_dict.get(field_name)
        _score = score_dict.get("score", default_numeric_score)
        _text = score_dict.get("text", default_text)
        try:
            _score_float = float(_score)
            if not math.isfinite(_score_float):
                raise ValueError("non-finite score")
        except (TypeError, ValueError):
            return {"score": default_numeric_score, "color": default_color,
                    "text": default_text, "display": default_text}
        _score_float = float(np.clip(_score_float, 0, 100))
        return {
            "score": _score_float,
            "color": score_dict.get("color", default_color),
            "text": _text,
            "display": f"{_score_float:.2f}%",
        }

    # Check if the field exists as a tuple
    score_tuple = scores_dict.get(field_name)

    if not isinstance(score_tuple, tuple) or len(score_tuple) < 1 or pd.isna(score_tuple[0]):
        if not (isinstance(score_tuple, tuple) and len(score_tuple) >= 1 and pd.isna(score_tuple[0])):
            logger.debug(f"Invalid or missing score_tuple for field '{field_name}'. score_tuple: {score_tuple}. Using default score info.")
        return {"score": default_numeric_score, "color": default_color, "text": default_text, "display": default_text}

    raw_score_value = score_tuple[0]
    numeric_val_for_format = default_numeric_score

    try:
        numeric_val_for_format = float(raw_score_value)
        if not math.isfinite(numeric_val_for_format):
            raise ValueError("non-finite score")
        numeric_val_for_format = float(
            np.clip(numeric_val_for_format, 0, 100))
    except (ValueError, TypeError):
        logger.warning(f"Score value '{raw_score_value}' for field '{field_name}' is not a valid number.")
        return {"score": default_numeric_score, "color": default_color,
                "text": default_text, "display": default_text}

    color_val = default_color
    if len(score_tuple) > 1 and score_tuple[1] is not None and isinstance(score_tuple[1], str) and score_tuple[1].startswith("#"):
        color_val = score_tuple[1]
    else:
        color_val = get_color_for_percentage(numeric_val_for_format)

    text_val = str(raw_score_value)
    if len(score_tuple) > 2 and score_tuple[2] is not None and str(score_tuple[2]).strip():
        text_val = str(score_tuple[2])

    return {
        "score": numeric_val_for_format,
        "color": color_val,
        "text": text_val,
        "display": f"{numeric_val_for_format:.2f}%",
    }


def _enriched_score_info(enriched_details, prefix):
    """Score info for an enriched potential; None score means Unknown."""
    raw = enriched_details.get(f"{prefix}_score")
    desc = enriched_details.get(f"{prefix}_desc", "N/A")
    value = to_float_or_none(raw)
    if value is None:
        return {"score": 0.0, "color": "#808080", "text": desc,
                "display": INSUFFICIENT_DATA_TEXT}
    value = float(np.clip(value, 0, 100))
    return {"score": value, "color": get_color_for_percentage(value),
            "text": desc, "display": f"{value:.2f}%"}


def _prepare_data_for_aggregated_reports(all_planets_report_data, output_dir):
    logger.info(f"Starting _prepare_data_for_aggregated_reports with {len(all_planets_report_data)} planets")

    # Save input data for debugging
    debug_input_path = os.path.join(output_dir, "debug_input_all_planets_report_data_AGGREGATED_INPUT.json")
    try:
        with open(debug_input_path, "w", encoding="utf-8") as f_debug:
            json.dump(all_planets_report_data, f_debug, indent=2, default=str)
        logger.info(f"Saved input for _prepare_data_for_aggregated_reports to {debug_input_path}")
    except Exception as e_debug:
        logger.error(f"Could not save input for debugging: {e_debug}")

    def safe_get(dictionary, key, default="N/A"):
        if not isinstance(dictionary, dict):
            return default
        value = dictionary.get(key)
        if value is None:
            return default
        try:
            if pd.isna(value):
                return default
        except (TypeError, ValueError):
            pass
        if isinstance(value, float) and not math.isfinite(value):
            return default
        if str(value).strip().lower() == "n/a":
            return default
        return value

    def find_key_insensitive(dictionary, target_key):
        if not isinstance(dictionary, dict):
            return None
        for key in dictionary.keys():
            if isinstance(key, str) and key.lower() == target_key.lower():
                return dictionary[key]
        return None

    def get_score_info(scores_dict, field_name):
        default_numeric_score = 0.0
        default_color = "#808080"
        default_text = INSUFFICIENT_DATA_TEXT

        if not isinstance(scores_dict, dict):
            logger.warning(f"scores_dict is not a dict for field '{field_name}'. Using default score info.")
            return {"score": default_numeric_score, "color": default_color, "text": default_text, "display": default_text}

        score_tuple = scores_dict.get(field_name)

        if not isinstance(score_tuple, tuple) or len(score_tuple) < 1 or pd.isna(score_tuple[0]):
            if not (isinstance(score_tuple, tuple) and len(score_tuple) >= 1 and pd.isna(score_tuple[0])):
                logger.debug(f"Invalid or missing score_tuple for field '{field_name}'. score_tuple: {score_tuple}. Using default score info.")
            return {"score": default_numeric_score, "color": default_color, "text": default_text, "display": default_text}

        raw_score_value = score_tuple[0]
        numeric_val_for_format = default_numeric_score

        try:
            numeric_val_for_format = float(raw_score_value)
            if not math.isfinite(numeric_val_for_format):
                raise ValueError("non-finite score")
            numeric_val_for_format = float(
                np.clip(numeric_val_for_format, 0, 100))
        except (ValueError, TypeError):
            logger.warning(f"Score value '{raw_score_value}' for field '{field_name}' is not a valid number.")
            return {"score": default_numeric_score, "color": default_color,
                    "text": default_text, "display": default_text}

        color_val = default_color
        if len(score_tuple) > 1 and score_tuple[1] is not None and isinstance(score_tuple[1], str) and score_tuple[1].startswith("#"):
            color_val = score_tuple[1]
        else:
            color_val = get_color_for_percentage(numeric_val_for_format)

        text_val = str(raw_score_value)
        if len(score_tuple) > 2 and score_tuple[2] is not None and str(score_tuple[2]).strip():
            text_val = str(score_tuple[2])

        return {
            "score": numeric_val_for_format,
            "color": color_val,
            "text": text_val,
            "display": f"{numeric_val_for_format:.2f}%",
        }

    processed_data_list = []

    for p_data in all_planets_report_data:
        planet_raw_TAP_data = p_data.get("planet_data_dict", {})
        if not planet_raw_TAP_data:
            logger.warning("Skipping planet with no raw data dictionary")
            continue

        planet_name = safe_get(planet_raw_TAP_data, "pl_name", "Unknown Planet")
        planet_name_for_log = planet_name

        logger.info(f"Processing {planet_name_for_log} for aggregated reports")

        # Log all available keys in planet_raw_TAP_data
        logger.debug(f"Available keys in planet_raw_TAP_data for {planet_name_for_log}: {list(planet_raw_TAP_data.keys())}")

        # Get scores and other data
        scores_processed = p_data.get("scores_for_report", {})
        sephi_processed = p_data.get("sephi_scores_for_report", {})
        hz_data_tuple_raw = p_data.get("hz_data_tuple")

        # Get classification
        classification_text = safe_get(planet_raw_TAP_data, "classification", "Unknown")
        if "classification_final_display" in planet_raw_TAP_data:
            classification_text = safe_get(planet_raw_TAP_data, "classification_final_display", classification_text)

        if not isinstance(classification_text, str):
            classification_text = str(classification_text)
        enriched_details = enrich_atmosphere_water_magnetic_moons(planet_raw_TAP_data, classification_text)

        # --- NEW CALCULATION FOR STELLAR ACTIVITY ---
        st_age_str = planet_raw_TAP_data.get("st_age")
        # Default to "Low" activity (30%)
        # If st_age > 5 Gyr -> High activity (90%)
        stellar_activity_score_val = 30.0
        stellar_activity_desc_for_log = "Low (default or <= 2 Gyr)"

        if st_age_str is not None:
            try:
                st_age_float = float(st_age_str)
                if not math.isfinite(st_age_float) or st_age_float <= 0:
                    raise ValueError("invalid stellar age")
                if st_age_float > 5:  # Old star -> real LOW activity -> EXCELENT -> High Score
                    stellar_activity_score_val = 90.0
                    stellar_activity_desc_for_log = "High (age > 5 Gyr)"
                elif st_age_float > 2:  # Intermediate age star -> MODERATE activity -> GOOD -> Medium Score
                    stellar_activity_score_val = 60.0
                    stellar_activity_desc_for_log = "Moderate (age 2-5 Gyr)"
                # else: st_age_float <= 2 (Young star -> HIGH activity -> POOR -> Low Score)
                # stellar_activity_score_val already is 30.0
            except (ValueError, TypeError):
                logger.warning(f"Planet {planet_name_for_log}: Could not convert st_age '{st_age_str}' to float. Stellar Activity Score set to 30% (default for Low activity / unknown).")
                # stellar_activity_score_val already is 30.0

        logger.debug(f"Planet {planet_name_for_log}: st_age='{st_age_str}', Stellar Activity Description (from logic): '{stellar_activity_desc_for_log}', Score: {stellar_activity_score_val}%")
        # --- END NEW CALCULATION FOR STELLAR ACTIVITY ---

        # Prepare scores for template
        astrobiology = p_data.get("astrobiology") or planet_raw_TAP_data.get("astrobiology")
        if not isinstance(astrobiology, dict):
            from lifesearch.astrobiology import calculate_abi
            astrobiology = calculate_abi(planet_raw_TAP_data)
        _abi_score = astrobiology.get("score")
        _abi_low_coverage = bool(astrobiology.get("low_coverage"))
        scores_for_template = {
            "ABI": {
                "score": _abi_score if _abi_score is not None else 0.0,
                # Low coverage (<3 of 9 factors): grey, never a green
                # headline score.
                "color": ("#808080" if _abi_low_coverage
                          else get_color_for_percentage(_abi_score)),
                "text": astrobiology.get("coverage", ""),
                "display": astrobiology.get("display", INSUFFICIENT_DATA_TEXT),
                "low_coverage": _abi_low_coverage,
                "coverage_warning": astrobiology.get("coverage_warning", ""),
            },
            "ESI": get_score_info(scores_processed, "ESI"),
            "SPH": get_score_info(scores_processed, "SPH"),
            "PHI": get_score_info(scores_processed, "PHI"),
            "Host_Star_Type": get_score_info(scores_processed, "Host Star Type"),
            "System_Age": get_score_info(scores_processed, "System Age"),
            # >>>>> Should use stellar_activity_score_val and stellar_activity_desc_for_log <<<<<
            "Stellar_Activity": {
                "score": stellar_activity_score_val,
                "color": get_color_for_percentage(stellar_activity_score_val),
                "text": stellar_activity_desc_for_log,
                "display": f"{stellar_activity_score_val:.2f}%",
            },
            "Orbital_Eccentricity": get_score_info(scores_processed, "Orbital Eccentricity"),
            # >>>>> USE enriched_details <<<<<
            "Atmosphere_Potential": _enriched_score_info(
                enriched_details, "atmosphere_potential"),
            "Liquid_Water_Potential": _enriched_score_info(
                enriched_details, "liquid_water_potential"),
            "Magnetic_Activity": _enriched_score_info(
                enriched_details, "magnetic_activity"),
            "Presence_of_Moons": _enriched_score_info(
                enriched_details, "presence_of_moons"),
            # "Magnetic_Activity": get_score_info(scores_processed, "Magnetic Activity"),
            "Habitable_Zone_Position": get_score_info(scores_processed, "Habitable Zone Position"),
            "Temperature": get_score_description(scores_processed, "Temperature", classification_text),
            "Bio Potential": get_score_description_bio(scores_processed, "Bio Potential", planet_raw_TAP_data.get("pl_eqt")),
            "Presence of Moons": get_score_description_moons(scores_processed, "Presence of Moons", classification_text, planet_raw_TAP_data),
            "Size": get_score_info(scores_processed, "Size"),
            "Density": get_score_info(scores_processed, "Density"),
            "Mass": get_score_info(scores_processed, "Mass"),
            "Star_Metallicity": get_score_info(scores_processed, "Star Metallicity")
        }

        # Prepare scores for SEPHI
        sephi_scores_for_template = {
            "SEPHI": {"score": 0.0, "color": "#808080", "text": INSUFFICIENT_DATA_TEXT, "display": INSUFFICIENT_DATA_TEXT},
            "SEPHI_L1": {"score": 0.0, "color": "#808080", "text": INSUFFICIENT_DATA_TEXT, "display": INSUFFICIENT_DATA_TEXT},
            "SEPHI_L2": {"score": 0.0, "color": "#808080", "text": INSUFFICIENT_DATA_TEXT, "display": INSUFFICIENT_DATA_TEXT},
            "SEPHI_L3": {"score": 0.0, "color": "#808080", "text": INSUFFICIENT_DATA_TEXT, "display": INSUFFICIENT_DATA_TEXT},
            "SEPHI_L4": {"score": 0.0, "color": "#808080", "text": INSUFFICIENT_DATA_TEXT, "display": INSUFFICIENT_DATA_TEXT}
        }

        if isinstance(sephi_processed, dict):
            for key, display_key in [
                ("SEPHI", "SEPHI"),
                ("L1 (Surface)", "SEPHI_L1"),
                ("L2 (Escape Velocity)", "SEPHI_L2"),
                ("L3 (Habitable Zone)", "SEPHI_L3"),
                ("L4 (Magnetic Field)", "SEPHI_L4")
            ]:
                if key in sephi_processed and isinstance(sephi_processed[key], (list, tuple)) and len(sephi_processed[key]) >= 1:
                    try:
                        score = float(sephi_processed[key][0])
                        if not math.isfinite(score):
                            raise ValueError("non-finite SEPHI score")
                        score = float(np.clip(score, 0, 100))
                        color = sephi_processed[key][1] if len(sephi_processed[key]) > 1 and isinstance(sephi_processed[key][1], str) else get_color_for_percentage(score)
                        text = str(score) if len(sephi_processed[key]) <= 2 else str(sephi_processed[key][2])
                        sephi_scores_for_template[display_key] = {
                            "score": score,
                            "color": color,
                            "text": text,
                            "display": f"{score:.2f}%",
                        }
                    except (ValueError, TypeError) as e:
                        logger.warning(f"Error processing SEPHI score for {key} in planet {planet_name_for_log}: {e}")

        # "Temperature"/"Bio Potential"/"Presence of Moons" are not produced by
        # calculate_detailed_habitability_scores, so reading them from
        # scores_processed always yielded 0 and dragged the geometric mean to
        # ~0 for every planet. Map them to the equivalent enriched scores
        # (only when the underlying data exists) and average over the
        # components that are actually available.
        def _positive_number(value):
            try:
                number = float(str(value).replace(",", "."))
            except (TypeError, ValueError):
                return False
            return math.isfinite(number) and number > 0

        _has_temp_data = (
            _positive_number(planet_raw_TAP_data.get("pl_eqt"))
            or all(_positive_number(planet_raw_TAP_data.get(k))
                   for k in ("st_teff", "st_rad", "pl_orbsmax")))
        _has_mass_data = _positive_number(planet_raw_TAP_data.get("pl_masse"))
        if _has_temp_data:
            for _key, _src in (("Temperature", "Atmosphere_Potential"),
                               ("Bio Potential", "Liquid_Water_Potential")):
                scores_for_template[_key] = {
                    "score": scores_for_template[_src]["score"],
                    "color": scores_for_template[_src]["color"],
                    "text": scores_for_template[_src]["text"],
                }
        if _has_mass_data:
            scores_for_template["Presence of Moons"] = {
                "score": scores_for_template["Presence_of_Moons"]["score"],
                "color": scores_for_template["Presence_of_Moons"]["color"],
                "text": scores_for_template["Presence_of_Moons"]["text"],
            }
        _component_keys = []
        if _has_temp_data:
            _component_keys += ["Temperature", "Bio Potential"]
        if _has_mass_data:
            _component_keys += ["Magnetic_Activity", "Presence of Moons"]
        for _key, _src in (("System_Age", "System Age"), ("Size", "Size"),
                           ("Density", "Density")):
            if (isinstance(scores_processed, dict) and _src in scores_processed
                    and scores_for_template[_key].get("display") != INSUFFICIENT_DATA_TEXT):
                _component_keys.append(_key)
        components = [scores_for_template[k]["score"] for k in _component_keys]
        habitability_score_value = 0.0
        if components:
            habitability_score_value = np.power(
                np.prod([max(1e-10, c) for c in components]), 1 / len(components))
            habitability_score_value = np.clip(habitability_score_value, 0, 100)
        else:
            logger.warning(f"No components available to calculate Habitability Score for {planet_name_for_log}. Set to 0.")

        scores_for_template["Habitability"] = {
            "score": habitability_score_value,
            "color": get_color_for_percentage(habitability_score_value),
            "text": "Overall Habitability Score",
            "display": f"{habitability_score_value:.2f}%" if components else INSUFFICIENT_DATA_TEXT,
        }

        is_warm_classified = "Warm" in classification_text
        if is_warm_classified and ("Terran" in classification_text or "Superterran" in classification_text):
            habitability_score_value = min(habitability_score_value + 10, 100)

        habitability_score_value = np.clip(habitability_score_value, 0, 100)
        scores_for_template["Habitability"] = {
            "score": habitability_score_value,
            "color": get_color_for_percentage(habitability_score_value),
            "text": "Overall Habitability Score",
            "display": f"{habitability_score_value:.2f}%" if components else INSUFFICIENT_DATA_TEXT,
        }

        # Calculate travel curiosities
        sy_dist_pc = planet_raw_TAP_data.get("sy_dist")
        distance_ly_str = "N/A"
        travel_details = {
            "distance_ly": "N/A",
            "current_tech_years": "N/A",
            "twenty_ls_years": "N/A",
            "near_ls_years": "N/A"
        }
        if pd.notna(sy_dist_pc):
            try:
                _dist_pc = float(str(sy_dist_pc).replace(",", "."))
                if not math.isfinite(_dist_pc) or _dist_pc < 0:
                    raise ValueError("invalid distance")
                dist_ly_f = _dist_pc * 3.26156
                distance_ly_str = f"{dist_ly_f:.2f}"
                travel_details["distance_ly"] = distance_ly_str
                travel_details["current_tech_years"] = f"{dist_ly_f * (299792.458 / 170) / 1000:.1f} thousand years"
                travel_details["twenty_ls_years"] = f"{dist_ly_f / 0.2:.1f} years"
                travel_details["near_ls_years"] = f"{dist_ly_f / 0.99:.1f} years"
            except (ValueError, TypeError):
                logger.warning(f"Could not calculate travel times for {planet_name_for_log} due to distance conversion error for sy_dist: {sy_dist_pc}")

        # Habitable-zone position as a readable description with the
        # same score the combined report shows.  The tuple's fifth
        # element is HZGallery TEQA (a raw number), never print it.
        hz_description = habitable_zone_description(
            planet_raw_TAP_data, hz_data_tuple_raw,
            scores_for_template.get("Habitable_Zone_Position"))

        # Surface gravity in Earth g (M/R^2), same helper as the
        # individual report; never the equilibrium temperature.
        surface_gravity_value_str = surface_gravity_display(
            planet_raw_TAP_data)

        # Add discovery data
        discovery_method = find_key_insensitive(planet_raw_TAP_data, "discoverymethod")
        if discovery_method is None or pd.isna(discovery_method) or str(discovery_method).strip().lower() == "n/a":
            discovery_method = find_key_insensitive(planet_raw_TAP_data, "disc_method")
        discovery_method = discovery_method if discovery_method is not None and not pd.isna(discovery_method) and str(discovery_method).strip().lower() != "n/a" else "N/A"
        method_map = {
            "tran": "Transit",
            "rv": "Radial Velocity",
            "ima": "Imaging",
            "micro": "Microlensing",
            "ttv": "Transit Timing Variations",
            "ast": "Astrometry",
            "dkin": "Disk Kinematics",
            "etv": "Eclipse Timing Variations"
        }
        discovery_method = method_map.get(
            str(discovery_method).lower(), _display_text(discovery_method))
        logger.debug(f"Planet {planet_name_for_log}: Discovery Method - NASA (discoverymethod): {planet_raw_TAP_data.get('discoverymethod')}, NASA (disc_method): {planet_raw_TAP_data.get('disc_method')}, Selected: {discovery_method}")

        discovery_year = find_key_insensitive(planet_raw_TAP_data, "disc_year")
        _year_num = to_float_or_none(discovery_year)
        discovery_year = (str(int(_year_num)) if _year_num is not None
                          else _display_text(discovery_year))
        logger.debug(f"Planet {planet_name_for_log}: Discovery Year - NASA (disc_year): {planet_raw_TAP_data.get('disc_year')}, Selected: {discovery_year}")

        discovery_facility = find_key_insensitive(planet_raw_TAP_data, "disc_facility")
        if discovery_facility is None or pd.isna(discovery_facility) or str(discovery_facility).strip().lower() == "n/a":
            discovery_facility = find_key_insensitive(planet_raw_TAP_data, "disc_instrument")
        discovery_facility = _display_text(discovery_facility)
        logger.debug(f"Planet {planet_name_for_log}: Discovery Instrument - NASA (disc_instrument): {planet_raw_TAP_data.get('disc_instrument')}, Selected: {discovery_facility}")

        discovery_telescope = find_key_insensitive(planet_raw_TAP_data, "disc_telescope")
        discovery_telescope = _display_text(discovery_telescope)
        logger.debug(f"Planet {planet_name_for_log}: Discovery Telescope - NASA (disc_telescope): {planet_raw_TAP_data.get('disc_telescope')}, Selected: {discovery_telescope}")

        # Add coordinates data
        x_pixel_ra = find_key_insensitive(planet_raw_TAP_data, "S_RA")
        if x_pixel_ra is None or pd.isna(x_pixel_ra) or str(x_pixel_ra).strip().lower() == "n/a":
            x_pixel_ra = find_key_insensitive(planet_raw_TAP_data, "ra")
        x_pixel_ra = x_pixel_ra if x_pixel_ra is not None and not pd.isna(x_pixel_ra) and str(x_pixel_ra).strip().lower() != "n/a" else "N/A"

        y_pixel_dec = find_key_insensitive(planet_raw_TAP_data, "S_DEC")
        if y_pixel_dec is None or pd.isna(y_pixel_dec) or str(y_pixel_dec).strip().lower() == "n/a":
            y_pixel_dec = find_key_insensitive(planet_raw_TAP_data, "dec")
        y_pixel_dec = y_pixel_dec if y_pixel_dec is not None and not pd.isna(y_pixel_dec) and str(y_pixel_dec).strip().lower() != "n/a" else "N/A"

        right_ascension = find_key_insensitive(planet_raw_TAP_data, "S_RA_STR")
        if right_ascension is None or pd.isna(right_ascension) or str(right_ascension).strip().lower() == "n/a":
            right_ascension = find_key_insensitive(planet_raw_TAP_data, "rastr")
        right_ascension = _display_text(right_ascension)

        declination = find_key_insensitive(planet_raw_TAP_data, "S_DEC_STR")
        if declination is None or pd.isna(declination) or str(declination).strip().lower() == "n/a":
            declination = find_key_insensitive(planet_raw_TAP_data, "decstr")
        declination = _display_text(declination)

        # Prepare star info for template
        star_info = {
            "temperature_k": _positive_display(planet_raw_TAP_data.get("st_teff"), ".0f"),
            "radius_solar": _positive_display(planet_raw_TAP_data.get("st_rad")),
            "mass_solar": _positive_display(planet_raw_TAP_data.get("st_mass")),
            "luminosity_log_solar": _finite_display(planet_raw_TAP_data.get("st_lum")),
            "age_gyr": _positive_display(planet_raw_TAP_data.get("st_age")),
            "metallicity_dex": _metallicity_display(planet_raw_TAP_data),
            "constellation": _display_text(
                find_key_insensitive(planet_raw_TAP_data, "S_CONSTELLATION"))
        }
        sy_dist_pc = planet_raw_TAP_data.get("sy_dist")
        if pd.notna(sy_dist_pc):
            try:
                _dist_pc = float(str(sy_dist_pc).replace(",", "."))
                if not math.isfinite(_dist_pc) or _dist_pc < 0:
                    raise ValueError("invalid distance")
                star_info["distance_ly"] = f"{_dist_pc * 3.26156:.2f}"
            except (ValueError, TypeError):
                star_info["distance_ly"] = "N/A"
        else:
            star_info["distance_ly"] = "N/A"

        _mass_for_display = _mass_earth_or_none(planet_raw_TAP_data)

        # Prepare final data for template
        data_for_template = {
            "planet_name": _display_text(
                planet_raw_TAP_data.get("pl_name"), "Unknown Planet"),
            "classification": _display_text(classification_text),
            "star_type": _display_text(planet_raw_TAP_data.get("st_spectype")),
            "distance_light_years": distance_ly_str,
            "equilibrium_temp_k": _positive_display(planet_raw_TAP_data.get("pl_eqt"), ".0f"),
            "planet_radius_earth": _positive_display(planet_raw_TAP_data.get("pl_rade")),
            "planet_mass_earth": _positive_display(_mass_for_display),
            "planet_density_gcm3": _positive_display(planet_raw_TAP_data.get("pl_dens")),
            "surface_gravity_g": surface_gravity_value_str,
            "orbital_period_days": _positive_display(planet_raw_TAP_data.get("pl_orbper")),
            "semi_major_axis_au": _positive_display(planet_raw_TAP_data.get("pl_orbsmax")),
            "eccentricity": _nonnegative_display(planet_raw_TAP_data.get("pl_orbeccen")),
            "travel_curiosities": travel_details,
            "habitable_zone_description": hz_description,
            "scores": scores_for_template,
            "sephi_scores": sephi_scores_for_template,
            "astrobiology": astrobiology,
            "star_info": star_info,
            "magnetic_activity_score": enriched_details.get("magnetic_activity_score", 0.0),
            "presence_of_moons_score": enriched_details.get("presence_of_moons_score", 0.0),
            "atmosphere_potential_desc": _display_text(enriched_details.get("atmosphere_potential_desc")),
            "liquid_water_potential_desc": _display_text(enriched_details.get("liquid_water_potential_desc")),
            "magnetic_activity_desc": _display_text(enriched_details.get("magnetic_activity_desc")),
            "presence_of_moons_desc": _display_text(enriched_details.get("presence_of_moons_desc")),
            "discovery_method": discovery_method,
            "discovery_year": discovery_year,
            "discovery_facility": discovery_facility,
            "discovery_telescope": discovery_telescope,
            "x_pixel_ra": _finite_display(x_pixel_ra, ".5f"),
            "y_pixel_dec": _finite_display(y_pixel_dec, ".5f"),
            "right_ascension": right_ascension,
            "declination": declination
        }

        processed_data_list.append(data_for_template)

    if not processed_data_list:
        logger.warning("No data processed for summary/combined report (processed_data_list is empty).")
        return []

    debug_output_path = os.path.join(output_dir, "debug_output_processed_planets_data.json")
    try:
        with open(debug_output_path, "w", encoding="utf-8") as f_debug:
            json.dump(processed_data_list, f_debug, indent=2, default=str)
        logger.info(f"Saved processed_planets_data for debugging to {debug_output_path}")
    except Exception as e_debug:
        logger.error(f"Could not save processed_planets_data for debugging: {e_debug}")

    return processed_data_list


def generate_summary_report_html(all_planets_report_data, template_env, output_dir):
    """Generates a summary HTML report for multiple planets.

    Uses the `_prepare_data_for_aggregated_reports` function to process the input data
    and then renders it using the "summary_template.html" Jinja2 template.
    If an error occurs during generation, it attempts to create an error report.

    Args:
        all_planets_report_data (list): A list of dictionaries, each containing
                                        processed data for a single planet.
        template_env (jinja2.Environment): The Jinja2 template environment.
        output_dir (str): The directory where the HTML report will be saved.

    Returns:
        str or None: The full path to the generated summary HTML report file.
                     Returns path to an error report if main generation fails,
                     or None if error report also fails.
    """
    logger = logging.getLogger(__name__)

    # Function to ensure the output directory exists
    def ensure_dir(directory):
        if not os.path.exists(directory):
            os.makedirs(directory)
            logger.info(f"Created directory: {directory}")

    ensure_dir(output_dir)
    report_filename = "summary_report.html"
    full_report_path = os.path.join(output_dir, report_filename)
    logger.info(f"Generating summary report to {full_report_path}")

    try:
        template = template_env.get_template("summary_template.html")

        # Use the corrected version of the data preparation function
        processed_planets_data = _prepare_data_for_aggregated_reports(all_planets_report_data, output_dir)

        if not processed_planets_data:
            logger.warning("No processed data available for summary report. Creating empty report.")
            # Create an empty report instead of returning None
            processed_planets_data = []

        radar_filename = plot_index_radar(
            all_planets_report_data, os.path.join(output_dir, "charts"))
        esi_histogram_filename = plot_esi_histogram_comparison(
            all_planets_report_data, os.path.join(output_dir, "charts"))
        context = {"all_planets_data": processed_planets_data,
                   "radar_plot": (f"charts/{radar_filename}"
                                  if radar_filename else None),
                   "esi_histogram_plot": (
                       f"charts/{esi_histogram_filename}"
                       if esi_histogram_filename else None),
                   "datetime": datetime}
        html_content = template.render(context)

        with open(full_report_path, "w", encoding="utf-8") as f:
            f.write(html_content)

        logger.info(f"Summary report saved to {full_report_path}")
        return full_report_path

    except Exception as e:
        logger.error(f"Error generating summary report: {e}", exc_info=True)
        import traceback
        traceback.print_exc()

        # Create an error report instead of returning None
        try:
            error_html = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <title>Summary Report Error</title>
                <style>
                    body {{ font-family: Arial, sans-serif; margin: 20px; }}
                    .error {{ color: red; background-color: #ffeeee; padding: 10px; border-radius: 5px; }}
                </style>
            </head>
            <body>
                <h1>Summary Report Error</h1>
                <div class="error">
                    <p>An error occurred while generating the summary report:</p>
                    <pre>{str(e)}</pre>
                </div>
                <p>Please try again or contact support if the problem persists.</p>
                <p>Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
            </body>
            </html>
            """
            with open(full_report_path, "w", encoding="utf-8") as f:
                f.write(error_html)
            logger.info(f"Error summary report saved to {full_report_path}")
            return full_report_path
        except Exception as e2:
            logger.error(f"Failed to create error report: {e2}")
            return None


def generate_combined_report_html(all_planets_report_data, template_env, output_dir):
    """Generates a combined HTML report providing detailed comparisons for multiple planets.

    Similar to the summary report, it uses `_prepare_data_for_aggregated_reports`
    to process input data and then renders it using the "combined_template.html"
    Jinja2 template.
    If an error occurs, it attempts to create an error report.

    Args:
        all_planets_report_data (list): A list of dictionaries, each containing
                                        processed data for a single planet.
        template_env (jinja2.Environment): The Jinja2 template environment.
        output_dir (str): The directory where the HTML report will be saved.

    Returns:
        str or None: The full path to the generated combined HTML report file.
                     Returns path to an error report if main generation fails,
                     or None if error report also fails.
    """
    logger = logging.getLogger(__name__)

    # Function to ensure the output directory exists
    def ensure_dir(directory):
        if not os.path.exists(directory):
            os.makedirs(directory)
            logger.info(f"Created directory: {directory}")

    ensure_dir(output_dir)
    report_filename = "combined_report.html"
    full_report_path = os.path.join(output_dir, report_filename)
    logger.info(f"Generating combined report to {full_report_path}")

    try:
        template = template_env.get_template("combined_template.html")

        # Use the corrected version of the data preparation function
        processed_planets_data = _prepare_data_for_aggregated_reports(all_planets_report_data, output_dir)

        if not processed_planets_data:
            logger.warning("No processed data available for combined report. Creating empty report.")
            # Create an empty report instead of returning None
            processed_planets_data = []

        radar_filename = plot_index_radar(
            all_planets_report_data, os.path.join(output_dir, "charts"))
        esi_histogram_filename = plot_esi_histogram_comparison(
            all_planets_report_data, os.path.join(output_dir, "charts"))
        context = {"all_planets_data": processed_planets_data,
                   "radar_plot": (f"charts/{radar_filename}"
                                  if radar_filename else None),
                   "esi_histogram_plot": (
                       f"charts/{esi_histogram_filename}"
                       if esi_histogram_filename else None),
                   "datetime": datetime}
        html_content = template.render(context)

        with open(full_report_path, "w", encoding="utf-8") as f:
            f.write(html_content)

        logger.info(f"Combined report saved to {full_report_path}")
        return full_report_path

    except Exception as e:
        logger.error(f"Error generating combined report: {e}", exc_info=True)
        import traceback
        traceback.print_exc()

        # Create an error report instead of returning None
        try:
            error_html = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <title>Combined Report Error</title>
                <style>
                    body {{ font-family: Arial, sans-serif; margin: 20px; }}
                    .error {{ color: red; background-color: #ffeeee; padding: 10px; border-radius: 5px; }}
                </style>
            </head>
            <body>
                <h1>Combined Report Error</h1>
                <div class="error">
                    <p>An error occurred while generating the combined report:</p>
                    <pre>{str(e)}</pre>
                </div>
                <p>Please try again or contact support if the problem persists.</p>
                <p>Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
            </body>
            </html>
            """
            with open(full_report_path, "w", encoding="utf-8") as f:
                f.write(error_html)
            logger.info(f"Error combined report saved to {full_report_path}")
            return full_report_path
        except Exception as e2:
            logger.error(f"Failed to create error report: {e2}")
            return None


if __name__ == "__main__":
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    templates_dir = os.path.join(project_root, "app", "templates")

    if not os.path.exists(templates_dir):
        templates_dir = os.path.join(script_dir, "..", "app", "templates")
    if not os.path.exists(templates_dir):
        templates_dir = os.path.join(script_dir, "app", "templates")
    if not os.path.exists(templates_dir):
        alt_templates_dir = os.path.join(script_dir, "templates")
        if os.path.exists(alt_templates_dir):
            templates_dir = alt_templates_dir
        else:
            logger.error(f"Could not find templates directory. Tried various paths including {alt_templates_dir}")
            exit(1)

    logger.info(f"Using templates directory: {templates_dir}")
    template_env = Environment(loader=FileSystemLoader(templates_dir), autoescape=select_autoescape(["html", "xml"]))  # Added autoescape
    test_output_dir = os.path.join(script_dir, "test_reports_output")
    ensure_dir(test_output_dir)

    # Dummy data structure should mimic what routes.py passes to generate_summary/combined_report_html
    # which is a list of `processed_result` dicts from `process_planet_data`
    dummy_all_planets_data_from_routes = [
        {
            # This inner structure should match the output of `process_planet_data`
            "planet_data_dict": {
                "pl_name": "Test Planet Alpha", "hostname": "Test Star A", "st_spectype": "G2V",
                "sy_dist": 10.0, "st_teff": 5800, "st_rad": 1.0, "st_lum": 0.0,
                "pl_orbsmax": 1.0, "pl_orbper": 365.0, "pl_orbeccen": 0.01, "pl_orbincl": 90.0,
                "pl_rade": 1.0, "pl_masse": 1.0, "pl_dens": 5.51, "pl_eqt": 288, "pl_grav": 1.0,
                "classification_final_display": "Mesoplanet", "pl_name_display": "Test Planet Alpha"
            },
            "scores_for_report": {  # This key is used by _prepare_data_for_aggregated_reports (stable version)
                "ESI": (85.0, get_color_for_percentage(85.0), "High Earth Similarity"),
                "PHI": (70.0, get_color_for_percentage(70.0), "Moderate PHI"),
                "SPH": (75.0, get_color_for_percentage(75.0), "Good SPH"),
                "Habitability Score": (9200.0, get_color_for_percentage(92.0), "Very Habitable (Test Inflated)"),  # Test inflated score
                "Host Star Type": (100.0, get_color_for_percentage(100.0), "G-type Star"),
                "System Age": (80.0, get_color_for_percentage(80.0), "Optimal Age"),
                "Stellar Activity": (70.0, get_color_for_percentage(70.0), "Low Activity"),
                "Orbital Eccentricity": (95.0, get_color_for_percentage(95.0), "Near Circular"),
                "Atmosphere Potential": (75.0, get_color_for_percentage(75.0), "Good Potential"),
                "Liquid Water Potential": (88.0, get_color_for_percentage(88.0), "High Potential"),
                "Magnetic Activity": (60.0, get_color_for_percentage(60.0), "Moderate Field"),
                "Presence of Moons": (50.0, get_color_for_percentage(50.0), "Possible Moons (Placeholder)"),
                "Habitable Zone Position": (90.0, get_color_for_percentage(90.0), "Well within HZ"),
                "Size": (98.0, get_color_for_percentage(98.0), "Earth-sized"),
                "Density": (96.0, get_color_for_percentage(96.0), "Earth-like Density"),
                "Mass": (97.0, get_color_for_percentage(97.0), "Earth-like Mass"),
                "Star Metallicity": (70.0, get_color_for_percentage(70.0), "Solar Metallicity")
            },
            "sephi_scores_for_report": {  # This key is used by _prepare_data_for_aggregated_reports (stable version)
                "SEPHI": (80.0, get_color_for_percentage(80.0), "High SEPHI"),
                "L1 (Surface)": (85.0, get_color_for_percentage(85.0), "L1 Desc"),
                "L2 (Escape Velocity)": (75.0, get_color_for_percentage(75.0), "L2 Desc"),
                "L3 (Habitable Zone)": (90.0, get_color_for_percentage(90.0), "L3 Desc"),
                "L4 (Magnetic Field)": (70.0, get_color_for_percentage(70.0), "L4 Desc")
            },
            "hz_data_tuple": (0.8, 0.9, 1.5, 1.6, "In Conservative Habitable Zone"),
            # Other keys from process_planet_data like pl_name_display, classification_final_display etc.
            # are often directly within planet_data_dict or at the top level of processed_result.
            # For this test, we assume they are accessible as needed or within planet_data_dict.
        },
        {
            "planet_data_dict": {
                "pl_name": "Test Planet Beta", "hostname": "Test Star B", "st_spectype": "M5V",
                "sy_dist": 50.0, "st_teff": 3200, "st_rad": 0.5, "st_lum": -1.5,
                "pl_orbsmax": 0.1, "pl_orbper": 10.0, "pl_orbeccen": 0.2, "pl_orbincl": 89.5,
                "pl_rade": 1.5, "pl_masse": 3.0, "pl_dens": 4.0, "pl_eqt": 200, "pl_grav": 1.2,
                "classification_final_display": "Superterran", "pl_name_display": "Test Planet Beta"
            },
            "scores_for_report": {
                "ESI": (50.0, get_color_for_percentage(50.0), "Corrected ESI Example"),
                "PHI": (40.0, get_color_for_percentage(40.0), "Low PHI"),
                "Habitability Score": (30.0, get_color_for_percentage(30.0), "Low Habitability"),
                "Host Star Type": (60.0, get_color_for_percentage(60.0), "M-type Star"),
                "System Age": (50.0, get_color_for_percentage(50.0), "Moderate Age"),
                "Presence of Moons": (10.0, get_color_for_percentage(10.0), "Unlikely Moons (Placeholder)"),
                "Size": (70.0, get_color_for_percentage(70.0), "Super-Earth size")
            },
            "sephi_scores_for_report": {
                "SEPHI": (30.0, get_color_for_percentage(30.0), "Low SEPHI"),
                "L1 (Surface)": (25.0, get_color_for_percentage(25.0), "L1 Desc Beta")
            },
            "hz_data_tuple": (0.05, 0.08, 0.15, 0.2, "Outer Edge of Optimistic HZ"),
        }
    ]

    # Test individual reports (simplified, assuming plots are handled)
    for planet_bundle_from_routes in dummy_all_planets_data_from_routes:
        planet_name_s = planet_bundle_from_routes["planet_data_dict"]["pl_name"].lower().replace(" ", "_")
        # In a real scenario, plots would be generated based on data within planet_bundle_from_routes
        dummy_plots_for_individual = {}

        generate_planet_report_html(
            planet_bundle_from_routes["planet_data_dict"],  # Pass the core planet data
            planet_bundle_from_routes["scores_for_report"],  # Pass scores
            planet_bundle_from_routes["sephi_scores_for_report"],  # Pass SEPHI scores
            dummy_plots_for_individual,
            template_env,
            test_output_dir,
            planet_name_s
        )

    summary_report_path = generate_summary_report_html(dummy_all_planets_data_from_routes, template_env, test_output_dir)
    if summary_report_path:
        logger.info(f"Test Summary report generated at: {summary_report_path}")

    combined_report_path = generate_combined_report_html(dummy_all_planets_data_from_routes, template_env, test_output_dir)
    if combined_report_path:
        logger.info(f"Test Combined report generated at: {combined_report_path}")

    logger.info("Test script finished. Check \"test_reports_output\" directory.")
