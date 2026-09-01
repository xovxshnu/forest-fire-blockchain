from datetime import datetime
from app.models.base import CamelModel

class MonitoringRecord(CamelModel):
    zone_id: str
    risk_score: float
    level: str
    scanned_at: datetime
