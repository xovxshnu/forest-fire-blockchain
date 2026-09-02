"""Road risk / temporary closure recommendation (Phase 8).

Decision-support only: the service classifies whether a forest road is likely
to intersect the predicted danger-zone polygon (from the Phase-4 spread model)
and recommends CLOSURE_RECOMMENDED, MONITOR or NO_RECOMMENDATION. It never
claims an official legal closure order, never fabricates live road/traffic
data, and reports NO_ROAD_DATA honestly when no road data is provided.
"""
from typing import List, Optional

from pydantic import Field

from app.models.base import CamelModel

# Top-level response lifecycle states.
TOP_STATUS_OK = "OK"
TOP_STATUS_NO_ROAD_DATA = "NO_ROAD_DATA"
TOP_STATUS_INVALID = "INVALID"

# Per-road classification vocabulary.
ROAD_STATUS_EVALUATED = "EVALUATED"
ROAD_STATUS_INVALID = "INVALID"

RISK_STATUS_AT_RISK = "ROAD_AT_RISK"
RISK_STATUS_MONITOR = "MONITOR"
RISK_STATUS_NO_RISK = "NO_CURRENT_ROAD_RISK"

RECOMMENDATION_CLOSURE = "CLOSURE_RECOMMENDED"
RECOMMENDATION_MONITOR = "MONITOR"
RECOMMENDATION_NONE = "NO_RECOMMENDATION"

POLICY_VERSION = "road-risk-policy-v1"

NOTICE = (
    "Decision-support recommendation; not an official closure order. "
    "Road risk is estimated geometrically against the predicted danger-zone "
    "polygon and is not a validated evacuation or closure boundary. No live "
    "traffic or road-condition data is used. Demo road data, when present, is "
    "DEMONSTRATION DATA and must never be treated as real infrastructure."
)


class RoadGeometry(CamelModel):
    """A single GeoJSON road geometry passed inline in the request.

    `type` must be ``Point`` or ``LineString``; positions are
    ``[longitude, latitude]`` degree pairs. Structural validation happens in
    the road-risk service so that one bad road is reported per-road instead
    of failing the whole request.
    """

    type: str
    coordinates: List[object]


class RoadInput(CamelModel):
    """A road record to classify (inline road data)."""

    road_id: str
    road_name: Optional[str] = None
    geometry: RoadGeometry
    emergency_access_related: bool = False
    is_demo: bool = False
    source: Optional[str] = None
    source_url: Optional[str] = None


class RoadRiskInput(CamelModel):
    """Request body for POST /road-risk/evaluate.

    Either inline `roads` or an explicit `road_data_reference` (currently only
    the built-in `demo` provider) must be present; a request with neither is
    answered honestly with status NO_ROAD_DATA rather than fabricated data.
    """

    danger_zone_polygon: dict
    roads: Optional[List[RoadInput]] = None
    road_data_reference: Optional[str] = None
    incident_id: Optional[str] = None
    fire_id: Optional[str] = None
    confirmation_verdict: Optional[str] = None
    buffer_km: Optional[float] = Field(default=None, gt=0)


class RoadRiskResult(CamelModel):
    """Classification of a single road."""

    road_id: str
    road_name: Optional[str] = None
    road_status: str = ROAD_STATUS_EVALUATED
    risk_status: Optional[str] = None
    closure_recommendation: Optional[str] = None
    intersects_danger_zone: Optional[bool] = None
    distance_to_danger_zone_km: Optional[float] = None
    reason: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    emergency_access_warning: bool = False
    is_demo: bool = False
    source: Optional[str] = None


class RoadRiskResponse(CamelModel):
    """Decision-support response for a road-risk evaluation."""

    status: str = TOP_STATUS_OK
    policy_version: str = POLICY_VERSION
    notice: str = NOTICE
    buffer_km: float
    incident_id: Optional[str] = None
    fire_id: Optional[str] = None
    confirmation_verdict: Optional[str] = None
    total_evaluated: int = 0
    invalid_count: int = 0
    results: List[RoadRiskResult] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)