
from fastapi import APIRouter
from app.models.predict import PredictInput

router = APIRouter(tags=["Debug"])

@router.get("/debug/fields")
async def get_fields():
    return {"fields": list(PredictInput.model_fields.keys())}

