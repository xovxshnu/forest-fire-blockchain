"""Fire Incident Intelligence Engine.

Transforms a meaningfully correlated NASA FIRMS fire detection into a
persistent FireIncident with a deterministic lifecycle and priority.

Flow:
    FireDetection
        → FireCorrelationService.correlate_fire()   (spatial relationship)
        → eligibility gate (HIGH / MEDIUM correlation)
        → priority engine (deterministic rule, NOT an AI prediction)
        → idempotent persistence keyed on fireId

Semantic separation maintained throughout:
    satellite observation      → FireDetection (NASA FIRMS)
    forest risk                → FireIncident.forestRiskLevel/Score
    spatial correlation        → FireIncident.correlationLevel/relationship
    operational priority       → FireIncident.priority
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from pymongo.errors import DuplicateKeyError

from app.db import get_database
from app.models.citizen_fire_report import CitizenFireReport
from app.models.fire_detection import FireDetection
from app.models.fire_incident import FireIncident
from app.services.fire_correlation_service import FireCorrelationService
from app.services.response_resource_service import ResponseResourceService

INCIDENT_STATUS_DETECTED = "DETECTED"
INCIDENT_STATUS_ASSESSING = "ASSESSING"
INCIDENT_STATUS_VERIFIED = "VERIFIED"
INCIDENT_STATUS_ACKNOWLEDGED = "ACKNOWLEDGED"
INCIDENT_STATUS_RESPONDING = "RESPONDING"
INCIDENT_STATUS_RESOLVED = "RESOLVED"
INCIDENT_STATUS_DISMISSED = "DISMISSED"

VALID_STATUSES = {
    INCIDENT_STATUS_DETECTED,
    INCIDENT_STATUS_ASSESSING,
    INCIDENT_STATUS_VERIFIED,
    INCIDENT_STATUS_ACKNOWLEDGED,
    INCIDENT_STATUS_RESPONDING,
    INCIDENT_STATUS_RESOLVED,
    INCIDENT_STATUS_DISMISSED,
}

ALLOWED_TRANSITIONS: Dict[str, set] = {
    INCIDENT_STATUS_DETECTED: {INCIDENT_STATUS_ASSESSING, INCIDENT_STATUS_ACKNOWLEDGED},
    INCIDENT_STATUS_ASSESSING: {INCIDENT_STATUS_VERIFIED, INCIDENT_STATUS_DISMISSED},
    INCIDENT_STATUS_VERIFIED: {INCIDENT_STATUS_RESPONDING, INCIDENT_STATUS_DISMISSED},
    INCIDENT_STATUS_ACKNOWLEDGED: {INCIDENT_STATUS_RESPONDING, INCIDENT_STATUS_DISMISSED},
    INCIDENT_STATUS_RESPONDING: {INCIDENT_STATUS_RESOLVED},
    INCIDENT_STATUS_RESOLVED: set(),
    INCIDENT_STATUS_DISMISSED: set(),
}

ACTIVE_STATUSES = {INCIDENT_STATUS_DETECTED, INCIDENT_STATUS_ASSESSING,
                    INCIDENT_STATUS_VERIFIED, INCIDENT_STATUS_ACKNOWLEDGED,
                    INCIDENT_STATUS_RESPONDING}

# Criteria eligible for automatic incident creation. LOW / OUTSIDE_PROXIMITY
# correlations never auto-create an incident (documented behaviour).
ELIGIBLE_CORRELATION_LEVELS = {"HIGH", "MEDIUM"}


class IncidentNotFoundError(LookupError):
    """Raised when an incident does not exist."""


class InvalidStatusError(ValueError):
    """Raised for a status value outside the defined lifecycle."""


class InvalidTransitionError(ValueError):
    """Raised when a lifecycle transition is not permitted."""


class IncidentService:
    # ------------------------------------------------------------------ rules
    @staticmethod
    def calculate_priority(correlation_level: Optional[str],
                           forest_risk_level: Optional[str]) -> str:
        """Deterministic operational priority rule (transparent — not AI).

        PRIORITY RULES (exact):
            CRITICAL ⇔ correlation HIGH  AND forest risk CRITICAL or HIGH
            HIGH     ⇔ correlation HIGH  AND forest risk MODERATE/LOW/UNKNOWN
                   OR correlation MEDIUM AND forest risk CRITICAL or HIGH
            MEDIUM   ⇔ correlation MEDIUM AND forest risk MODERATE/LOW/UNKNOWN
            LOW      ⇔ correlation LOW   (only reachable via explicit request)

        Satellite confidence is preserved as incident.satelliteConfidence and
        does not alter these tiers. When forest risk is unknown it is treated
        as the lowest tier (no fabricated elevated-risk signal).
        """
        level = (correlation_level or "").upper()
        risk = _normalize_risk(forest_risk_level)
        if level not in ("HIGH", "MEDIUM", "LOW"):
            return "LOW"
        if level == "HIGH" and risk in ("critical", "high"):
            return "CRITICAL"
        if level == "HIGH":
            return "HIGH"
        if level == "MEDIUM" and risk in ("critical", "high"):
            return "HIGH"
        if level == "MEDIUM":
            return "MEDIUM"
        return "LOW"

    @staticmethod
    def is_eligible(correlation_level: Optional[str]) -> bool:
        return (correlation_level or "").upper() in ELIGIBLE_CORRELATION_LEVELS

    # ------------------------------------------------------------- read side
    @staticmethod
    async def get_incident(incident_id: str) -> Optional[FireIncident]:
        document = await get_database().fire_incidents.find_one(
            {"incidentId": incident_id}, {"_id": False}
        )
        return FireIncident.model_validate(document) if document else None

    @staticmethod
    async def get_incident_by_fire(fire_id: str) -> Optional[FireIncident]:
        document = await get_database().fire_incidents.find_one(
            {"fireId": fire_id}, {"_id": False}
        )
        return FireIncident.model_validate(document) if document else None

    @staticmethod
    async def list_incidents(
        status: Optional[str] = None,
        priority: Optional[str] = None,
        forest_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[FireIncident]:
        query = {}
        if status:
            query["status"] = str(status).upper()
        if priority:
            query["priority"] = str(priority).upper()
        if forest_id:
            query["forestId"] = forest_id
        documents = await get_database().fire_incidents.find(
            query, {"_id": False}
        ).sort("createdAt", -1).limit(limit).to_list(None)
        return [FireIncident.model_validate(document) for document in documents]

    @staticmethod
    async def list_active_incidents(limit: int = 100) -> List[FireIncident]:
        """Incidents not yet RESOLVED or DISMISSED — never historical."""
        documents = await get_database().fire_incidents.find(
            {"status": {"$nin": [INCIDENT_STATUS_RESOLVED, INCIDENT_STATUS_DISMISSED]}},
            {"_id": False},
        ).sort("createdAt", -1).limit(limit).to_list(None)
        return [FireIncident.model_validate(document) for document in documents]

    # ----------------------------------------------------------- creation
    @staticmethod
    async def create_incident_from_fire(
        fire: FireDetection, allow_low: bool = False
    ) -> Dict:
        """Create an incident for a real detection, or return the existing one.

        Returns {"status", "created", "incident"|None, "reason"}:
            status  "created" | "existing" | "not_eligible"
        Idempotent: a second call for the same fireId returns the existing
        incident without inserting a duplicate.
        """
        existing = await IncidentService.get_incident_by_fire(fire.fire_id)
        if existing:
            return {
                "status": "existing",
                "created": False,
                "incident": existing.model_dump(by_alias=True, mode="json"),
                "reason": f"incident already exists for fire {fire.fire_id}",
            }

        correlation = await FireCorrelationService.correlate_fire(fire)
        correlation_level = correlation.get("correlationLevel") or "OUTSIDE_PROXIMITY"

        eligible = IncidentService.is_eligible(correlation_level)
        if not eligible and not (allow_low and correlation_level == "LOW"):
            return {
                "status": "not_eligible",
                "created": False,
                "incident": None,
                "reason": (
                    f"correlation {correlation_level} is not meaningful enough "
                    "to auto-create an incident (requires HIGH or MEDIUM)"
                ),
                "fireId": fire.fire_id,
                "correlationLevel": correlation_level,
            }

        nearest = correlation.get("nearestForest") or {}
        priority = IncidentService.calculate_priority(
            correlation_level, nearest.get("riskLevel")
        )
        now = datetime.now(timezone.utc)
        incident = FireIncident(
            incident_id=uuid.uuid4().hex,
            fire_id=fire.fire_id,
            forest_id=nearest.get("forestId"),
            forest_name=nearest.get("forestName"),
            latitude=fire.latitude,
            longitude=fire.longitude,
            distance_km=correlation.get("distanceKm"),
            relationship=correlation.get("relationship"),
            correlation_level=correlation_level,
            forest_risk_level=nearest.get("riskLevel"),
            forest_risk_score=nearest.get("riskScore"),
            satellite_confidence=fire.confidence,
            satellite_detected_at=fire.detected_at,
            status=INCIDENT_STATUS_DETECTED,
            priority=priority,
            created_at=now,
            updated_at=now,
        )

        payload = incident.model_dump(by_alias=True)
        try:
            await get_database().fire_incidents.insert_one(payload)
        except DuplicateKeyError:
            # Unique fireId index guard — concurrent duplicate creation.
            existing = await IncidentService.get_incident_by_fire(fire.fire_id)
            if existing:
                return {
                    "status": "existing",
                    "created": False,
                    "incident": existing.model_dump(by_alias=True, mode="json"),
                    "reason": f"incident already exists for fire {fire.fire_id}",
                }
            raise
        return {
            "status": "created",
            "created": True,
            "incident": incident.model_dump(by_alias=True, mode="json"),
            "reason": None,
        }

    # ------------------------------------------------- citizen report promotion
    @staticmethod
    async def create_incident_from_citizen_report(
        report: CitizenFireReport,
        correlation: Optional[Dict] = None,
        evidence: Optional[Dict] = None,
        timeline: Optional[List[Dict]] = None,
    ) -> Dict:
        """Promote a real citizen fire report into an existing FireIncident.

        Returns {"status", "created", "incident"|None, "reason"}:
            status  "created" | "existing" | "not_eligible"

        Reuses the existing eligibility gate and priority engine without
        duplicating them. Idempotent: the unique fireId index is keyed on the
        citizen report ID (also stored as sourceReportId), so repeated
        analysis never inserts a duplicate incident.
        """
        existing = await IncidentService.get_incident_by_fire(report.report_id)
        if existing:
            return {
                "status": "existing",
                "created": False,
                "incident": existing.model_dump(by_alias=True, mode="json"),
                "reason": f"incident already exists for citizen report {report.report_id}",
            }

        correlation_level = (correlation or {}).get("correlationLevel") or "OUTSIDE_PROXIMITY"
        if not IncidentService.is_eligible(correlation_level):
            return {
                "status": "not_eligible",
                "created": False,
                "incident": None,
                "reason": (
                    f"correlation {correlation_level} is not meaningful enough "
                    "to promote a citizen report into an incident (requires HIGH or MEDIUM)"
                ),
                "reportId": report.report_id,
                "correlationLevel": correlation_level,
            }

        nearest = (correlation or {}).get("nearestForest") or {}
        priority = IncidentService.calculate_priority(
            correlation_level, nearest.get("riskLevel")
        )
        now = datetime.now(timezone.utc)
        incident = FireIncident(
            incident_id=uuid.uuid4().hex,
            fire_id=report.report_id,
            source_type="CITIZEN_REPORT",
            source_report_id=report.report_id,
            evidence_sources=list((evidence or {}).get("sources") or []),
            correlation_event_id=(correlation or {}).get("correlationEventId"),
            forest_id=nearest.get("forestId"),
            forest_name=nearest.get("forestName"),
            latitude=report.latitude,
            longitude=report.longitude,
            distance_km=correlation.get("distanceKm"),
            relationship=correlation.get("relationship"),
            correlation_level=correlation_level,
            forest_risk_level=nearest.get("riskLevel"),
            forest_risk_score=nearest.get("riskScore"),
            status=INCIDENT_STATUS_DETECTED,
            priority=priority,
            timeline=list(timeline or []),
            created_at=now,
            updated_at=now,
        )

        payload = incident.model_dump(by_alias=True)
        try:
            await get_database().fire_incidents.insert_one(payload)
        except DuplicateKeyError:
            # Unique fireId index guard — concurrent duplicate promotion.
            existing = await IncidentService.get_incident_by_fire(report.report_id)
            if existing:
                return {
                    "status": "existing",
                    "created": False,
                    "incident": existing.model_dump(by_alias=True, mode="json"),
                    "reason": f"incident already exists for citizen report {report.report_id}",
                }
            raise
        return {
            "status": "created",
            "created": True,
            "incident": incident.model_dump(by_alias=True, mode="json"),
            "reason": None,
        }

    # ------------------------------------------------------------ lifecycle
    @staticmethod
    async def update_incident_status(
        incident_id: str, new_status: str, actor_type: str = "OPERATOR"
    ) -> FireIncident:
        incident = await IncidentService.get_incident(incident_id)
        if incident is None:
            raise IncidentNotFoundError(f"incident {incident_id} not found")

        normalized = str(new_status).strip().upper()
        if normalized not in VALID_STATUSES:
            raise InvalidStatusError(
                f"invalid status {new_status!r}; allowed: {sorted(VALID_STATUSES)}"
            )
        allowed = ALLOWED_TRANSITIONS.get(incident.status, set())
        if normalized not in allowed:
            raise InvalidTransitionError(
                f"transition {incident.status} → {normalized} not allowed; "
                f"permitted from {incident.status}: {sorted(allowed)}"
            )

        now = datetime.now(timezone.utc)
        timeline_event = {
            "event": "status_changed",
            "at": now.isoformat(),
            "previousStatus": incident.status,
            "newStatus": normalized,
            "actorType": actor_type,
        }
        await get_database().fire_incidents.update_one(
            {"incidentId": incident_id},
            {
                "$set": {"status": normalized, "updatedAt": now},
                "$push": {"timeline": timeline_event},
            },
        )
        updated = await IncidentService.get_incident(incident_id)
        if updated is None:  # pragma: no cover — read-back guard
            raise IncidentNotFoundError(f"incident {incident_id} not found")
        return updated

    # ------------------------------------------------ resource intelligence
    @staticmethod
    async def get_incident_resources(
        incident_id: str,
        resource_type: Optional[str] = None,
        radius_km: Optional[float] = None,
        limit: int = 100,
    ) -> Dict:
        """Ranked emergency resources near a real incident (Step 14.5).

        Missing incident → IncidentNotFoundError (route maps to 404).
        Empty resource pool → honest empty result, never fabricated.
        """
        incident = await IncidentService.get_incident(incident_id)
        if incident is None:
            raise IncidentNotFoundError(f"incident {incident_id} not found")
        return await ResponseResourceService.get_incident_resources(
            incident, resource_type=resource_type, radius_km=radius_km, limit=limit
        )

    @staticmethod
    async def get_incident_nearest_resource(
        incident_id: str,
        resource_type: Optional[str] = None,
        radius_km: Optional[float] = None,
    ) -> Dict:
        incident = await IncidentService.get_incident(incident_id)
        if incident is None:
            raise IncidentNotFoundError(f"incident {incident_id} not found")
        return await ResponseResourceService.get_incident_nearest_resource(
            incident, resource_type=resource_type, radius_km=radius_km
        )

    # --------------------------------------------- resource assignments
    @staticmethod
    async def get_assignments(incident_id: str) -> List[Dict]:
        incident = await IncidentService.get_incident(incident_id)
        if incident is None:
            raise IncidentNotFoundError(f"incident {incident_id} not found")
        return list(incident.assignments or [])

    @staticmethod
    async def assign_resource(incident_id: str, resource_id: str) -> Dict:
        incident = await IncidentService.get_incident(incident_id)
        if incident is None:
            raise IncidentNotFoundError(f"incident {incident_id} not found")

        existing = incident.assignments or []
        for a in existing:
            if a.get("resourceId") == resource_id:
                raise ValueError(
                    f"resource {resource_id} is already assigned to incident {incident_id}"
                )

        resource = await ResponseResourceService.get_resource(resource_id)
        if resource is None:
            raise ValueError(f"resource {resource_id} not found")
        if resource.get("isTest"):
            raise ValueError("test resources are not assignable")
        if resource.get("available") is False:
            raise ValueError("unavailable resources are not assignable")
        if not resource.get("verified"):
            raise ValueError("only verified resources may be assigned")

        now = datetime.now(timezone.utc)
        assignment = {
            "resourceId": resource_id,
            "resourceType": resource.get("resourceType"),
            "incidentId": incident_id,
            "assignedAt": now.isoformat(),
            "status": "ASSIGNED",
        }
        await get_database().fire_incidents.update_one(
            {"incidentId": incident_id},
            {
                "$push": {"assignments": assignment},
                "$set": {"updatedAt": now},
            },
        )
        timeline_event = {
            "event": "resource_assigned",
            "at": now.isoformat(),
            "resourceId": resource_id,
            "actorType": "OPERATOR",
        }
        await get_database().fire_incidents.update_one(
            {"incidentId": incident_id},
            {"$push": {"timeline": timeline_event}},
        )
        updated = await IncidentService.get_incident(incident_id)
        return updated.assignments[-1] if updated and updated.assignments else assignment

    @staticmethod
    async def update_assignment(incident_id: str, resource_id: str, status: str) -> Dict:
        incident = await IncidentService.get_incident(incident_id)
        if incident is None:
            raise IncidentNotFoundError(f"incident {incident_id} not found")

        valid_assignment_statuses = {"ASSIGNED", "ACKNOWLEDGED", "COMPLETED", "CANCELLED"}
        if status not in valid_assignment_statuses:
            raise ValueError(f"invalid assignment status {status!r}")

        assignments = incident.assignments or []
        target = None
        for i, a in enumerate(assignments):
            if a.get("resourceId") == resource_id:
                target = i
                break
        if target is None:
            raise ValueError(
                f"resource {resource_id} is not assigned to incident {incident_id}"
            )

        now = datetime.now(timezone.utc)
        assignments[target]["status"] = status
        assignments[target]["updatedAt"] = now.isoformat()

        await get_database().fire_incidents.update_one(
            {"incidentId": incident_id},
            {"$set": {"assignments": assignments, "updatedAt": now}},
        )

        event_map = {
            "ACKNOWLEDGED": "resource_acknowledged",
            "COMPLETED": "resource_completed",
            "CANCELLED": "resource_completed",
        }
        timeline_event = {
            "event": event_map.get(status, "resource_assigned"),
            "at": now.isoformat(),
            "resourceId": resource_id,
            "actorType": "OPERATOR",
        }
        await get_database().fire_incidents.update_one(
            {"incidentId": incident_id},
            {"$push": {"timeline": timeline_event}},
        )
        return assignments[target]

    @staticmethod
    async def get_timeline(incident_id: str) -> List[Dict]:
        incident = await IncidentService.get_incident(incident_id)
        if incident is None:
            raise IncidentNotFoundError(f"incident {incident_id} not found")
        return list(incident.timeline or [])


def _normalize_risk(level: Optional[str]) -> Optional[str]:
    if not level:
        return None
    lvl = str(level).strip().lower()
    if lvl == "medium":
        return "moderate"
    if lvl in ("low", "moderate", "high", "critical", "unknown"):
        return lvl
    return None