"""Deterministic fire-spread / danger-zone estimation.

Phase 4 — DECISION-SUPPORT PROTOTYPE. This is NOT a certified wildfire
propagation model. The outputs are ESTIMATES clearly labelled PREDICTED /
ESTIMATED, and the polygon is NOT an official evacuation boundary.

Methodology (selected from the available dataset):
  * A deterministic vector/wind-driven ellipse model. There is insufficient
    real, time-ordered spread data in the repository to train or validate a
    supervised ML spread model, so a simple, transparent, geodetically
    sensible rule set is used instead. Probabilities are never fabricated
    (e.g. no "92% spread accuracy").

  * Spread from a point source is modelled as an ellipse centred on the
    fire point. With valid wind, the ellipse's major axis aligns with the
    wind direction the fire is pushed toward; with zero or missing wind, the
    ellipse degenerates to a circle (isotropic spread).

  * Missing environmental inputs are NEVER silently treated as real
    observations. Each missing value falls back to a documented neutral
    default and emits a warning + assumption entry.

  * Spatial flattening uses an equal-degree local approximation; the danger
    zone is expressed in GeoJSON [lng, lat] so it can be rendered as a
    Leaflet overlay later. No haversine is duplicated here — geographic
    distance utilities live in app.services.geo.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from app.models.fire_spread import SpreadInput, SpreadResult
from app.services.geo import validate_coordinates

# Model/algorithm identity.
MODEL_VERSION = "spread-vector-v1"

# Deterministic constants (heuristics for a decision-support prototype —
# NOT validated burn rates).
BASE_RATE_KMH = 0.5          # calm, neutral-fuel base advance rate
WIND_SPEED_SCALE_KMH = 25.0  # wind speed that doubles base rate
MAX_WIND_SPEED_KMH = 80.0    # caps the wind influence (surface wind data)
MAX_ELAPSED_HOURS = 48.0     # ceiling on the projection window
DEFAULT_ELAPSED_HOURS = 1.0  # neutral look-ahead when no timestamp is usable
AZIMUTHAL_STEPS = 32         # polygon vertices (>= 4 for a valid GeoJSON ring)

# Fuel label heuristics (qualitative, from zone vegetation labels present in
# the repo: "Dry", "Very Dry", "Moderate", "Moist", ...). Never an accuracy
# claim; only a mild modifier on top of the base rate.
FUEL_MULTIPLIER = {
    "dry": 1.30,
    "very dry": 1.45,
    "moderate": 1.0,
    "moist": 0.80,
}


class SpreadInputError(ValueError):
    """Raised when a spread request cannot be evaluated safely."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_float(value, name: str) -> float:
    """Coerce an optional numeric input; ValueError on non-numeric."""
    if value is None:
        raise SpreadInputError(f"{name} is required but missing or non-numeric")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise SpreadInputError(f"{name} must be a number, got {value!r}") from exc


def _bearing_to_unit_vector(bearing_deg: float) -> Tuple[float, float]:
    """Compass bearing -> unit (x=east, y=north) vector."""
    rad = math.radians((bearing_deg + 360.0) % 360.0)
    return math.sin(rad), math.cos(rad)


def _azimuth_to_unit_vector(azimuth_deg: float) -> Tuple[float, float]:
    """Meteorological wind FROM bearing -> unit vector the wind pushes toward."""
    return _bearing_to_unit_vector((azimuth_deg + 180.0) % 360.0)


def _looks_dry(vegetation: Optional[str]) -> Optional[bool]:
    """Qualitative fuel dryness from a vegetation label. None = unknown."""
    if not vegetation:
        return None
    token = vegetation.strip().lower()
    match = None
    for key, multiplier in FUEL_MULTIPLIER.items():
        if key in token:
            match = multiplier
            break
    if match is None:
        return None
    return match > 1.0


def _wind_multiplier(wind_speed_kmh: float, warnings: List[str]) -> float:
    """Deterministic wind influence on forward spread rate."""
    if wind_speed_kmh <= 0.0:
        return 1.0
    return 1.0 + (wind_speed_kmh / WIND_SPEED_SCALE_KMH)


