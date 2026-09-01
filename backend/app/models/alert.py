from app.models.base import CamelModel
from typing import Optional

class Alert(CamelModel):
    id: str
    tier: str  # prevention_notice, critical_prevention_alert, emergency_alert
    title: str
    message: str
    timestamp: str
    zone_id: str
    zone_name: str
    blockchain_record_id: Optional[str] = None
