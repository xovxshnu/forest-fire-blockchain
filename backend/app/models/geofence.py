"""Geofence evaluation schemas (Phase 5 — consent-based geofencing).

The evaluated envelope is the Phase-4 PREDICTED danger-zone polygon, which is
an ESTIMATE — it is NOT an official evacuation boundary. Evaluation answers
only "is the registered demo coordinate inside the predicted polygon?".

Status vocabulary:
  * Top level:  OK | INVALID | UNAVAILABLE
      INVALID       polygon is missing or structurally invalid
      UNAVAILABLE   only an incident/fire identifier was given and the Phase-4
                    polygon is not persisted in the current architecture (the
                    identifier can therefore not be resolved to a polygon)
  * Per-user:   INSIDE | OUTSIDE | INVALID
      INSIDE       registered coordinate is strictly inside the polygon OR on
                   its boundary (boundary is treated as inside — conservative)
      OUTSIDE      strictly outside
      INVALID      per-user coordinate out of range
"""
from datetime import datetime
from typing import Dict, List, Optional

from app.models.base import CamelModel
from app.models.user import DemoUser, ROLE_RESIDENT

# Per-user statuses.
STATUS_INSIDE = "INSIDE"
STATUS_OUTSIDE = "OUTSIDE"
STATUS_INVALID = "INVALID"

# Top-level statuses.
TOP_OK = "OK"
TOP_INVALID = "INVALID"
TOP_UNAVAILABLE = "UNAVAILABLE"


class GeofenceEvaluateInput(CamelModel):
    """POST /geofence/evaluate body.

    Either `dangerZonePolygon` (a Phase-4 GeoJSON Polygon) must be supplied, or
    an `incidentId`/`fireId` whose predicted polygon could be retrieved. In the
    current architecture the Phase-4 polygon is NOT persisted, so identifier
    lookups resolve to UNAVAILABLE with a warning. `users` is the inline demo
    registry; when omitted the service loads registered users.
    """

    danger_zone_polygon: Optional[Dict] = None
    incident_id: Optional[str] = None
    fire_id: Optional[str] = None
    users: Optional[List[DemoUser]] = None


class GeofencedUser(CamelModel):
    """Safe per-user result — user ID, display name, district and status only.

    Deliberately omits phone (raw AND masked), coordinates, and timestamps: a
    map marker/demo view needs only this minimal, non-identifying projection.
    """

    id: str
    name: str
    district: str = ""
    role: str = ROLE_RESIDENT
    status: str


class GeofenceEvaluateResponse(CamelModel):
    """Result of evaluating registered users against a predicted polygon.

    `totalRegistered` is every user considered (consenting and not); the
    invariant `evaluated == inside + outside + invalidUsers` holds and
    `evaluated == totalRegistered - consentExcluded`.
    """

    status: str = TOP_OK
    incident_id: Optional[str] = None
    fire_id: Optional[str] = None
    danger_zone_polygon: Optional[Dict] = None
    danger_zone_metadata: Dict = {}
    total_registered: int = 0
    evaluated: int = 0
    inside: int = 0
    outside: int = 0
    invalid_users: int = 0
    consent_excluded: int = 0
    eligible_for_alert: int = 0
    users: List[GeofencedUser] = []
    warnings: List[str] = []


class GeofenceDemoSummary(CamelModel):
    """Demo/test dashboard projection (no raw or masked phone numbers).

    Provides the future UI counters without exposing any user PII:
        issue/marker = incident → danger zone → people inside → eligible alerts.
    """

    incident_id: Optional[str]
    people_in_zone: int
    eligible_for_alert: int
    generated_at: datetime