def _ellipse_point(
    cx_lat: float,
    cx_lng: float,
    downwind_rad: float,
    semi_major_km: float,
    semi_minor_km: float,
    angle_deg: float,
) -> Tuple[float, float]:
    """One point on the rotated ellipse, as (lat, lng).

    Equal-degree local approximation: 1 degree latitude ≈ 110.574 km and
    1 degree longitude ≈ 111.320 * cos(lat) km. Deterministic and simple;
    documented as an approximation in uncertainties.
    """
    rad = math.radians(angle_deg)
    x = semi_major_km * math.cos(rad)  # local km along the major axis
    y = semi_minor_km * math.sin(rad)  # local km along the minor axis

    rot_c = math.cos(downwind_rad)
    rot_s = math.sin(downwind_rad)
    east_km = x * rot_c - y * rot_s
    north_km = x * rot_s + y * rot_c

    KM_PER_DEG_LAT = 110.574
    km_per_deg_lng = 111.320 * math.cos(math.radians(cx_lat)) or 111.320
    return cx_lat + north_km / KM_PER_DEG_LAT, cx_lng + east_km / km_per_deg_lng


def _build_polygon(
    lat: float,
    lng: float,
    downwind_rad: float,
    semi_major_km: float,
    semi_minor_km: float,
) -> Dict:
    """GeoJSON Polygon with its first ring point repeated (valid ring)."""
    ring: List[List[float]] = []
    for i in range(AZIMUTHAL_STEPS):
        angle_deg = i * (360.0 / AZIMUTHAL_STEPS)
        plat, plng = _ellipse_point(
            lat, lng, downwind_rad, semi_major_km, semi_minor_km, angle_deg
        )
        ring.append([round(plng, 6), round(plat, 6)])
    ring.append(list(ring[0]))  # close the ring
    return {"type": "Polygon", "coordinates": [ring]}


