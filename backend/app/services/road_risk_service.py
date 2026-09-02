"""Road risk / temporary closure recommendation (Phase 8).

Decision-support service. Given the predicted danger-zone polygon (Phase 4
spread model) and road data, it computes, per road, whether the road
intersects the polygon (ROAD_AT_RISK → CLOSURE_RECOMMENDED), runs inside a
configurable buffer band around it (MONITOR), or is safely beyond it
(NO_CURRENT_ROAD_RISK → NO_RECOMMENDATION).

Engineering choices, kept explicit so nothing is over-claimed:

  * All geometry is pure Python — straight-line projections and haversine
    distances. No shapely/proj, no third-party geodata, no hidden accuracy.
  * The polygon is validated and reused via geofencing_service.validate_polygon
    so road-risk uses exactly the same ring semantics as Phase 5 geofencing.
  * Intersection is a proper orientation-based segment test plus point-in-ring
    for vertices; boundary touches count as intersecting.
  * Road data is never fabricated: with no roads, the service answers
    NO_ROAD_DATA. Only an explicitly requested reference loads data, and the
    built-in provider is clearly-labelled DEMONSTRATION DATA.
  * Closures are recommendations — the API contract and copy never claim an
    official legal closure order.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from app import config
from app.models.road_risk import (
    NOTICE,
    POLICY_VERSION,
    RECOMMENDATION_CLOSURE,
    RECOMMENDATION_MONITOR,
    RECOMMENDATION_NONE,
    RISK_STATUS_AT_RISK,
    RISK_STATUS_MONITOR,
    RISK_STATUS_NO_RISK,
    ROAD_STATUS_EVALUATED,
    ROAD_STATUS_INVALID,
    TOP_STATUS_INVALID,
    TOP_STATUS_NO_ROAD_DATA,
    TOP_STATUS_OK,
    RoadInput,
    RoadRiskInput,
    RoadRiskResponse,
    RoadRiskResult,
)
from app.services.confirmation_service import (
    VERDICT_FUTURE_RISK,
    VERDICT_NEEDS_CONFIRMATION,
    VERDICT_NO_CURRENT_FIRE_EVIDENCE,
    VERDICT_UNAVAILABLE,
)
from app.services.geo import (
    haversine_km,
    line_distance_km,
    point_segment_distance_km,
    segments_intersect,
    validate_coordinates,
)
from app.services.geofencing_service import GeofencingError, point_in_polygon, validate_polygon

POLYGON_WARNING = (
    "Danger zone is the predicted spread polygon (Phase-4 estimate); "
    "it is a decision-support boundary, not a validated model output."
)

UNCONFIRMED_VERDICT_WARNING = {
    VERDICT_NEEDS_CONFIRMATION: "Confirmation context is NEEDS_CONFIRMATION — the fire signal is unconfirmed; treat the polygon as speculative.",
    VERDICT_FUTURE_RISK: "Confirmation context is FUTURE_RISK — no active fire is confirmed; the polygon is a predictive outlook only.",
    VERDICT_NO_CURRENT_FIRE_EVIDENCE: "Confirmation context is NO_CURRENT_FIRE_EVIDENCE — the polygon is not backed by current fire evidence.",
    VERDICT_UNAVAILABLE: "Confirmation context is UNAVAILABLE — no source could confirm the signal.",
}

# Emergency-access related roads that intersect the polygon get an explicit,
# surfaced warning. It never overrides the classification — it only flags.
EMERGENCY_ACCESS_WARNING = (
    "This road is flagged emergency-access related and intersects the danger "
    "zone — relevance to emergency response access should be reviewed."
)


class RoadRiskError(ValueError):
    """Base error for the road-risk domain."""


class RoadRiskInputError(ValueError):
    """A road record could not be classified (reported per-road, not fatal)."""


class RoadDataProvider:
    """Contract for a road data source. `resolve` returns raw road dicts."""

    name = "abstract"
    is_demo = False

    def resolve(self, reference: Optional[str] = None) -> List[dict]:
        raise NotImplementedError


class DemoRoadDataProvider(RoadDataProvider):
    """Built-in clearly-labelled demonstration roads near the Nilgiris demo.

    Loaded ONLY when the request explicitly references the `demo` provider.
    Every record is marked is_demo and sourced as DEMONSTRATION DATA; these
    roads are not real infrastructure and must never be treated as live.
    """

    name = "demo"
    is_demo = True
    _DEMO_SOURCE = "DEMONSTRATION DATA — not live traffic data"

    def resolve(self, reference: Optional[str] = None) -> List[dict]:
        return [
            {
                "roadId": "DEMO-ROAD-01",
                "roadName": "Demo Forest Road 01",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[76.92, 11.02], [76.95, 11.03], [76.98, 11.02], [77.01, 11.04]],
                },
                "emergencyAccessRelated": True,
                "isDemo": True,
                "source": self._DEMO_SOURCE,
            },
            {
                "roadId": "DEMO-ROAD-02",
                "roadName": "Demo Hill Access Road 02",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[76.90, 11.00], [76.93, 11.01]],
                },
                "emergencyAccessRelated": False,
                "isDemo": True,
                "source": self._DEMO_SOURCE,
            },
            {
                "roadId": "DEMO-ROAD-03",
                "roadName": "Demo Valley Road 03",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[77.06, 11.06], [77.09, 11.08]],
                },
                "emergencyAccessRelated": False,
                "isDemo": True,
                "source": self._DEMO_SOURCE,
            },
        ]


def _build_provider(reference: Optional[str]) -> Optional[RoadDataProvider]:
    """Resolve an explicit road-data reference to a provider, else None.

    Unknown references return None so the service answers NO_ROAD_DATA rather
    than inventing data for an unsupported source.
    """
    key = (reference or "").strip().lower()
    if key in ("demo", "demo-roads"):
        return DemoRoadDataProvider()
    return None


def _position(road_id: str, pos) -> List[float]:
    if not (isinstance(pos, list) and len(pos) == 2):
        raise RoadRiskInputError(f"road {road_id}: each position must be [longitude, latitude]")
    lng, lat = pos
    if isinstance(lng, bool) or isinstance(lat, bool) or not isinstance(lng, (int, float)) or not isinstance(lat, (int, float)):
        raise RoadRiskInputError(f"road {road_id}: position coordinates must be numeric")
    lng, lat = float(lng), float(lat)
    try:
        validate_coordinates(lat, lng)
    except ValueError as exc:
        raise RoadRiskInputError(f"road {road_id}: {exc}") from exc
    return [lng, lat]


def _road_nodes(road_id: str, geometry) -> Tuple[str, List[List[float]]]:
    """Validate one road geometry; returns (geometry_type, node list).

    Raises RoadRiskInputError with the road id for structural problems, so a
    single bad road can be reported without failing unrelated roads.
    """
    if not isinstance(geometry, dict):
        raise RoadRiskInputError(f"road {road_id}: geometry must be a GeoJSON object")
    gtype = geometry.get("type")
    coords = geometry.get("coordinates")
    if gtype == "LineString":
        if not (isinstance(coords, list) and len(coords) >= 2):
            raise RoadRiskInputError(f"road {road_id}: LineString requires at least 2 positions")
        return gtype, [_position(road_id, p) for p in coords]
    if gtype == "Point":
        return gtype, [_position(road_id, coords)]
    raise RoadRiskInputError(
        f"road {road_id}: unsupported geometry type {gtype!r}; use LineString or Point"
    )


def _road_hits_polygon(nodes: List[List[float]], ring: List[List[float]]) -> bool:
    """True when the road shares any point with the polygon ring interior/boundary.

    Uses point-in-ring for vertices (boundary counts as inside, matching the
    geofencing service) and a proper orientation-based segment test against
    every polygon edge, so a road that merely crosses or touches is caught.
    """
    for lng, lat in nodes:
        if point_in_polygon(lat, lng, ring):
            return True
    if len(nodes) >= 2:
        edge_count = len(ring)
        for i in range(len(nodes) - 1):
            seg_a, seg_b = nodes[i], nodes[i + 1]
            for j in range(edge_count):
                edge_a, edge_b = ring[j], ring[(j + 1) % edge_count]
                if segments_intersect(seg_a, seg_b, edge_a, edge_b):
                    return True
    return False


def _road_min_distance_km(nodes: List[List[float]], ring: List[List[float]]) -> float:
    """Shortest distance (km) from a non-intersecting road to the ring."""
    distance = float("inf")
    edge_count = len(ring)
    if len(nodes) == 1:
        lng, lat = nodes[0]
        for j in range(edge_count):
            edge_a, edge_b = ring[j], ring[(j + 1) % edge_count]
            distance = min(distance, point_segment_distance_km(lng, lat, edge_a, edge_b))
        return distance
    for i in range(len(nodes) - 1):
        seg_a, seg_b = nodes[i], nodes[i + 1]
        for j in range(edge_count):
            edge_a, edge_b = ring[j], ring[(j + 1) % edge_count]
            distance = min(distance, line_distance_km(seg_a, seg_b, edge_a, edge_b))
    return distance


class RoadRiskService:
    """Decision-support classifier for forest-road risk."""

    @staticmethod
    def _raw_roads(input_: RoadRiskInput) -> Tuple[List[dict], Optional[str]]:
        """Collect road records from inline data or the referenced provider.

        Returns (raw_road_dicts, source_note). With neither, returns an empty
        list so the caller can answer NO_ROAD_DATA honestly.
        """
        raw: List[dict] = []
        note: Optional[str] = None
        if input_.roads is not None:
            for road in input_.roads:
                raw.append(
                    {
                        "roadId": road.road_id,
                        "roadName": road.road_name,
                        "geometry": road.geometry.model_dump() if road.geometry else None,
                        "emergencyAccessRelated": road.emergency_access_related,
                        "isDemo": road.is_demo,
                        "source": road.source,
                        "sourceUrl": road.source_url,
                    }
                )
            note = "provided inline in the request"
        elif input_.road_data_reference:
            provider = _build_provider(input_.road_data_reference)
            if provider is None:
                return [], None
            raw = provider.resolve(input_.road_data_reference)
            note = ("demonstration road data (DEMONSTRATION DATA — not live traffic data)"
                    if provider.is_demo
                    else f"road data provider '{provider.name}'")
        return raw, note

    def _classify(
        self,
        raw: dict,
        nodes: List[List[float]],
        ring: List[List[float]],
        buffer_km: float,
    ) -> RoadRiskResult:
        intersects = False
        distance_km: Optional[float] = None
        warnings: List[str] = [POLYGON_WARNING]
        reason = ""

        if _road_hits_polygon(nodes, ring):
            intersects = True
            distance_km = 0.0
            risk_status = RISK_STATUS_AT_RISK
            recommendation = RECOMMENDATION_CLOSURE
            reason = (
                "Road crosses or lies within the predicted danger-zone polygon; "
                "temporary closure is recommended (decision-support only)."
            )
        else:
            distance_km = _road_min_distance_km(nodes, ring)
            if distance_km <= buffer_km:
                risk_status = RISK_STATUS_MONITOR
                recommendation = RECOMMENDATION_MONITOR
                reason = (
                    "Road is within the configurable safety buffer around the "
                    "predicted danger-zone polygon; monitoring is recommended."
                )
            else:
                risk_status = RISK_STATUS_NO_RISK
                recommendation = RECOMMENDATION_NONE
                reason = (
                    "Road is beyond the safety buffer around the predicted "
                    "danger-zone polygon; no recommendation at this time."
                )

        emergency_warning = False
        if raw.get("emergencyAccessRelated") and intersects:
            emergency_warning = True
            warnings.append(EMERGENCY_ACCESS_WARNING)

        if raw.get("isDemo"):
            warnings.append(
                "Road is DEMONSTRATION DATA — not real infrastructure; "
                "no operational decision should rely on it."
            )

        return RoadRiskResult(
            road_id=raw["roadId"],
            road_name=raw.get("roadName"),
            road_status=ROAD_STATUS_EVALUATED,
            risk_status=risk_status,
            closure_recommendation=recommendation,
            intersects_danger_zone=intersects,
            distance_to_danger_zone_km=round(distance_km, 6),
            reason=reason,
            warnings=warnings,
            emergency_access_warning=emergency_warning,
            is_demo=bool(raw.get("isDemo")),
            source=raw.get("source"),
        )

    def evaluate(self, input_: RoadRiskInput) -> RoadRiskResponse:
        """Classify every provided road against the danger-zone polygon.

        Raises GeofencingError for an unusable polygon. No time-dependent
        fields are emitted, so two identical requests are byte-identical
        (determinism by design).
        """
        validated = validate_polygon(input_.danger_zone_polygon)
        ring: List[List[float]] = validated["coordinates"][0][:-1]

        buffer_km = input_.buffer_km if input_.buffer_km is not None else config.road_risk_buffer_km()

        raw_roads, source_note = self._raw_roads(input_)
        if not raw_roads:
            return RoadRiskResponse(
                status=TOP_STATUS_NO_ROAD_DATA,
                buffer_km=buffer_km,
                incident_id=input_.incident_id,
                fire_id=input_.fire_id,
                confirmation_verdict=input_.confirmation_verdict,
                total_evaluated=0,
                invalid_count=0,
                results=[],
                warnings=["No road data was provided or resolvable — no roads evaluated."],
            )

        warnings: List[str] = [POLYGON_WARNING]
        if source_note:
            warnings.append(f"Road data: {source_note}.")
        verdict = input_.confirmation_verdict
        if verdict:
            if verdict in UNCONFIRMED_VERDICT_WARNING:
                warnings.append(UNCONFIRMED_VERDICT_WARNING[verdict])
            else:
                warnings.append(f"Confirmation context: {verdict} — decision-support input only.")

        max_roads = config.road_risk_max_roads()
        results: List[RoadRiskResult] = []
        invalid_count = 0
        for index, raw in enumerate(raw_roads[:max_roads]):
            try:
                _, nodes = _road_nodes(raw["roadId"], raw.get("geometry"))
            except RoadRiskInputError as exc:
                invalid_count += 1
                results.append(
                    RoadRiskResult(
                        road_id=raw.get("roadId", f"road-{index}"),
                        road_name=raw.get("roadName"),
                        road_status=ROAD_STATUS_INVALID,
                        reason=str(exc),
                        warnings=[str(exc)],
                        is_demo=bool(raw.get("isDemo")),
                        source=raw.get("source"),
                    )
                )
                continue
            results.append(self._classify(raw, nodes, ring, buffer_km))

        if len(raw_roads) > max_roads:
            warnings.append(
                f"Only the first {max_roads} of {len(raw_roads)} roads were evaluated (ROAD_RISK_MAX_ROADS)."
            )

        evaluated = [r for r in results if r.road_status == ROAD_STATUS_EVALUATED]
        if evaluated:
            status = TOP_STATUS_OK
        elif results:
            status = TOP_STATUS_INVALID
        else:
            status = TOP_STATUS_NO_ROAD_DATA

        return RoadRiskResponse(
            status=status,
            buffer_km=buffer_km,
            incident_id=input_.incident_id,
            fire_id=input_.fire_id,
            confirmation_verdict=input_.confirmation_verdict,
            total_evaluated=len(evaluated),
            invalid_count=invalid_count,
            results=results,
            warnings=warnings,
        )