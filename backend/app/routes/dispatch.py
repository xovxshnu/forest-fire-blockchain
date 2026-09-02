"""Responder dispatch API (Phase 7).

    POST /response/dispatch

Structured, dry-run-first responder dispatch decision for a correlated fire
incident. The engine — never the caller — selects the nearest eligible
verified response resource. The caller CANNOT dictate the responder identity,
and no Phase-7 code path contacts any real emergency dispatch channel (the
built-in responder provider is always the dry-run simulator).

Safety:
  * No dispatch recommendation for FUTURE_RISK-only / NO_CURRENT_FIRE_EVIDENCE
    / UNAVAILABLE / unresolved or conflicting evidence.
  * PROBABLE always stays at human-review (recommendation) level.
  * Real assignment records are only ever created when the incident is
    CONFIRMED, DISPATCH_AUTO_ASSIGN=true and the request sets autoAssign=true.
"""
from fastapi import APIRouter, HTTPException

from app.models.dispatch import DispatchInput, DispatchResponse
from app.services.dispatch_service import DispatchService
from app.services.incident_service import IncidentNotFoundError
from app.services.response_resource_service import ResourceValidationError

router = APIRouter(prefix="/response", tags=["Responder Dispatch"])


@router.post("/dispatch", response_model=DispatchResponse)
async def create_dispatch(input_: DispatchInput):
    """Decide a responder dispatch for an incident (dry-run by default)."""
    try:
        service = DispatchService()
        return await service.create_dispatch(input_)
    except IncidentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResourceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc