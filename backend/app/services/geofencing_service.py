"""Consent-based geofencing service (Phase 5).

Identifies registered, consenting demo students/residents whose registered
coordinate falls inside a Phase-4 PREDICTED danger-zone polygon.

Privacy guarantees:
  * Only users with `consent_sms == True` are evaluated/eligible — everyone
    else is counted in `consentExcluded` and never location-processed.
  * Raw phone numbers never appear in responses and are never logged.
    Responses use `GeofencedUser` (id/name/district/role/status only).
  * Registered demo coordinates only — no continuous device tracking.
  * A predicted polygon is NOT an official evacuation boundary; every response
    carries that explicit disclaimer.

Boundary behavior: a coordinate lying exactly on the polygon boundary is
classified INSIDE (conservative, keeps borderline people in the eligible set).

Geographic utilities: coordinate ranges are validated through the shared
`geo.validate_coordinates`; point-in-polygon uses a deterministic ray-casting
algorithm (pure geometry, no geodesic distance, so no haversine duplication).
"""
from datetime import datetime, timezone
from typing import List, Optional

from app.models.geofence import (
    GeofencedUser,
    GeofenceEvaluateResponse,
    STATUS_INSIDE,
    STATUS_INVALID,
    STATUS_OUTSIDE,
    TOP_INVALID,
    TOP_OK,
    TOP_UNAVAILABLE,
)
from app.models.user import ROLE_RESIDENT, ROLE_STUDENT, DemoUser
from app.services.geo import validate_coordinates

BOUNDARY_EPSILON = 1e-9

DISCLAIMER = "predicted danger zone (Phase-4 ESTIMATE) — NOT an official evacuation boundary"


class GeofencingError(ValueError):
    """Raised for structurally invalid polygon input."""


# ---------------------------------------------------------------------------
# Pure geometric primitives (deterministic, no side effects, no logging).
# ---------------------------------------------------------------------------


def point_on_segment(lng: float, lat: float, a: List[float], b: List[float]) -> bool:
    """True when (lng, lat) lies on the closed segment a->b (within epsilon)."""
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    cross = (lat - ay) * (bx - ax) - (lng - ax) * (by - ay)
    if abs(cross) > BOUNDARY_EPSILON:
        return False
    return (
        min(ax, bx) - BOUNDARY_EPSILON <= lng <= max(ax, bx) + BOUNDARY_EPSILON
        and min(ay, by) - BOUNDARY_EPSILON <= lat <= max(ay, by) + BOUNDARY_EPSILON
    )


def point_in_polygon(lat: float, lng: float, ring: List[List[float]]) -> bool:
    """Ray-casting point-in-polygon over an exterior ring (ring NOT closed).

    On-boundary points return True (boundary counts as inside).
    """
    validate_coordinates(lat, lng)
    inside = False
    n = len(ring)
    for i in range(n):
        a = ring[i]
        b = ring[(i + 1) % n]
        if point_on_segment(lng, lat, a, b):
            return True
        ax, ay, bx, by = a[0], a[1], b[0], b[1]
        if (ay > lat) != (by > lat):
            x_intersect = (bx - ax) * (lat - ay) / (by - ay) + ax
            if x_intersect > lng:
                inside = not inside
    return inside


def validate_polygon(polygon: dict) -> dict:
    """Validate a GeoJSON Polygon; return the normalized exterior ring.

    Raises GeofencingError with an explicit reason otherwise.
    """
    if not isinstance(polygon, dict):
        raise GeofencingError("dangerZonePolygon must be a GeoJSON object")
    if polygon.get("type") != "Polygon":
        raise GeofencingError("only GeoJSON type 'Polygon' is supported")
    coords = polygon.get("coordinates")
    if not (isinstance(coords, list) and coords):
        raise GeofencingError("dangerZonePolygon.coordinates must be a non-empty list")
    ring = coords[0]
    if not (isinstance(ring, list) and len(ring) >= 4):
        raise GeofencingError("exterior ring must contain at least 4 positions")
    if ring[0] != ring[-1]:
        raise GeofencingError("exterior ring must be closed (first == last position)")

    cleaned: List[List[float]] = []
    for pos in ring:
        if not (isinstance(pos, list) and len(pos) == 2):
            raise GeofencingError("each ring position must be [longitude, latitude]")
        lng, lat = pos
        if isinstance(lng, bool) or isinstance(lat, bool):
            raise GeofencingError("ring coordinates must be numeric")
        if not (isinstance(lng, (int, float)) and isinstance(lat, (int, float))):
            raise GeofencingError("ring coordinates must be numeric")
        lng, lat = float(lng), float(lat)
        if not (-180.0 <= lng <= 180.0 and -90.0 <= lat <= 90.0):
            raise GeofencingError("ring coordinate out of range")
        cleaned.append([lng, lat])

    unclosed = cleaned[:-1]
    distinct = {(round(p[0], 9), round(p[1], 9)) for p in unclosed}
    if len(distinct) < 3:
        raise GeofencingError("exterior ring needs at least 3 distinct positions")
    return {"type": "Polygon", "coordinates": [cleaned]}


# ---------------------------------------------------------------------------
# Demo-user registry (separate collection; NEVER exposed raw-by-phone).
# ---------------------------------------------------------------------------


