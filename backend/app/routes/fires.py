"""Fire detection read API + fire→forest spatial correlation.

Endpoints return only real persisted detections. An empty result means the
database has no detections — it is never an assertion about real-world
fire activity. Correlation (GET /fires/.../correlation) is computed on demand
from fire_detections + zones and is never persisted.
"""
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.models.fire_detection import FireDetection
from app.services.fire_correlation_service import (
    CorrelationValidationError,
    FireCorrelationService,
)
from app.services.fire_service import FireService

router = APIRouter(prefix="/fires", tags=["Fires"])


def _parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid ISO datetime: {value!r}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


@router.get("", response_model=List[FireDetection])
async def get_fires(
    start: Optional[str] = None,
    end: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
):
    detections = await FireService.list_fire_detections(
        start=_parse_iso_datetime(start),
        end=_parse_iso_datetime(end),
        limit=limit,
    )
    return detections


@router.get("/nearby", response_model=List[FireDetection])
async def get_nearby_fires(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
    radius_km: float = Query(50.0, ge=0.1, le=5000.0),
    limit: int = Query(100, ge=1, le=500),
):
    return await FireService.get_nearby_fires(lat, lng, radius_km, limit)


@router.get("/correlations", response_model=List[dict])
async def get_fire_correlations(limit: int = Query(50, ge=1, le=100)):
    """Bulk spatial correlation for recent detections (bounded — never global).

    A detection whose nearest zone lies beyond the proximity radius yields
    nearestForest=null / relationship=OUTSIDE_PROXIMITY, never a 404.
    """
    fires = await FireService.list_fire_detections(limit=limit)
    return await FireCorrelationService.correlate_fires(fires, limit=limit)


@router.get("/{fire_id}/correlation")
async def get_fire_correlation(fire_id: str):
    """Determine the nearest forest and correlation for one detection.

    404 means the fire detection does not exist. A fire with no nearby forest
    is a valid 200 with relationship=OUTSIDE_PROXIMITY.
    """
    detection = await FireService.get_fire_by_id(fire_id)
    if detection is None:
        raise HTTPException(status_code=404, detail=f"Fire detection {fire_id} not found")
    try:
        return await FireCorrelationService.correlate_fire(detection)
    except CorrelationValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{fire_id}", response_model=FireDetection)
async def get_fire(fire_id: str):
    detection = await FireService.get_fire_by_id(fire_id)
    if detection is None:
        raise HTTPException(status_code=404, detail=f"Fire detection {fire_id} not found")
    return detection