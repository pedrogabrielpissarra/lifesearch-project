"""Astrobiology Index (ABI): a separate, opt-in layer next to ESI/SPH/PHI/SEPHI.

Factors are *estimated* from data already available (NASA Exoplanet
Archive / HWC / HZGallery) with simple, documented formulas, unless the
user supplies an assumed score or the ExoAtmospheres database (IAC)
supplies a measured score from molecular detections.  Estimates never disguise themselves
as measurements: each factor carries a visible state badge
(``measured`` / ``estimated`` / ``assumed by user`` / ``no data``).

A factor with no data starts disabled (grey, outside the calculation), not
at zero.  The ABI is the plain mean of the enabled factors that have a
score, and always carries a coverage badge such as
"ABI 72.00% (based on 5 of 9 factors)".  With no enabled factor it is
"Not enough data to calculate".  ABI never feeds back into ESI, SPH, PHI
or SEPHI.
"""
import csv
import json
import logging
import math
import os

logger = logging.getLogger(__name__)

INSUFFICIENT_DATA_TEXT = "Not enough data to calculate"

# Below this many included factors the ABI rests on too little evidence to
# be highlighted as a headline score: it is shown greyed out with a
# low-coverage warning (e.g. a pulsar planet scoring 90% on 1 of 9).
LOW_COVERAGE_THRESHOLD = 3
LOW_COVERAGE_WARNING = "low coverage - interpret with caution"

# key -> label shown in the interface and in the reports
ABI_FACTORS = {
    "liquid_water": "Liquid Water Potential",
    "magnetic_activity": "Magnetic Activity / Flares",
    "atmosphere_retention": "Atmosphere Retention",
    "life_compounds": "Life Compounds (CHNOPS)",
    "tidal_locking": "Tidal Locking (freedom from)",
    "evolutionary_time": "Evolutionary Time",
    "long_term_stability": "Long-Term Stability",
    "chemical_disequilibrium": "Chemical Disequilibrium (CH4 + CO2)",
    "presence_of_moons": "Presence of Moons",
}

STATE_LABELS = {
    "measured": "measured",
    "estimated": "estimated",
    "assumed": "assumed by user",
    "no_data": "no data",
}


