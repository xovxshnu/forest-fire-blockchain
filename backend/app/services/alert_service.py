from typing import List

from app.db import get_database
from app.models.alert import Alert

class AlertService:
    @staticmethod
    async def get_all_alerts() -> List[Alert]:
        documents = await get_database().alerts.find({}, {"_id": False}).to_list(None)
        return [Alert.model_validate(document) for document in documents]
