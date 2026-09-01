"""Internal, manual FIRMS ingestion trigger.

Kept strictly separate from the public read API (/fires is read-only). This
endpoint is an operational/manual control: it performs ONE controlled live
FIRMS request and persists validated detections to MongoDB.

Guarantees:
    - never runs without a configured FIRMS_API_KEY (503 otherwise)
    - never exposes the API key in any response field or error detail
    - never auto-triggers on frontend requests (no scheduler here)
    - returns only non-secret ingestion summary counts
"""
from fastapi import APIRouter, HTTPException, Query

from app.services.firms_service import (
    DEFAULT_FIRMS_AREA,
    FIRMSConfigError,
    FIRMSValidationError,
    FIRMSService,
    FIRMSTransportError,
    VALID_FIRMS_SOURCES,
)

router = APIRouter(prefix="/admin/fires", tags=["Internal"])


@router.post("/ingest")
async def run_manual_ingest(
    area: str = Query(DEFAULT_FIRMS_AREA),
    source: str = Query("VIIRS_SNPP_NRT"),
    day_range: int = Query(1, ge=1, le=5),
):
    if not FIRMSService.is_configured():
        raise HTTPException(status_code=503, detail="FIRMS_API_KEY is not configured")
    if source not in VALID_FIRMS_SOURCES:
        raise HTTPException(status_code=422, detail=f"Unsupported FIRMS source: {source}")
    try:
        return await FIRMSService.ingest(area=area, source=source, day_range=day_range)
    except FIRMSValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FIRMSTransportError as exc:
        # FIRMSTransportError messages are already scrubbed (keyed URL removed).
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except FIRMSConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc