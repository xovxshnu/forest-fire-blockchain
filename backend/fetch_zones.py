import asyncio
from app.db import connect_db, get_database

async def run():
    await connect_db()
    db = get_database()
    zones = await db.zones.find().to_list(100)
    print(zones)
    # await db.client.close() # get_database doesn't expose client directly here, just use close_db
    from app.db import close_db
    await close_db()

if __name__ == '__main__':
    asyncio.run(run())
