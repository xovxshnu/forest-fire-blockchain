"""Read-side service for persisted fire detections."""
from datetime import datetime
from typing import List, Optional

from app.db import get_database
from app.models.fire_detection import FireDetection


class FireService:
    @staticmethod
    async def list_fire_detections(
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
        limit: int = 100,
    ) -> List[FireDetection]:
        query = {}
        range_filter = {}
        if start is not None:
            range_filter["$gte"] = start
        if end is not None:
            range_filter["$lte"] = end
        if range_filter:
            query["detectedAt"] = range_filter

        documents = await get_database().fire_detections.find(
            query, {"_id": False}
        ).sort("detectedAt", -1).limit(limit).to_list(None)
        return [FireDetection.model_validate(document) for document in documents]

    @staticmethod
    async def get_fire_by_id(fire_id: str) -> Optional[FireDetection]:
        document = await get_database().fire_detections.find_one(
            {"fireId": fire_id},
            {"_id": False},
        )
        return FireDetection.model_validate(document) if document else None

    @staticmethod
    async def get_nearby_fires(
        latitude: float,
        longitude: float,
        radius_km: float = 50.0,
        limit: int = 100,
    ) -> List[FireDetection]:
        """Radial geographic query backed by the fire_detections 2dsphere index."""
        documents = await get_database().fire_detections.find(
            {
                "location": {
                    "$nearSphere": {
                        "$geometry": {
                            "type": "Point",
                            "coordinates": [longitude, latitude],
                        },
                        "$maxDistance": radius_km * 1000,
                    }
                }
            },
            {"_id": False},
        ).limit(limit).to_list(None)
        return [FireDetection.model_validate(document) for document in documents]