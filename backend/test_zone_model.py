import asyncio
from app.db import connect_db, get_database
from app.services.zone_service import ZoneService

async def run():
    await connect_db()
    zones = await ZoneService.get_all_zones()
    print(f"Monitoring enabled: {zones[0].monitoring_enabled}")
    print(f"State: {zones[0].state}")

if __name__ == '__main__':
    asyncio.run(run())
