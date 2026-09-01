"""Fire incident intelligence API.

Read:        GET  /incidents            (filtered, bounded, newest first)
             GET  /incidents/active     (not RESOLVED/DISMISSED)
             GET  /incidents/{incident_id}
Create:      POST /incidents/from-fire/{fire_id}
Update:      PATCH /incidents/{incident_id}/status   (validated lifecycle)

Incidents are created ONLY from real, persisted FIRMS detections with a
meaningful spatial correlation (HIGH/MEDIUM). Repeated creation for the same
fire is idempotent (fireId). No fabricated incidents.
"""
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.models.fire_incident import FireIncident
from app.services.fire_service import FireService
from app.services.incident_service import (
    IncidentNotFoundError,
    IncidentService,
    InvalidStatusError,
    InvalidTransitionError,
)
from app.services.response_resource_service import ResourceValidationError

router = APIRouter(prefix="/incidents", tags=["Incidents"])


def _dump(incident: FireIncident) -> dict:
    return incident.model_dump(by_alias=True, mode="json")


@router.get("", response_model=List[FireIncident])
async def get_incidents(
    status: Optional[str] = None,
    priority: Optional[str] = None,
    forest_id: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
):
    return await IncidentService.list_incidents(
        status=status, priority=priority, forest_id=forest_id, limit=limit
    )


@router.get("/active", response_model=List[FireIncident])
async def get_active_incidents(limit: int = Query(100, ge=1, le=500)):
    """Incidents not in RESOLVED/DISMISSED — current activity only."""
    return await IncidentService.list_active_incidents(limit=limit)


@router.get("/{incident_id}", response_model=FireIncident)
async def get_incident(incident_id: str):
    incident = await IncidentService.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    return incident


@router.get("/{incident_id}/resources")
async def get_incident_resources_endpoint(
    incident_id: str,
    resource_type: Optional[str] = None,
    radius_km: Optional[float] = None,
    limit: int = Query(100, ge=1, le=500),
):
    """Ranked emergency resources near a real incident (Step 14.5).

    404 → incident does not exist. An empty resource pool is a valid 200 —
    the response never fabricates resources.
    """
    try:
        return await IncidentService.get_incident_resources(
            incident_id,
            resource_type=resource_type,
            radius_km=radius_km,
            limit=limit,
        )
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResourceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{incident_id}/resources/nearest")
async def get_incident_nearest_resource_endpoint(
    incident_id: str,
    resource_type: Optional[str] = None,
    radius_km: Optional[float] = None,
):
    """The single nearest eligible resource to a real incident.

    nearest is null (a valid 200) when no eligible resource exists — never
    fabricated.
    """
    try:
        return await IncidentService.get_incident_nearest_resource(
            incident_id, resource_type=resource_type, radius_km=radius_km
        )
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResourceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/from-fire/{fire_id}")
async def create_incident_from_fire_endpoint(fire_id: str):
    """Create an incident for a real detection (idempotent by fireId).

    404 → the fire detection does not exist.
    A fire with LOW / OUTSIDE_PROXIMITY correlation returns a clear
    non-incident result (not a fabricated incident).
    """
    fire = await FireService.get_fire_by_id(fire_id)
    if fire is None:
        raise HTTPException(status_code=404, detail=f"Fire detection {fire_id} not found")

    result = await IncidentService.create_incident_from_fire(fire)
    if result["status"] == "created":
        return result["incident"], 201
    return result


class StatusUpdate(BaseModel):
    status: str
    actorType: Optional[str] = None


@router.patch("/{incident_id}/status", response_model=FireIncident)
async def update_incident_status_endpoint(
    incident_id: str, body: StatusUpdate,
):
    try:
        actor_type = getattr(body, "actorType", None) or "OPERATOR"
        incident = await IncidentService.update_incident_status(
            incident_id, body.status, actor_type=actor_type
        )
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (InvalidStatusError, InvalidTransitionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return incident


@router.get("/{incident_id}/resources/assignments")
async def get_incident_assignments_endpoint(incident_id: str):
    """List resource assignments for an incident."""
    try:
        return await IncidentService.get_assignments(incident_id)
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{incident_id}/resources")
async def assign_incident_resource_endpoint(incident_id: str, body: dict):
    """Assign a verified response resource to an incident."""
    resource_id = body.get("resourceId")
    if not resource_id:
        raise HTTPException(status_code=422, detail="resourceId is required")
    try:
        assignment = await IncidentService.assign_resource(incident_id, resource_id)
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return assignment


@router.patch("/{incident_id}/resources/{resource_id}")
async def update_incident_resource_assignment_endpoint(
    incident_id: str, resource_id: str, body: dict,
):
    """Update the status of a resource assignment (ASSIGNED/ACKNOWLEDGED/COMPLETED/CANCELLED)."""
    status = body.get("status")
    if not status:
        raise HTTPException(status_code=422, detail="status is required")
    try:
        assignment = await IncidentService.update_assignment(incident_id, resource_id, status)
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return assignment


@router.get("/{incident_id}/timeline")
async def get_incident_timeline_endpoint(incident_id: str):
    """Return the operational timeline for an incident."""
    try:
        return {"timeline": await IncidentService.get_timeline(incident_id)}
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc