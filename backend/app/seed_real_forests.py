"""Idempotently seed the verified real Tamil Nadu forest geographic records.

Run from the backend directory after setting MONGO_URI:
    python -m app.seed_real_forests

Safe to run any number of times. It upserts zone records by their stable
`id` and never deletes anything — the demo zones created by `app.seed`
are left untouched.
"""

import asyncio

from pymongo import ReplaceOne

from app.db import close_db, connect_db, get_database
from app.data.tamil_nadu_forests import real_forest_zones


async def seed_real_forests() -> None:
    await connect_db()
    try:
        zones = real_forest_zones()
        operations = [
            ReplaceOne({"id": zone.id}, zone.model_dump(by_alias=True), upsert=True)
            for zone in zones
        ]
        result = await get_database().zones.bulk_write(operations)
        print(
            f"Upserted {len(zones)} real forest zone records "
            f"(matched={result.matched_count}, modified={result.modified_count}, "
            f"upserted={result.upserted_count}). No zones were deleted."
        )
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(seed_real_forests())