def predict_spread(input_: SpreadInput, *, now: Optional[datetime] = None) -> SpreadResult:
    """Deterministic, repeatable fire-spread estimate.

    Raises SpreadInputError for invalid coordinates / non-numeric inputs.
    Everything else (missing wind, missing env, extreme values) degrades with
    warnings and documented neutral fallbacks.
    """
    now = now or _now()

    # --- coordinates (reuse the shared validator; no duplicated ranges) ----
    try:
        validate_coordinates(input_.latitude, input_.longitude)
    except ValueError as exc:
        raise SpreadInputError(str(exc)) from exc
    lat = float(input_.latitude)
    lng = float(input_.longitude)

    warnings: List[str] = []
    assumptions: List[str] = [
        "PREDICTED / ESTIMATED spread; not a validated wildfire propagation model.",
        "The polygon is a decision-support danger zone, NOT an official evacuation boundary.",
        f"Algorithm: deterministic vector/ellipse model, version {MODEL_VERSION}.",
    ]
    input_metadata: Dict = {
        "provided": {
            "latitude": lat,
            "longitude": lng,
            "eventTime": input_.event_time.isoformat() if input_.event_time else None,
            "elapsedHours": input_.elapsed_hours,
            "windSpeedKmh": input_.wind_speed_kmh,
            "windDirectionFromDegrees": input_.wind_direction_from_degrees,
            "temperatureC": input_.temperature_c,
            "humidityPercent": input_.humidity_percent,
            "vegetation": input_.vegetation,
            "terrainNote": input_.terrain_note,
        },
        "defaults": {},
    }

    # --- elapsed time -------------------------------------------------------
    elapsed_hours: float
    if input_.elapsed_hours is not None:
        elapsed_hours = _clean_float(input_.elapsed_hours, "elapsedHours")
        if elapsed_hours < 0:
            raise SpreadInputError("elapsedHours must not be negative")
    elif input_.event_time is not None:
        event_time = input_.event_time
        if event_time.tzinfo is None:
            event_time = event_time.replace(tzinfo=timezone.utc)
        elapsed_hours = max(0.0, (now - event_time).total_seconds() / 3600.0)
        input_metadata["defaults"]["elapsedHours"] = "computed from eventTime vs server now"
    else:
        elapsed_hours = DEFAULT_ELAPSED_HOURS
        input_metadata["defaults"]["elapsedHours"] = (
            f"neither eventTime nor elapsedHours provided; used {DEFAULT_ELAPSED_HOURS}"
        )
        warnings.append(
            "No event timestamp / elapsed hours provided; assumed a neutral "
            f"{DEFAULT_ELAPSED_HOURS}h look-ahead window."
        )

    if elapsed_hours <= 0.0:
        elapsed_hours = DEFAULT_ELAPSED_HOURS
        input_metadata["defaults"]["elapsedHours"] = "clamped to positive minimum"
        warnings.append("Elapsed time resolved to zero; clamped to a safe positive window.")

    if elapsed_hours > MAX_ELAPSED_HOURS:
        warnings.append(
            f"Elapsed projection window {elapsed_hours:.1f}h exceeds the "
            f"{MAX_ELAPSED_HOURS}h ceiling; capped."
        )
        elapsed_hours = MAX_ELAPSED_HOURS

    # --- wind ---------------------------------------------------------------
    wind_speed_kmh: Optional[float] = None
    if input_.wind_speed_kmh is not None:
        wind_speed_kmh = _clean_float(input_.wind_speed_kmh, "windSpeedKmh")
        if wind_speed_kmh < 0:
            warnings.append("Negative wind speed treated as zero wind.")
            wind_speed_kmh = 0.0
        elif wind_speed_kmh > MAX_WIND_SPEED_KMH:
            warnings.append(
                f"Wind speed {wind_speed_kmh:.0f} km/h exceeds the "
                f"{MAX_WIND_SPEED_KMH} km/h surface-wind cap; extreme value capped."
            )
            wind_speed_kmh = MAX_WIND_SPEED_KMH

    wind_dir_from: Optional[float] = None
    if input_.wind_direction_from_degrees is not None:
        wind_dir_from = _clean_float(
            input_.wind_direction_from_degrees, "windDirectionFromDegrees"
        )
        # Normalize into [0,360); invalid out-of-range values get a warning.
        if not (0.0 <= wind_dir_from <= 360.0):
            warnings.append(
                f"Wind direction {wind_dir_from!r} outside [0,360]; normalized."
            )
        wind_dir_from = (wind_dir_from + 360.0) % 360.0

    # --- fuel / dryness -----------------------------------------------------
    fuel_mult = 1.0
    if input_.vegetation:
        token = input_.vegetation.strip().lower()
        matched = False
        for key, mult in FUEL_MULTIPLIER.items():
            if key in token:
                fuel_mult = mult
                matched = True
                break
        if not matched:
            warnings.append(
                f"Vegetation label {input_.vegetation!r} is not a known fuel "
                "class; treated as neutral."
            )
            input_metadata["defaults"]["fuelMultiplier"] = "unknown label -> 1.0"
        else:
            input_metadata["provided"]["fuelMultiplier"] = fuel_mult
    else:
        warnings.append("No vegetation/fuel information provided; neutral fuel assumed.")
        input_metadata["defaults"]["fuelMultiplier"] = "missing -> 1.0"

    # Optional temperature/humidity dryness nuance (neutral when missing).
    dryness_adjust = 1.0
    if input_.temperature_c is not None and input_.humidity_percent is not None:
        temp = _clean_float(input_.temperature_c, "temperatureC")
        hum = _clean_float(input_.humidity_percent, "humidityPercent")
        if temp <= 10.0 or hum >= 90.0:
            dryness_adjust = 0.80
            input_metadata["provided"]["drynessAdjust"] = "cool/moist -> 0.80"
        elif temp >= 40.0 or hum <= 15.0:
            dryness_adjust = 1.25
            input_metadata["provided"]["drynessAdjust"] = "hot/arid -> 1.25"
    elif input_.temperature_c is not None or input_.humidity_percent is not None:
        warnings.append(
            "Only one of temperature/humidity provided; dryness nuance left neutral."
        )
        input_metadata["defaults"]["drynessAdjust"] = "partial env data -> 1.0"
    else:
        input_metadata["defaults"]["drynessAdjust"] = "missing env -> 1.0"

    # --- wind multiplier & geometry ----------------------------------------
    use_wind = wind_speed_kmh is not None and wind_speed_kmh > 0.0
    wind_mult = _wind_multiplier(wind_speed_kmh or 0.0, warnings) if use_wind else 1.0

    forward_km = BASE_RATE_KMH * elapsed_hours * wind_mult * fuel_mult * dryness_adjust

    # Ellipse: major axis along the downwind direction, minor axis across.
    # With valid wind direction, magnify forward extent downwind; otherwise the
    # ellipse stays a circle (isotropic). Direction of advance = FROM + 180.
    spread_direction_deg: Optional[float] = None
    downwind_rad = 0.0
    semi_major_km = forward_km
    semi_minor_km = forward_km

    if use_wind and wind_dir_from is not None:
        spread_direction_deg = round((wind_dir_from + 180.0) % 360.0, 1)
        downwind_rad = math.radians(spread_direction_deg)
        # Modest downwind elongation based on wind strength.
        elongation = 1.0 + min(2.0, wind_speed_kmh / MAX_WIND_SPEED_KMH)
        semi_major_km = forward_km * elongation
        semi_minor_km = forward_km * (2.0 - elongation)  # stays in (0, 2x]; >0 for capped wind
        semi_minor_km = max(forward_km * 0.5, semi_minor_km)
        assumptions.append(
            f"Wind {wind_speed_kmh:.0f} km/h from {wind_dir_from:.0f} deg -> "
            f"advance toward {spread_direction_deg:.0f} deg, forward/cross ≈ "
            f"{elongation:.2f}."
        )
    elif use_wind and wind_dir_from is None:
        warnings.append(
            "Wind speed provided but no wind direction; geometry assumed "
            "isotropic (circle) rather than inventing a direction."
        )
        input_metadata["defaults"]["windDirection"] = "missing -> isotropic spread"
    else:
        if wind_speed_kmh is None:
            warnings.append("No wind speed provided; isotropic spread assumed.")
            input_metadata["defaults"]["windSpeed"] = "missing -> 0 (isotropic)"
        else:
            warnings.append("Wind speed is zero; isotropic spread assumed.")

    polygon = _build_polygon(
        lat, lng, downwind_rad, semi_major_km, semi_minor_km
    )

    assumptions.extend(
        [
            f"Base rate constant {BASE_RATE_KMH} km/h, wind scale "
            f"{WIND_SPEED_SCALE_KMH} km/h, max wind cap {MAX_WIND_SPEED_KMH} km/h.",
            f"Elapsed projection window {elapsed_hours:.2f}h; "
            f"estimated forward extent ≈ {forward_km:.2f} km "
            f"(major semi-axis ≈ {semi_major_km:.2f} km).",
            "Polygon is a local geographic approximation; no terrain/elevation "
            "data exists in the repository, so slope effects are not modelled.",
            "Values are deterministic and repeatable for identical inputs.",
        ]
    )

    uncertainty = {
        "level": "low-to-moderate",
        "description": (
            "Decision-support prototype: the spread is an ESTIMATE based on a "
            "simplified deterministic vector model with documented constants. "
            "No claim of scientifically validated fire-spread accuracy is made, "
            "and the polygon must not be treated as an authoritative evacuation "
            "boundary."
        ),
        "fabricatedAccuracy": False,
        "missingInputs": [
            k
            for k, v in input_metadata["provided"].items()
            if v is None
        ],
        "geodeticApproximation": True,
    }

    return SpreadResult(
        model_version=MODEL_VERSION,
        timestamp=now,
        source_latitude=round(lat, 6),
        source_longitude=round(lng, 6),
        spread_direction_from_degrees=spread_direction_deg,
        spread_distance_km=round(forward_km, 3),
        danger_zone_polygon=polygon,
        assumptions=assumptions,
        input_metadata=input_metadata,
        warnings=warnings,
        uncertainty=uncertainty,
    )