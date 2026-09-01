"""Fire-spread prediction schemas.

Phase 4 — DECISION-SUPPORT prototype. The result is an ESTIMATED /
PREDICTED spread proxy; it is explicitly NOT a scientifically validated
wildfire propagation model and the polygon is NOT an official evacuation
boundary. Environmental inputs are optional and, when missing, the model
falls back to documented neutral defaults WITH warnings — it never silently
presents fabricated observations as real.
"""
from datetime import datetime
from typing import Dict, List, Optional

from app.models.base import CamelModel


class SpreadInput(CamelModel):
    """Inputs for one fire-spread estimate.

    Only `latitude`/`longitude` are strictly required. Every environmental
    field is optional; absent values degrade to neutral defaults surfaced in
    `warnings` + `inputAssumptions` (never fabricated as real observations).
    """

    latitude: float
    longitude: float

    # Event time. When provided together with `now`, the elapsed time is
    # computed as now - event_time (bounded); when absent, elapsed_hours
    # (default 1.0) governs.
    event_time: Optional[datetime] = None

    # Explicit elapsed hours since detection (overrides event_time math).
    elapsed_hours: Optional[float] = None

    # Wind. Wind direction is meteorological convention (degrees the wind
    # blows FROM; 0/360 = north). Neither exists in the repo today, so both
    # are optional: missing wind means an isotropic (omni-directional) spread.
    wind_speed_kmh: Optional[float] = None
    wind_direction_from_degrees: Optional[float] = None

    # Environmental conditions (optional; neutral defaults when missing).
    temperature_c: Optional[float] = None
    humidity_percent: Optional[float] = None

    # Categorical fuel/vegetation label (the repo carries labels such as
    # "Dry", "Very Dry", "Moderate", "Moist" on forest zones). Free-text
    # terrain notes are accepted but never treated as measured elevation.
    vegetation: Optional[str] = None
    terrain_note: Optional[str] = None


class SpreadResult(CamelModel):
    """Deterministic fire-spread estimate + GeoJSON danger-zone polygon."""

    model_version: str
    timestamp: datetime

    # Source point the polygon is centred on.
    source_latitude: float
    source_longitude: float

    # Primary advance: bearing (degrees) the fire is estimated to move
    # toward, and forward extent (km) from the source point.
    spread_direction_from_degrees: Optional[float] = None
    spread_distance_km: float

    # GeoJSON-valid Polygon geometry ([lng, lat] rings), NOT an official
    # evacuation boundary.
    danger_zone_polygon: Dict

    # Transparent provenance: what was provided vs defaulted, model constants,
    # and the ESTIMATED / PREDICTED disclaimer.
    assumptions: List[str]
    input_metadata: Dict
    warnings: List[str]
    uncertainty: Dict