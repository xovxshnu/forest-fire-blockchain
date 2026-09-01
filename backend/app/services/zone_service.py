import re
from typing import List, Optional

from app.db import get_database
from app.models.zone import Zone


class ZoneService:
    @staticmethod
    async def get_all_zones() -> List[Zone]:
        documents = await get_database().zones.find({}, {"_id": False}).to_list(None)
        return [Zone.model_validate(document) for document in documents]

    @staticmethod
    async def get_zone_by_id(zone_id: str) -> Optional[Zone]:
        document = await get_database().zones.find_one(
            {"id": {"$regex": f"^{re.escape(zone_id)}$", "$options": "i"}},
            {"_id": False},
        )
        return Zone.model_validate(document) if document else None

    @staticmethod
    async def search_zones(name: Optional[str] = None, state: Optional[str] = None, district: Optional[str] = None) -> List[Zone]:
        query = {}
        if name: query["name"] = {"$regex": re.escape(name), "$options": "i"}
        if state: query["state"] = {"$regex": re.escape(state), "$options": "i"}
        if district: query["district"] = {"$regex": re.escape(district), "$options": "i"}
        
        documents = await get_database().zones.find(query, {"_id": False}).to_list(None)
        return [Zone.model_validate(document) for document in documents]

    @staticmethod
    async def toggle_monitoring(zone_id: str, enabled: bool) -> bool:
        result = await get_database().zones.update_one(
            {"id": zone_id},
            {"$set": {"monitoringEnabled": enabled}}
        )
        return result.modified_count > 0

    @staticmethod
    async def get_zone_trend(zone_id: str) -> Optional[List[float]]:
        document = await get_database().zones.find_one(
            {"id": {"$regex": f"^{re.escape(zone_id)}$", "$options": "i"}},
            {"_id": False, "trend": True},
        )
        return document["trend"] if document else None
