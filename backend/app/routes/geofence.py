"""Consent-based geofencing API (Phase 5).

    POST /geofence/evaluate

Evaluates registered demo students/residents against a Phase-4 PREDICTED
danger-zone polygon. The polygon is an ESTIMATE, NOT an official evacuation
boundary. No SMS, no responder notification, no road closure is triggered here.

Privacy: responses carry only safe identifiers (id, display name, district,
status). Raw phone numbers are never exposed and never logged; users without
explicit `consentSms == True` are counted as excluded and never evaluated.
"""
from typing import Optional

from fastapi import APIRouter

from app.models.geofence import GeofenceEvaluateInput, GeofenceEvaluateResponse
from app.services.geofencing_service import DemoUserService, GeofencingService

router = APIRouter(prefix="/geofence", tags=["Geofence"])


@router.post("/evaluate", response_model=GeofenceEvaluateResponse)
async def geofence_evaluate(input_: GeofenceEvaluateInput):
    """Evaluate consenting demo users inside/outside the predicted polygon.

    When `users` is omitted the registered `demo_users` collection is loaded.
    `incidentId`/`fireId` are echoed for tracking; because the Phase-4 polygon
    is not persisted, identifier-only requests resolve to UNAVAILABLE.
    """
    users = input_.users
    if users is None:
        users = await DemoUserService.list_users()
    return GeofencingService.evaluate(
        users=users,
        danger_zone_polygon=input_.danger_zone_polygon,
        incident_id=input_.incident_id,
        fire_id=input_.fire_id,
    )