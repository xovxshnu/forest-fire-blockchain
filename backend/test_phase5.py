import asyncio
from app.db import connect_db
from app.services.zone_service import ZoneService

async def run():
    await connect_db()
    # Test search
    zones = await ZoneService.search_zones(name='Chennai')
    print(f"Search results count: {len(zones)}")
    
    # Test toggle
    success = await ZoneService.toggle_monitoring(zones[0].id, True)
    print(f"Toggle monitoring success: {success}")
    
    # Verify toggle
    zones = await ZoneService.search_zones(name='Chennai')
    print(f"Monitoring enabled: {zones[0].monitoring_enabled}")

if __name__ == '__main__':
    asyncio.run(run())
