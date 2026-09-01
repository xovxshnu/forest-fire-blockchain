"""Spatial correlation: NASA FIRMS fire detection → nearest forest zone.

Phase 5 (Step 14.3). Deterministic, transparent, read-only correlation.

Pipeline:
    fire detection
        → load the bounded zone candidate set once (the zones collection is
          small; it is read in a single query, never per-detection)
        → haversine distance (km) to every zone
        → nearest zone within the configurable proximity radius
        → separate SATELLITE OBSERVATION (NASA FIRMS) and FOREST RISK
          (stored zone risk) kept independent
        → transparent rule-based correlation level

Geographic method: point-to-point haversine over the bounded zone set. The
zones collection stores lat/lng points and no real polygon boundaries exist,
so INSIDE_FOREST is never claimed — a fire near a zone coordinate is
NEAR_FOREST at most.

Nothing is persisted: correlations are computed on demand from fire_detections
+ zones so they never go stale when forest risk changes.

Correlation classification rules (proximity radius = R, default 25 km):
    HIGH   ⇔  distance ≤ R  AND  forest risk is HIGH or CRITICAL
    MEDIUM ⇔  distance ≤ R  AND  forest risk is MODERATE
    LOW    ⇔  distance ≤ R  AND  forest risk is LOW or UNKNOWN
              (unknown = no elevated risk signal; riskLevel stays "unknown")
    OUTSIDE_PROXIMITY  ⇔  distance > R (or no zone exists)
"""
from __future__ import annotations

from typing import Dict, List, Optional

from app import config
from app.db import get_database
from app.models.fire_detection import FireDetection
from app.services.geo import haversine_km, validate_coordinates

RELATIONSHIP_OUTSIDE = "OUTSIDE_PROXIMITY"
RELATIONSHIP_NEAR = "NEAR_FOREST"
RELATIONSHIP_INSIDE = "INSIDE_FOREST"  # reserved — never returned without real polygons

# Backward-compatible alias (kept for the Step 14.3 test-suite imports);
# the canonical implementation now lives in app.services.geo.
_haversine_km = haversine_km


class CorrelationValidationError(ValueError):
    """Raised when a fire detection cannot be spatially correlated."""


class _CorrelationSubject:
    """Minimal duck-typed located object for point-based correlation.

    Allows the correlation engine to be reused for any real located subject
    (e.g. a citizen fire report's GPS) without fabricating a persisted
    FireDetection record. Only the fields the engine consumes are provided.
    """

    def __init__(self, subject_id: str, latitude: float, longitude: float) -> None:
        self.fire_id = subject_id
        self.latitude = float(latitude)
        self.longitude = float(longitude)

    def model_dump(self, by_alias=True, mode="json"):
        return {
            "subjectId": self.fire_id,
            "latitude": self.latitude,
            "longitude": self.longitude,
        }


def _normalize_risk_level(level: Optional[str]) -> Optional[str]:
    if level is None:
        return None
    lvl = str(level).strip().lower()
    if lvl == "medium":
        return "moderate"
    if lvl in ("low", "moderate", "high", "critical"):
        return lvl
    return None


def _risk_level_from_score(score: Optional[float]) -> Optional[str]:
    if score is None:
        return None
    score = float(score)
    if score >= 0.8:
        return "critical"
    if score >= 0.6:
        return "high"
    if score >= 0.3:
        return "moderate"
    return "low"


