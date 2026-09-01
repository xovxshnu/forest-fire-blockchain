from fastapi import APIRouter, HTTPException, Query
from typing import List, Optional
from app.models.zone import Zone
from app.services.zone_service import ZoneService

router = APIRouter(prefix="/zones", tags=["Zones"])

@router.get("", response_model=List[Zone])
async def get_zones():
    return await ZoneService.get_all_zones()

@router.get("/search", response_model=List[Zone])
async def search_zones(
    name: Optional[str] = None, 
    state: Optional[str] = None, 
    district: Optional[str] = None
):
    return await ZoneService.search_zones(name=name, state=state, district=district)

@router.post("/{zone_id}/toggle-monitoring")
async def toggle_monitoring(zone_id: str, enabled: bool):
    zone = await ZoneService.get_zone_by_id(zone_id)
    if not zone:
        raise HTTPException(status_code=404, detail=f"Zone {zone_id} not found")
    # Verified real forests have no telemetered sensors yet. Running the
    # monitoring loop against them would fabricate weather/risk inputs, and
    # could emit HIGH/CRITICAL predictions (and real Ethereum transactions).
    # Reject toggling until real sensor data exists for the forest.
    if zone.is_real_forest:
        raise HTTPException(
            status_code=400,
            detail=f"Monitoring cannot be enabled for {zone.name}: no telemetry sensors deployed yet",
        )
    await ZoneService.toggle_monitoring(zone_id, enabled)
    return {"message": "Monitoring updated"}

@router.get("/{zone_id}", response_model=Zone)
async def get_zone(zone_id: str):
    zone = await ZoneService.get_zone_by_id(zone_id)
    if not zone:
        raise HTTPException(status_code=404, detail=f"Zone {zone_id} not found")
    return zone