def _num(value):
    """Coerce to a finite float, accepting decimal commas; else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _clamp(score):
    return round(max(0.0, min(100.0, score)), 2)


def _spectral_class(planet_data):
    """First letter of the spectral type, or inferred from Teff."""
    spectype = planet_data.get("st_spectype")
    if isinstance(spectype, str) and spectype.strip():
        letter = spectype.strip()[0].upper()
        if letter in "OBAFGKM":
            return letter
    teff = _num(planet_data.get("st_teff"))
    if teff is None or teff <= 0:
        return None
    for limit, letter in ((30000, "O"), (10000, "B"), (7500, "A"),
                          (6000, "F"), (5200, "G"), (3700, "K")):
        if teff >= limit:
            return letter
    return "M"


# --- Individual factor estimates (simple, documented formulas) ---

def _estimate_liquid_water(data):
    temp = _num(data.get("pl_eqt"))
    if temp is None:
        insol = _num(data.get("pl_insol"))
        if insol is not None and insol > 0:
            # Equilibrium-temperature proxy from insolation (Earth = 255 K).
            temp = 255.0 * insol ** 0.25
    if temp is None or temp <= 0:
        return None, "needs equilibrium temperature or insolation"
    score = 100.0 - abs(temp - 275.0) * 0.45
    density = _num(data.get("pl_dens"))
    if density is not None and density <= 0:
        density = None
    if density is not None:
        if 3.0 <= density <= 8.0:
            score += 5.0          # rocky body: surface water can pool
        elif density < 1.5:
            score -= 25.0         # gas giant: no surface to hold an ocean
        elif density > 10.0:
            score -= 10.0
    return _clamp(score), f"from Teq {temp:.0f} K" + (
        f" and density {density:.2f} g/cm3" if density is not None else "")


def _estimate_magnetic_activity(data):
    """High score = calm star (low flare risk for the planet)."""
    spectral = _spectral_class(data)
    age = _num(data.get("st_age"))
    if age is not None and age <= 0:
        age = None  # zero/negative age is a missing-data sentinel
    rotp = _num(data.get("st_rotp"))
    if rotp is not None and rotp <= 0:
        rotp = None
    vsin = _num(data.get("st_vsin"))
    if vsin is not None and vsin < 0:
        vsin = None
    if spectral is None and age is None and rotp is None and vsin is None:
        return None, "needs spectral type/Teff, age or stellar rotation"
    score = {"K": 90.0, "G": 85.0, "F": 65.0, "M": 55.0,
             "A": 35.0, "B": 20.0, "O": 10.0}.get(spectral, 70.0)
    basis = [f"{spectral}-type star"] if spectral else []
    if age is not None:
        if age < 0.5:
            score -= 30.0
        elif age < 1.0:
            score -= 20.0
        elif age < 2.0:
            score -= 10.0
        elif age <= 8.0:
            score += 5.0
        elif age > 10.0:
            score -= 5.0
        basis.append(f"age {age:.1f} Gyr")
    if rotp is not None and rotp > 0:
        if rotp < 5:
            score -= 30.0
        elif rotp < 10:
            score -= 20.0
        elif rotp < 20:
            score -= 5.0
        else:
            score += 5.0
        basis.append(f"rotation {rotp:.1f} d")
    elif vsin is not None and vsin >= 0:
        if vsin > 10:
            score -= 25.0
        elif vsin > 5:
            score -= 15.0
        elif vsin > 2:
            score -= 5.0
        basis.append(f"v sin i {vsin:.1f} km/s")
    return _clamp(score), "from " + ", ".join(basis)


def _estimate_atmosphere_retention(data):
    mass = _num(data.get("pl_masse"))
    radius = _num(data.get("pl_rade"))
    if mass is None or radius is None or mass <= 0 or radius <= 0:
        return None, "needs planet mass and radius"
    vesc_relative = math.sqrt(mass / radius)  # Earth = 1
    score = 45.0 + 45.0 * min(vesc_relative, 1.5) / 1.5
    temp = _num(data.get("pl_eqt"))
    if temp is not None and temp > 300:
        score -= min(40.0, (temp - 300.0) / 10.0)  # thermal escape
    return _clamp(score), f"from escape velocity {vesc_relative:.2f} x Earth" + (
        f" and Teq {temp:.0f} K" if temp is not None else "")


def _estimate_life_compounds(data):
    metallicity = _num(data.get("st_met"))
    if metallicity is None:
        return None, "needs stellar metallicity [Fe/H]"
    # Solar metallicity (0 dex) -> 90; -1 dex -> 55; +0.3 dex -> 100.
    return _clamp(90.0 + 35.0 * metallicity), \
        f"from stellar metallicity {metallicity:+.2f} dex (CHNOPS proxy)"


def _estimate_tidal_locking(data):
    """High score = probably NOT tidally locked (day/night cycle survives)."""
    period = _num(data.get("pl_orbper"))
    spectral = _spectral_class(data)
    if period is None or period <= 0 or spectral is None:
        return None, "needs orbital period and spectral type/Teff"
    if period >= 100:
        score = 95.0
    elif period >= 50:
        score = 85.0
    elif period >= 30:
        score = 70.0
    elif period >= 15:
        score = 50.0
    elif period >= 7:
        score = 35.0
    else:
        score = 20.0
    if spectral == "M":
        score -= 15.0   # close-in habitable zone around red dwarfs
    elif spectral == "K":
        score -= 5.0
    return _clamp(score), f"from orbital period {period:.1f} d around {spectral}-type star"


def _estimate_evolutionary_time(data):
    age = _num(data.get("st_age"))
    if age is None or age <= 0:
        return None, "needs system age"
    # Earth took ~4 Gyr to reach complex life; young systems score less,
    # never zero.
    if age < 0.5:
        score = 20.0
    elif age < 1.0:
        score = 40.0
    elif age < 2.0:
        score = 60.0
    elif age < 4.0:
        score = 80.0
    elif age <= 8.0:
        score = 95.0
    elif age <= 10.0:
        score = 90.0
    else:
        score = 80.0
    return _clamp(score), f"from system age {age:.1f} Gyr"


def _estimate_long_term_stability(data):
    spectral = _spectral_class(data)
    if spectral is None:
        return None, "needs spectral type or Teff"
    # K dwarfs: calm and tens of billions of years of fuel (Gabriel's thesis).
    score = {"K": 100.0, "G": 90.0, "F": 70.0, "M": 60.0,
             "A": 40.0, "B": 20.0, "O": 10.0}[spectral]
    return _clamp(score), f"from {spectral}-type host star"


def _estimate_chemical_disequilibrium(data):
    return None, "needs CH4/CO2 detections (ExoAtmospheres) or a supposed score"


def _estimate_presence_of_moons(data):
    # There is no confirmed exomoon catalog to estimate this from.  The
    # factor is assumption-only: no data, born disabled, never zero.
    return None, "no exomoon data: suppose a score or choose likely/unlikely"


_ESTIMATORS = {
    "liquid_water": _estimate_liquid_water,
    "magnetic_activity": _estimate_magnetic_activity,
    "atmosphere_retention": _estimate_atmosphere_retention,
    "life_compounds": _estimate_life_compounds,
    "tidal_locking": _estimate_tidal_locking,
    "evolutionary_time": _estimate_evolutionary_time,
    "long_term_stability": _estimate_long_term_stability,
    "chemical_disequilibrium": _estimate_chemical_disequilibrium,
    "presence_of_moons": _estimate_presence_of_moons,
}

# --- ExoAtmospheres (IAC) measured detections ---
# Snapshot of the public CSV export
# (https://research.iac.es/proyecto/muscat/exoatm/export), cached in the
# repo as data/exoatmospheres.csv.  Coverage is small (~140 planets with
# atmospheric observations): no detection means no data, never zero.
_EXOATM_PATH = os.path.join(os.path.dirname(__file__), "data",
                            "exoatmospheres.csv")
_exoatm_cache = None

# Molecules that count as life-essential compound evidence (CHNOPS carriers).
_CHNOPS_MOLECULES = {"H2O", "CH4", "CO2", "CO", "NH3", "HCN", "H2S",
                     "SO2", "DMS", "DMDS", "O2", "O3"}


def _normalize_planet_name(name):
    return "".join(c for c in str(name or "").lower() if c.isalnum())


def load_exoatmospheres_detections(path=None):
    """Return {normalized_planet: {molecule: [references]}} for detections."""
    global _exoatm_cache
    if path is None and _exoatm_cache is not None:
        return _exoatm_cache
    detections = {}
    try:
        with open(path or _EXOATM_PATH, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if (row.get("status") or "").strip() != "Detection":
                    continue
                planet = _normalize_planet_name(row.get("planet"))
                molecule = (row.get("molecule") or "").strip()
                if not planet or not molecule:
                    continue
                refs = detections.setdefault(planet, {}).setdefault(molecule, [])
                ref = (row.get("reference") or "").strip()
                if ref and ref not in refs:
                    refs.append(ref)
    except OSError as exc:  # pragma: no cover - missing snapshot
        logger.warning("ExoAtmospheres snapshot unavailable: %s", exc)
    if path is None:
        _exoatm_cache = detections
    return detections


def exoatmospheres_measured_scores(planet_name, detections=None):
    """Measured ABI factor scores from ExoAtmospheres detections.

    Returns {} when the planet has no recorded detections (no data).
    Life Compounds scores the share of CHNOPS-carrier molecules detected;
    Chemical Disequilibrium is 100 when CH4 and CO2 are both detected
    (potential biosignature pair), 50 when only one of them is, and
    absent otherwise.
    """
    if detections is None:
        detections = load_exoatmospheres_detections()
    found = detections.get(_normalize_planet_name(planet_name)) or {}
    if not found:
        return {}
    scores = {}
    chnops = sorted(set(found) & _CHNOPS_MOLECULES)
    if chnops:
        refs = sorted({r for m in chnops for r in found[m]})
        scores["life_compounds"] = {
            "score": _clamp(40.0 + 15.0 * len(chnops)),
            "basis": ("detected " + ", ".join(chnops) +
                      " (ExoAtmospheres; ref. " + ", ".join(refs[:3]) + ")"),
        }
    has_ch4, has_co2 = "CH4" in found, "CO2" in found
    if has_ch4 or has_co2:
        pair = [m for m in ("CH4", "CO2") if m in found]
        refs = sorted({r for m in pair for r in found[m]})
        scores["chemical_disequilibrium"] = {
            "score": 100.0 if (has_ch4 and has_co2) else 50.0,
            "basis": ("detected " + " + ".join(pair) +
                      (" together: potential biosignature pair"
                       if has_ch4 and has_co2 else " only") +
                      " (ExoAtmospheres; ref. " + ", ".join(refs[:3]) + ")"),
        }
    return scores



def sanitize_abi_config(raw):
    """Normalize user ABI configuration; invalid entries are dropped.

    Accepted shapes (per planet)::
        {"enabled": {"liquid_water": false, ...},
         "assumed": {"liquid_water": 80, ...}}
    or {"liquid_water": {"enabled": true, "assumed_score": 80}, ...}
    Returns {"enabled": {...}, "assumed": {...}} with known factors only.
    """
    enabled, assumed = {}, {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            return {"enabled": enabled, "assumed": assumed}
    if not isinstance(raw, dict):
        return {"enabled": enabled, "assumed": assumed}

    def _take_enabled(key, value):
        if key in ABI_FACTORS and isinstance(value, bool):
            enabled[key] = value

    def _take_assumed(key, value):
        # Presence of Moons can be supposed qualitatively.  The words map
        # to transparent scores and are still labelled assumed by user.
        if key == "presence_of_moons" and isinstance(value, str):
            choice = value.strip().lower()
            if choice in ("likely", "unlikely"):
                assumed[key] = 85.0 if choice == "likely" else 15.0
                return
        score = _num(value)
        if key in ABI_FACTORS and score is not None:
            assumed[key] = _clamp(score)

    for key, value in (raw.get("enabled") or {}).items() \
            if isinstance(raw.get("enabled"), dict) else []:
        _take_enabled(key, value)
    for key, value in (raw.get("assumed") or {}).items() \
            if isinstance(raw.get("assumed"), dict) else []:
        _take_assumed(key, value)
    for key, value in raw.items():
        if key in ABI_FACTORS and isinstance(value, dict):
            _take_enabled(key, value.get("enabled"))
            _take_assumed(key, value.get("assumed_score", value.get("assumed")))
    return {"enabled": enabled, "assumed": assumed}


def calculate_abi(planet_data, config=None):
    """Calculate the Astrobiology Index for one planet.

    Args:
        planet_data: merged planet/star parameters.  May carry
            ``abi_measured_scores`` ({factor: score} or
            {factor: {"score": s, "basis": text}}); when absent, measured
            scores are looked up in the ExoAtmospheres snapshot by
            ``pl_name``.
        config: user configuration (see :func:`sanitize_abi_config`):
            per-factor "include in calculation" toggles and assumed scores.
            A factor with no data starts disabled; an assumed score enables
            it unless the user explicitly toggled it off.

    Returns:
        dict with ``score`` (float or None), ``display``, ``coverage``
        ("based on X of 9 factors"), ``enabled_count``, ``total_factors``
        and ``factors``: a list of per-factor dicts with key, label, score,
        state, state_label, enabled, included and basis.
    """
    data = planet_data if isinstance(planet_data, dict) else {}
    config = sanitize_abi_config(config)
    measured = data.get("abi_measured_scores")
    if not isinstance(measured, dict):
        measured = exoatmospheres_measured_scores(data.get("pl_name"))

    factors = []
    for key, label in ABI_FACTORS.items():
        if key in config["assumed"]:
            score, state, basis = config["assumed"][key], "assumed", "value supposed by the user"
        elif _num(measured.get(key).get("score")
                   if isinstance(measured.get(key), dict)
                   else measured.get(key)) is not None:
            entry = measured[key]
            if isinstance(entry, dict):
                score = _clamp(_num(entry.get("score")))
                basis = entry.get("basis") or "measured data (ExoAtmospheres)"
            else:
                score, basis = _clamp(_num(entry)), "measured data"
            state = "measured"
        else:
            score, basis = _ESTIMATORS[key](data)
            state = "estimated" if score is not None else "no_data"
        # No data -> born disabled; anything with a score -> born enabled.
        enabled = config["enabled"].get(key, score is not None)
        factors.append({
            "key": key,
            "label": label,
            "score": score,
            "state": state,
            "state_label": STATE_LABELS[state],
            "enabled": bool(enabled),
            "included": bool(enabled and score is not None),
            "basis": basis,
            "display": (f"{score:.2f}% ({STATE_LABELS[state]})"
                        if score is not None else INSUFFICIENT_DATA_TEXT),
        })

    included = [f["score"] for f in factors if f["included"]]
    score = round(sum(included) / len(included), 2) if included else None
    coverage = f"based on {len(included)} of {len(factors)} factors"
    low_coverage = score is not None and len(included) < LOW_COVERAGE_THRESHOLD
    return {
        "score": score,
        "display": (f"{score:.2f}% ({coverage}"
                    + ("; low coverage)" if low_coverage else ")")
                    if score is not None else INSUFFICIENT_DATA_TEXT),
        "coverage": coverage,
        "low_coverage": low_coverage,
        "coverage_warning": LOW_COVERAGE_WARNING if low_coverage else "",
        "enabled_count": len(included),
        "total_factors": len(factors),
        "factors": factors,
    }
