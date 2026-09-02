"""Live NASA FIRMS read endpoints (Phase 10).

GET /firms/active-fires   one controlled live FIRMS request → normalized
                          observations + freshness metadata. Honest UNAVAILABLE
                          when FIRMS is disabled, missing a key, or the live
                          call fails — the frontend can always distinguish
                          live data from an unavailable state.
GET /firms/capability     non-secret FIRMS configuration status.

Security guarantees (mirror the existing FIRMS code):
    - the API key is read server-side only and never returned in any field
    - FIRMSTransportError messages are already scrubbed of the keyed URL
    - no FIRMS request is ever issued unless FIRMS is enabled AND a key is
      present; a missing key produces an explicit UNAVAILABLE response
"""
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app import config
from app.services.firms_service import (
    FIRMSConfigError,
    FIRMSValidationError,
    FIRMSService,
    FIRMSTransportError,
    VALID_FIRMS_SOURCES,
)

router = APIRouter(prefix="/firms", tags=["FIRMS"])


def _unavailable_payload(reason: str) -> dict:
    """Honest UNAVAILABLE contract for the live read endpoint."""
    return {
        "status": "unavailable",
        "provider": "NASA FIRMS",
        "reason": reason,
        "capability": FIRMSService.config_status(),
        "notice": (
            "NASA FIRMS data is not shown because the integration is "
            "unavailable. No observations are fabricated when FIRMS fails."
        ),
    }


@router.get("/active-fires")
async def get_active_fires(
    west: Optional[float] = Query(None, ge=-180.0, le=180.0),
    south: Optional[float] = Query(None, ge=-90.0, le=90.0),
    east: Optional[float] = Query(None, ge=-180.0, le=180.0),
    north: Optional[float] = Query(None, ge=-90.0, le=90.0),
    lat: Optional[float] = Query(None, ge=-90.0, le=90.0),
    lng: Optional[float] = Query(None, ge=-180.0, le=180.0),
    radius_km: Optional[float] = Query(None, gt=0.0, le=2000.0),
    days: int = Query(1, ge=1, le=5),
    source: str = Query("VIIRS_SNPP_NRT"),
) -> dict:
    """Query live NASA FIRMS active-fire observations.

    Two query modes (mutually exclusive):
      - bbox mode:  west, south, east, north (defaults to the configured
        FIRMS_DEFAULT_AREA, a Tamil Nadu box). No spatial post-filter.
      - point mode: lat + lng (+ radius_km, defaulting to the confirmation
        satellite radius). A bbox is derived and observations are then
        radius-filtered with the existing haversine utility.

    `days` is the FIRMS day-range window (1..5) and `source` one of the
    validated VIIRS/MODIS/LANDSAT area products. We prefer the existing
    VIIRS_SNPP_NRT near-real-time product used throughout the project.
    """
    if source not in VALID_FIRMS_SOURCES:
        raise HTTPException(status_code=422, detail=f"Unsupported FIRMS source: {source}")

    bbox_given = any(v is not None for v in (west, south, east, north))
    point_given = any(v is not None for v in (lat, lng, radius_km))
    if bbox_given and point_given:
        raise HTTPException(
            status_code=422,
            detail="Provide either a bounding box (west/south/east/north) or a point (lat/lng/radius_km), not both.",
        )

    if point_given:
        if lat is None or lng is None:
            raise HTTPException(status_code=422, detail="Point mode requires both lat and lng.")
        if radius_km is None:
            radius_km = config.get_confirmation_satellite_radius_km()
    else:
        if bbox_given and not all(v is not None for v in (west, south, east, north)):
            raise HTTPException(
                status_code=422,
                detail="Bounding-box mode requires all four of west/south/east/north.",
            )
        if not bbox_given:
            try:
                west_s, south_s, east_s, north_s = (
                    float(part.strip())
                    for part in config.get_firms_default_area().split(",")
                )
            except (ValueError, AttributeError):
                raise HTTPException(status_code=422, detail="Invalid configured FIRMS_DEFAULT_AREA.") from None
            west, south, east, north = west_s, south_s, east_s, north_s

    if not config.firms_effective_enabled():
        reason = (
            "NASA FIRMS integration is unavailable because FIRMS_ENABLED is off."
            if not config.get_firms_enabled()
            else "NASA FIRMS integration is unavailable because no API key is configured."
        )
        return _unavailable_payload(reason)

    try:
        return await FIRMSService.fetch_live_observations(
            west=west,
            south=south,
            east=east,
            north=north,
            source=source,
            day_range=days,
            lat=lat,
            lng=lng,
            radius_km=radius_km,
            max_age_hours=config.get_firms_max_age_hours(),
            max_results=config.get_firms_max_results(),
        )
    except FIRMSValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FIRMSConfigError as exc:
        return _unavailable_payload(str(exc))
    except FIRMSTransportError as exc:
        # Message already scrubbed (keyed URL removed) before it reached here.
        return _unavailable_payload(str(exc))


@router.get("/capability")
async def get_capability() -> dict:
    """Non-secret FIRMS capability status for clients (never the API key)."""
    return FIRMSService.config_status()