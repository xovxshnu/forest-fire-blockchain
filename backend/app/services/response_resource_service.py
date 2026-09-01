"""Emergency response resource intelligence (Step 14.5).

Deterministic, transparent, read-only awareness of real response assets:
    ResponseResource (stored, provenance-carrying)
        → eligibility gate (verified, not test, not declared unavailable)
        → haversine distance from the query point (fires/incident coordinate)
        → stable deterministic ranking
        → nearest resource

Rules (exact):
    Ranking pool   = records with ALL of: verified == True, is_test == False,
                     available is not False, resource_type in requested set,
                     valid coordinates.
    Sort           = ascending distance_km (full precision), then ascending
                     resource_id (lexicographic) — fully deterministic.
    Nearest        = head of the ranked list, or null when the pool is empty.
    Availability   = tri-state. None → "UNKNOWN" (never asserted). Declared
                     False excluded from ranking and surfaced as a count.
    Test records   = excluded by default; surfaced only via include_test and
                     flagged isTest: true so they can never be mistaken for
                     real response assets.
    Distance origin= the real stored coordinate (fire detection or incident).

Never fabricated: resource records, coordinates, response times, availability,
emergency contacts. Empty pools return honest empty results.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from app import config
from app.db import get_database
from app.models.fire_incident import FireIncident
from app.models.response_resource import (
    VALID_RESOURCE_TYPES,
    ResponseResource,
)
from app.services.geo import haversine_km, validate_coordinates

RESOURCE_AVAILABILITY_AVAILABLE = "AVAILABLE"
RESOURCE_AVAILABILITY_UNAVAILABLE = "UNAVAILABLE"
RESOURCE_AVAILABILITY_UNKNOWN = "UNKNOWN"


class ResourceValidationError(ValueError):
    """Raised when a resource query uses invalid parameters."""


def _availability_status(available: Optional[bool]) -> str:
    """Tri-state availability — never asserted beyond the stored value."""
    if available is True:
        return RESOURCE_AVAILABILITY_AVAILABLE
    if available is False:
        return RESOURCE_AVAILABILITY_UNAVAILABLE
    return RESOURCE_AVAILABILITY_UNKNOWN


def _validate_resource_type(resource_type: Optional[str]) -> Optional[str]:
    if resource_type is None:
        return None
    normalized = str(resource_type).strip().upper()
    normalized = normalized.replace(" ", "_")
    if normalized not in VALID_RESOURCE_TYPES:
        raise ResourceValidationError(
            f"invalid resource_type {resource_type!r}; "
            f"allowed: {sorted(VALID_RESOURCE_TYPES)}"
        )
    return normalized


def _sources_aggregate(documents: List[dict]) -> List[Dict]:
    """Distinct sources + counts derived only from returned records."""
    seen: dict = {}
    for doc in documents:
        source = doc.get("source") or "Unknown source"
        item = seen.setdefault(source, {"source": source, "count": 0})
        if doc.get("sourceUrl"):
            item["sourceUrl"] = doc["sourceUrl"]
        item["count"] += 1
    return sorted(seen.values(), key=lambda item: item["source"])


class ResponseResourceService:
    # ------------------------------------------------------------ read side
    @staticmethod
    async def list_resources(
        resource_type: Optional[str] = None,
        district: Optional[str] = None,
        state: Optional[str] = None,
        include_test: bool = False,
        limit: int = 100,
    ) -> List[ResponseResource]:
        """List stored response records (real ones only by default).

        Test/mock records are isolated: they appear only when include_test is
        explicitly requested, and are always flagged isTest in their payload.
        """
        normalized_type = _validate_resource_type(resource_type)
        query: dict = {"verified": True}
        if normalized_type:
            query["resourceType"] = normalized_type
        if district:
            query["district"] = str(district).strip()
        if state:
            query["state"] = str(state).strip()
        if not include_test:
            query["isTest"] = False
        documents = await get_database().response_resources.find(
            query, {"_id": False}
        ).limit(limit).to_list(None)
        return [ResponseResource.model_validate(doc) for doc in documents]

    @staticmethod
    async def get_resource(resource_id: str) -> Optional[ResponseResource]:
        document = await get_database().response_resources.find_one(
            {"resourceId": resource_id}, {"_id": False}
        )
        return ResponseResource.model_validate(document) if document else None

    # ---------------------------------------------------------- intelligence
    @staticmethod
    async def search(
        latitude: float,
        longitude: float,
        resource_type: Optional[str] = None,
        radius_km: Optional[float] = None,
        include_test: bool = False,
        limit: int = 100,
    ) -> Dict:
        """Ranked emergency resources within a radius of a real coordinate.

        Returns:
            resources:           ranked eligible resource summaries
            count:               number ranked
            excludedUnavailable: eligible-type resources within radius whose
                                 availability is explicitly declared False
            proximityRadiusKm:   the radius actually used
            sources:             provenance aggregate (source/count/url)
        """
        validate_coordinates(latitude, longitude)
        radius = (
            radius_km
            if radius_km is not None
            else config.get_incident_resource_radius_km()
        )
        if radius <= 0:
            raise ResourceValidationError("radius_km must be positive")

        normalized_type = _validate_resource_type(resource_type)
        query: dict = {}
        if normalized_type:
            query["resourceType"] = normalized_type
        if not include_test:
            query["isTest"] = False
        documents = await get_database().response_resources.find(
            query, {"_id": False}
        ).to_list(None)

        ranked: List[dict] = []
        excluded_unavailable = 0
        for doc in documents:
            lat, lng = doc.get("latitude"), doc.get("longitude")
            if lat is None or lng is None:
                continue
            try:
                validate_coordinates(float(lat), float(lng))
            except ValueError:
                continue  # one malformed stored record never fails a query
            if not bool(doc.get("verified")):
                continue  # unverified records are never treated as real assets
            if doc.get("available") is False:
                excluded_unavailable += 1
                continue
            distance = haversine_km(latitude, longitude, float(lat), float(lng))
            if distance > radius:
                continue
            ranked.append((distance, doc))

        ranked.sort(key=lambda pair: (pair[0], str(pair[1].get("resourceId") or "")))

        result = []
        for distance, doc in ranked[:limit]:
            item = dict(doc)
            item["availabilityStatus"] = _availability_status(doc.get("available"))
            item["distanceKm"] = round(distance, 3)
            result.append(item)
        return {
            "resources": result,
            "count": len(result),
            "excludedUnavailable": excluded_unavailable,
            "proximityRadiusKm": radius,
            "sources": _sources_aggregate([item[1] for item in ranked]),
        }

    @staticmethod
    async def nearest(
        latitude: float,
        longitude: float,
        resource_type: Optional[str] = None,
        radius_km: Optional[float] = None,
        include_test: bool = False,
    ) -> Dict:
        """The single nearest eligible resource, or an honest null."""
        result = await ResponseResourceService.search(
            latitude, longitude, resource_type, radius_km, include_test, limit=1
        )
        resources = result["resources"]
        return {
            "nearest": resources[0] if resources else None,
            "proximityRadiusKm": result["proximityRadiusKm"],
            "sources": result["sources"],
        }

    # -------------------------------------------------- incident correlation
    @staticmethod
    async def get_incident_resources(
        incident: FireIncident,
        resource_type: Optional[str] = None,
        radius_km: Optional[float] = None,
        limit: int = 100,
    ) -> Dict:
        """Ranked resources around the incident's real captured fire location.

        The incident's stored latitude/longitude is the distance origin — a
        real FIRMS detection coordinate, never a fabricated incident point.
        """
        result = await ResponseResourceService.search(
            incident.latitude,
            incident.longitude,
            resource_type=resource_type,
            radius_km=radius_km,
            limit=limit,
        )
        result["incidentId"] = incident.incident_id
        return result

    @staticmethod
    async def get_incident_nearest_resource(
        incident: FireIncident,
        resource_type: Optional[str] = None,
        radius_km: Optional[float] = None,
    ) -> Dict:
        result = await ResponseResourceService.nearest(
            incident.latitude,
            incident.longitude,
            resource_type=resource_type,
            radius_km=radius_km,
        )
        result["incidentId"] = incident.incident_id
        return result