class DemoUserService:
    """MongoDB-backed registry for demo users, isolated from citizen reports.

    The collection is `demo_users` and is created lazily on first write; no
    existing collection, model, or semantics are modified.
    """

    COLLECTION = "demo_users"

    @staticmethod
    def to_doc(user: DemoUser) -> dict:
        return user.model_dump(mode="json", by_alias=True)

    @classmethod
    async def list_users(cls) -> List[DemoUser]:
        from app.db import get_database

        db = get_database()
        docs = [doc async for doc in db[cls.COLLECTION].find({})]
        users = [DemoUser.model_validate(doc) for doc in docs]
        return sorted(users, key=lambda u: u.id)

    @classmethod
    async def register_user(cls, user: DemoUser) -> DemoUser:
        from app.db import get_database

        db = get_database()
        now = datetime.now(timezone.utc)
        if user.created_at is None:  # pragma: no cover - schema requires it
            user = user.model_copy(update={"created_at": now})
        user = user.model_copy(update={"updated_at": now})
        await db[cls.COLLECTION].replace_one(
            {"id": user.id},
            cls.to_doc(user),
            upsert=True,
        )
        return user

    @classmethod
    def sample_users(cls) -> List[DemoUser]:
        """Deterministic hackathon demo set (fixed registered coordinates).

        No live tracking: these are static registration coordinates only.
        """
        now = datetime.now(timezone.utc)
        rows = [
            # id, name, phone (SMS reference for a later phase), lat, lng, consent, role, district
            ("demo-user-001", "Anitha R", "+919876543210", 11.0168, 76.9558, True, ROLE_RESIDENT, "Nilgiris"),
            ("demo-user-002", "Bharath K", "+919876543211", 11.0500, 77.0200, True, ROLE_STUDENT, "Coimbatore"),
            ("demo-user-003", "Chandran S", "+919876543212", 10.9900, 76.9100, False, ROLE_RESIDENT, "Nilgiris"),
            ("demo-user-004", "Divya M", "+919876543213", 11.0040, 76.9620, True, ROLE_STUDENT, "Nilgiris"),
        ]
        users = []
        for row in rows:
            users.append(
                DemoUser(
                    id=row[0],
                    name=row[1],
                    phone=row[2],
                    latitude=row[3],
                    longitude=row[4],
                    consent_sms=row[5],
                    role=row[6],
                    district=row[7],
                    created_at=now,
                    updated_at=now,
                )
            )
        return sorted(users, key=lambda u: u.id)


# ---------------------------------------------------------------------------
# Evaluation engine.
# ---------------------------------------------------------------------------


class GeofencingService:
    """Consent-aware evaluation of registered demo users vs a predicted polygon."""

    @staticmethod
    def evaluate(
        users: List[DemoUser],
        danger_zone_polygon: Optional[dict] = None,
        incident_id: Optional[str] = None,
        fire_id: Optional[str] = None,
    ) -> GeofenceEvaluateResponse:
        # Polygon resolution. Identifier-only requests cannot be resolved in the
        # current architecture (Phase-4 polygons are not persisted).
        if danger_zone_polygon is None:
            if incident_id or fire_id:
                return GeofenceEvaluateResponse(
                    status=TOP_UNAVAILABLE,
                    incident_id=incident_id,
                    fire_id=fire_id,
                    total_registered=len(users),
                    warnings=[
                        "the Phase-4 predicted danger-zone polygon is not persisted, "
                        "so an incident/fire identifier cannot be resolved to a "
                        "polygon; supply dangerZonePolygon instead"
                    ],
                )
            return GeofenceEvaluateResponse(
                status=TOP_INVALID,
                incident_id=incident_id,
                fire_id=fire_id,
                total_registered=len(users),
                warnings=["dangerZonePolygon is required to evaluate a geofence"],
            )

        try:
            validated = validate_polygon(danger_zone_polygon)
        except GeofencingError as exc:
            return GeofenceEvaluateResponse(
                status=TOP_INVALID,
                incident_id=incident_id,
                fire_id=fire_id,
                total_registered=len(users),
                warnings=[str(exc)],
            )

        ring = validated["coordinates"][0]
        warnings = []
        evaluated_users: List[GeofencedUser] = []
        inside = outside = invalid_count = consent_excluded = 0

        ordered = sorted(users, key=lambda u: u.id)
        for user in ordered:
            if not user.consent_sms:
                consent_excluded += 1
                continue
            try:
                validate_coordinates(user.latitude, user.longitude)
            except ValueError:
                invalid_count += 1
                evaluated_users.append(
                    GeofencedUser(
                        id=user.id,
                        name=user.name,
                        district=user.district,
                        role=user.role,
                        status=STATUS_INVALID,
                    )
                )
                warnings.append(f"user {user.id} has out-of-range registered coordinates")
                continue
            if point_in_polygon(user.latitude, user.longitude, ring):
                inside += 1
                status = STATUS_INSIDE
            else:
                outside += 1
                status = STATUS_OUTSIDE
            evaluated_users.append(
                GeofencedUser(
                    id=user.id,
                    name=user.name,
                    district=user.district,
                    role=user.role,
                    status=status,
                )
            )

        evaluated = inside + outside + invalid_count
        return GeofenceEvaluateResponse(
            status=TOP_OK,
            incident_id=incident_id,
            fire_id=fire_id,
            danger_zone_polygon=validated,
            danger_zone_metadata={
                "source": f"phase-4-spread",
                "polygonType": "Polygon",
                "ringCount": 1,
                "vertexCount": len(ring) - 1,
                "disclaimer": DISCLAIMER,
            },
            total_registered=len(ordered),
            evaluated=evaluated,
            inside=inside,
            outside=outside,
            invalid_users=invalid_count,
            consent_excluded=consent_excluded,
            eligible_for_alert=inside,
            users=evaluated_users,
            warnings=warnings,
        )