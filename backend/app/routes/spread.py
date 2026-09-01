"""Fire-spread prediction API (Phase 4).

Decision-support prototype: returns an ESTIMATED danger-zone polygon, never
an official evacuation boundary. Separate contract — /predict (RandomForest),
/confirmation/fire (Phase 3) and every other endpoint are unchanged.
"""
from fastapi import APIRouter

from app.models.fire_spread import SpreadInput, SpreadResult
from app.services.spread_service import SpreadInputError, predict_spread

router = APIRouter(prefix="/spread", tags=["Spread"])


@router.post("/predict", response_model=SpreadResult)
async def spread_predict(input_: SpreadInput):
    try:
        return predict_spread(input_)
    except SpreadInputError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail=str(exc)) from exc