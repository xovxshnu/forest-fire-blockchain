"""Road risk / temporary closure recommendation API (Phase 8).

    POST /road-risk/evaluate

Decision-support endpoint. Given a predicted danger-zone polygon (Phase-4
spread model) and road data (inline or an explicitly referenced provider), it
classifies each road as ROAD_AT_RISK / MONITOR / NO_CURRENT_ROAD_RISK and
recommends CLOSURE_RECOMMENDED / MONITOR / NO_RECOMMENDATION accordingly.

Deliberately NOT an official closure service: the response carries a notice
that decisions are recommendations only, and no request path can create,
change or cancel real road closures. With zero road data the endpoint answers
NO_ROAD_DATA honestly instead of fabricating infrastructure.
"""
from fastapi import APIRouter, HTTPException

from app.models.road_risk import RoadRiskInput, RoadRiskResponse
from app.services.geofencing_service import GeofencingError
from app.services.road_risk_service import RoadRiskService

router = APIRouter(prefix="/road-risk", tags=["Road Risk"])


@router.post("/evaluate", response_model=RoadRiskResponse)
async def evaluate_road_risk(input_: RoadRiskInput):
    """Recommend whether forest roads near the danger zone need attention."""
    try:
        return RoadRiskService().evaluate(input_)
    except GeofencingError as exc:
        # Unusable danger polygon — the request cannot be evaluated at all.
        raise HTTPException(status_code=422, detail=str(exc)) from exc