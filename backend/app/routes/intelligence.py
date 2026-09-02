"""End-to-end incident workflow API (Phase 11).

POST /intelligence/run      — orchestrate every existing subsystem against one
                             EXISTING reference (fireId | incidentId |
                             citizenReportId). Partial-success semantics: each
                             section reports ok / unavailable / not_run /
                             error and the timeline captures the honest order.
GET  /intelligence/runs/{id} — retrieve a past run record.
"""
from fastapi import APIRouter, HTTPException

from app.models.incident_workflow import WorkflowRunInput
from app.services.incident_intelligence_service import (
    IncidentIntelligenceService,
    IncidentReferenceNotFoundError,
)

router = APIRouter(prefix="/intelligence", tags=["incident-intelligence"])


@router.post("/run", summary="Run the end-to-end incident workflow")
async def run_workflow(input_: WorkflowRunInput) -> dict:
    try:
        reference_kind, reference_id = input_.resolved_reference()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    options = {
        "temporalSequence": input_.temporal_sequence,
        "region": input_.region,
        "elapsedHours": input_.elapsed_hours,
        "windSpeedKmh": input_.wind_speed_kmh,
        "windDirectionFromDegrees": input_.wind_direction_from_degrees,
        "temperatureC": input_.temperature_c,
        "humidityPercent": input_.humidity_percent,
        "vegetation": input_.vegetation,
        "promoteIncident": input_.promote_incident,
        "requestSms": input_.request_sms,
        "recordBlockchain": input_.record_blockchain,
        "roadDataReference": input_.road_data_reference,
    }
    try:
        return await IncidentIntelligenceService.run_workflow(
            reference_kind=reference_kind,
            reference_id=reference_id,
            options=options,
        )
    except IncidentReferenceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/runs/{run_id}", summary="Retrieve a persisted workflow run")
async def get_workflow_run(run_id: str) -> dict:
    run = await IncidentIntelligenceService.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"workflow run {run_id} not found")
    return run