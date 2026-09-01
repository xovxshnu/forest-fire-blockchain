from fastapi import APIRouter, HTTPException
from app.services.zone_service import ZoneService
from typing import List, Optional
from app.models.base import CamelModel

router = APIRouter(tags=["Prevention"])

class PreventionRecommendation(CamelModel):
    recommended: Optional[List[str]] = None
    prevention_priority: Optional[str] = None

@router.get("/prevention-recommendation", response_model=PreventionRecommendation)
async def get_prevention_recommendation(zone_id: str):
    zone = await ZoneService.get_zone_by_id(zone_id)
    if not zone:
        raise HTTPException(status_code=404, detail=f"Zone {zone_id} not found")
    # Verified real forests have no live telemetry yet, so there is nothing
    # to base prevention actions on — return a neutral state instead of 500ing.
    if zone.is_real_forest and (not zone.recommended or not zone.prevention_priority):
        return PreventionRecommendation(
            recommended=["Enable live monitoring for this forest to generate risk-based prevention actions."],
            prevention_priority="unknown",
        )
    return PreventionRecommendation(
        recommended=zone.recommended or [],
        prevention_priority=zone.prevention_priority or "unknown"
    )
