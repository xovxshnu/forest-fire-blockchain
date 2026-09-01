from fastapi import APIRouter
from typing import List
from app.db import get_database
from app.models.monitoring import MonitoringRecord
from datetime import datetime

router = APIRouter(prefix="/monitoring", tags=["Monitoring"])

@router.get("/status")
async def get_monitoring_status():
    from app.services.monitoring_service import MonitoringStatusHolder
    db = get_database()
    monitored_zone_count = await db.zones.count_documents({"monitoringEnabled": True})
    last_scan = await db.monitoring_history.find({}, {"_id": False}).sort("scanned_at", -1).limit(1).to_list(1)
    last_scan_at = last_scan[0]["scanned_at"].isoformat() + "Z" if last_scan else None
    
    return {
        "running": MonitoringStatusHolder.is_running,
        "interval_seconds": MonitoringStatusHolder.interval_seconds,
        "monitored_zone_count": monitored_zone_count,
        "last_scan_at": last_scan_at
    }

@router.get("/history/{zone_id}", response_model=List[MonitoringRecord])
async def get_monitoring_history(zone_id: str):
    db = get_database()
    history = await db.monitoring_history.find(
        {"zone_id": zone_id},
        {"_id": False}
    ).sort("scanned_at", -1).to_list(None)
    
    return history
