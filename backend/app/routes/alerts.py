from fastapi import APIRouter
from typing import List
from app.models.alert import Alert
from app.services.alert_service import AlertService

router = APIRouter(prefix="/alerts", tags=["Alerts"])

@router.get("", response_model=List[Alert])
async def get_alerts():
    return await AlertService.get_all_alerts()
