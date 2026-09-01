import os
from typing import Optional

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo.errors import CollectionInvalid

# Load environment variables
load_dotenv()

DATABASE_NAME = "forest_fire_db"
COLLECTIONS = ("zones", "alerts", "blockchain_records", "monitoring_history", "fire_detections", "fire_incidents", "response_resources", "citizen_fire_reports")

_client: Optional[AsyncIOMotorClient] = None
_database: Optional[AsyncIOMotorDatabase] = None


async def connect_db() -> None:
    """Create the application's one MongoDB client and required collections."""
    global _client, _database

    mongo_uri = os.getenv("MONGO_URI")
    if not mongo_uri:
        raise RuntimeError("MONGO_URI must be set before starting the API")

    _client = AsyncIOMotorClient(mongo_uri, serverSelectionTimeoutMS=5000)
    await _client.admin.command("ping")
    _database = _client[DATABASE_NAME]

    for collection_name in COLLECTIONS:
        try:
            await _database.create_collection(collection_name)
        except CollectionInvalid:
            # MongoDB raises this when the collection already exists.
            pass

    await _database.zones.create_index("id", unique=True)
    await _database.alerts.create_index("id", unique=True)
    await _database.blockchain_records.create_index("id", unique=True)
    await _database.monitoring_history.create_index([("zone_id", 1), ("scanned_at", -1)])

    # Fire detections (NASA FIRMS) — idempotent index setup:
    # 1. unique sourceId → ingestion deduplication guard
    # 2. detectedAt → time-window queries (GET /fires?start=..&end=..)
    # 3. 2dsphere on location → geographic retrieval (GET /fires/nearby)
    await _database.fire_detections.create_index(
        [("sourceId", 1)],
        unique=True,
        partialFilterExpression={"sourceId": {"$type": "string"}},
    )
    await _database.fire_detections.create_index([("detectedAt", -1)])
    await _database.fire_detections.create_index([("location", "2dsphere")])

    # Fire incidents (Phase 5 Step 14.4) — idempotent index setup:
    # 1. unique fireId → one incident per satellite observation (dedup guard)
    # 2. createdAt desc → newest-first listing
    # 3. status / priority / forestId → incident list filtering
    # 4. correlationEventId → corroboration dedup (Step 14.7.7)
    # 5. assignments → resource assignment queries (Step 14.7.10)
    await _database.fire_incidents.create_index("fireId", unique=True)
    await _database.fire_incidents.create_index([("createdAt", -1)])
    await _database.fire_incidents.create_index([("status", 1)])
    await _database.fire_incidents.create_index([("priority", 1)])
    await _database.fire_incidents.create_index([("forestId", 1)])
    await _database.fire_incidents.create_index([("correlationEventId", 1)])
    await _database.fire_incidents.create_index([("assignments.resourceId", 1)])

    # Emergency response resources (Phase 5 Step 14.5) — idempotent setup:
    # 1. unique resourceId → one record per real response asset
    # 2. (resourceType, district) → type/district filter queries
    # 3. isTest → test/mock records isolated from real-response searches
    await _database.response_resources.create_index("resourceId", unique=True)
    await _database.response_resources.create_index(
        [("resourceType", 1), ("district", 1)]
    )
    await _database.response_resources.create_index([("isTest", 1)])

    # Citizen fire reports (Phase 5 Step 14.7) — idempotent index setup:
    # 1. unique reportId → one server-assigned FR-YYYY-NNNNNN ID per report
    # 2. reportedAt desc → newest-first listing (GET /citizen/reports)
    # 3. status → operator status filtering
    await _database.citizen_fire_reports.create_index("reportId", unique=True)
    await _database.citizen_fire_reports.create_index([("reportedAt", -1)])
    await _database.citizen_fire_reports.create_index([("status", 1)])


def get_database() -> AsyncIOMotorDatabase:
    if _database is None:
        raise RuntimeError("Database connection has not been initialized")
    return _database


async def close_db() -> None:
    global _client, _database

    if _client is not None:
        _client.close()
    _client = None
    _database = None