class FireCorrelationService:
    @staticmethod
    async def _load_zones() -> List[dict]:
        """Bounded candidate set: the entire zones collection, one query."""
        return await get_database().zones.find({}, {"_id": False}).to_list(None)

    @staticmethod
    def _nearest_zone_and_distance(
        latitude: float, longitude: float, zones: List[dict]
    ) -> "tuple[Optional[dict], Optional[float]]":
        nearest = None
        best = None
        for zone in zones:
            zlat, zlng = zone.get("lat"), zone.get("lng")
            if zlat is None or zlng is None:
                continue
            distance = _haversine_km(latitude, longitude, float(zlat), float(zlng))
            if best is None or distance < best:
                best = distance
                nearest = zone
        return nearest, (round(best, 3) if best is not None else None)

    @staticmethod
    async def find_nearest_forest(fire: FireDetection) -> Optional[Dict]:
        """Identify the single nearest forest zone to a fire detection.

        Independent of the proximity radius: returns the closest zone overall,
        or None when the zones collection is empty.
        """
        zones = await FireCorrelationService._load_zones()
        nearest, distance = FireCorrelationService._nearest_zone_and_distance(
            fire.latitude, fire.longitude, zones
        )
        if nearest is None:
            return None
        risk_level = _normalize_risk_level(nearest.get("level"))
        if risk_level is None:
            risk_level = _risk_level_from_score(nearest.get("riskScore"))
        return {
            "fireId": fire.fire_id,
            "forestId": nearest.get("forestId") or nearest.get("id"),
            "forestName": nearest.get("name"),
            "distanceKm": distance,
            "riskScore": nearest.get("riskScore"),
            "riskLevel": risk_level or "unknown",
            "monitoringEnabled": _optional_bool(nearest.get("monitoringEnabled")),
            "state": nearest.get("state"),
            "district": nearest.get("district"),
        }

    @staticmethod
    async def correlate_fire(fire: FireDetection) -> Dict:
        zones = await FireCorrelationService._load_zones()
        return FireCorrelationService._correlate_fire_with_zones(fire, zones)

    @staticmethod
    async def correlate_point(
        latitude: float, longitude: float, subject_id: str = "point"
    ) -> Dict:
        """Reuse the correlation engine for any REAL located subject by point.

        Returns the same correlation dict as correlate_fire (nearestForest,
        distanceKm, relationship, forestRisk, correlationLevel, ...) without
        the detection `fire` payload. Used by the citizen-report live
        intelligence service — no persisted FireDetection is ever created.
        """
        try:
            validate_coordinates(float(latitude), float(longitude))
        except (TypeError, ValueError) as exc:
            raise CorrelationValidationError(
                f"subject {subject_id} has invalid coordinates for correlation: {exc}"
            ) from exc

        zones = await FireCorrelationService._load_zones()
        subject = _CorrelationSubject(subject_id, latitude, longitude)
        result = FireCorrelationService._correlate_fire_with_zones(subject, zones)
        result.pop("fire", None)
        result["subjectId"] = subject_id
        return result

    @staticmethod
    async def correlate_fires(fires: List[FireDetection], limit: int = 50) -> List[Dict]:
        """Correlate a batch of detections with a single zone-set read."""
        if not fires:
            return []
        fires = list(fires)[:limit]
        zones = await FireCorrelationService._load_zones()
        return [
            FireCorrelationService._correlate_fire_with_zones(fire, zones)
            for fire in fires
        ]

    # ------------------------------------------------------------------ core
    @staticmethod
    def _correlate_fire_with_zones(fire: FireDetection, zones: List[dict]) -> Dict:
        latitude, longitude = fire.latitude, fire.longitude
        if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
            raise CorrelationValidationError(
                f"fire {fire.fire_id} has invalid coordinates for correlation"
            )

        radius = config.get_fire_forest_correlation_radius_km()
        nearest, distance = FireCorrelationService._nearest_zone_and_distance(
            latitude, longitude, zones
        )
        fire_obj = fire.model_dump(by_alias=True, mode="json")

        if nearest is None:
            return {
                "fireId": fire.fire_id,
                "fire": fire_obj,
                "nearestForest": None,
                "distanceKm": None,
                "relationship": RELATIONSHIP_OUTSIDE,
                "forestRisk": None,
                "correlationLevel": RELATIONSHIP_OUTSIDE,
                "correlationRule": "no forest zones available for correlation",
                "proximityRadiusKm": radius,
            }

        if distance > radius:
            return {
                "fireId": fire.fire_id,
                "fire": fire_obj,
                "nearestForest": None,
                "distanceKm": distance,
                "relationship": RELATIONSHIP_OUTSIDE,
                "forestRisk": None,
                "correlationLevel": RELATIONSHIP_OUTSIDE,
                "correlationRule": (
                    f"nearest forest '{nearest.get('name')}' is {distance} km away, "
                    f"beyond the {radius} km proximity radius"
                ),
                "proximityRadiusKm": radius,
            }

        risk_level = _normalize_risk_level(nearest.get("level"))
        if risk_level is None:
            risk_level = _risk_level_from_score(nearest.get("riskScore"))
        risk_level = risk_level or "unknown"
        correlation_level = FireCorrelationService._classify(risk_level)
        monitoring = _optional_bool(nearest.get("monitoringEnabled"))

        nearest_forest = {
            "fireId": fire.fire_id,
            "forestId": nearest.get("forestId") or nearest.get("id"),
            "forestName": nearest.get("name"),
            "distanceKm": distance,
            "riskScore": nearest.get("riskScore"),
            "riskLevel": risk_level,
            "monitoringEnabled": monitoring,
            "state": nearest.get("state"),
            "district": nearest.get("district"),
            "lat": nearest.get("lat"),
            "lng": nearest.get("lng"),
        }
        forest_risk = {
            "name": nearest.get("name"),
            "riskScore": nearest.get("riskScore"),
            "riskLevel": risk_level,
            "monitoringEnabled": monitoring,
        }
        rule = (
            f"fire {distance} km from '{nearest.get('name')}' within the {radius} km "
            f"radius; forest risk {risk_level} → {correlation_level} correlation"
        )
        return {
            "fireId": fire.fire_id,
            "fire": fire_obj,
            "nearestForest": nearest_forest,
            "distanceKm": distance,
            "relationship": RELATIONSHIP_NEAR,
            "forestRisk": forest_risk,
            "correlationLevel": correlation_level,
            "correlationRule": rule,
            "proximityRadiusKm": radius,
        }

    @staticmethod
    def _classify(risk_level: str) -> str:
        """Deterministic spatial-correlation rules (not an AI prediction)."""
        if risk_level in ("high", "critical"):
            return "HIGH"
        if risk_level == "moderate":
            return "MEDIUM"
        return "LOW"


def _optional_bool(value) -> Optional[bool]:
    if value is None:
        return None
    return bool(value)