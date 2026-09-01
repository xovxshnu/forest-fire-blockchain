import asyncio
from app.services.blockchain_service import BlockchainService
from app.ml.chain_utils import calculate_hash
from app.db import connect_db, close_db, get_database

async def test():
    await connect_db()
    db = get_database()
    
    # 1. Clean test environment (remove chain records, keep legacy)
    await db.blockchain_records.delete_many({"index": {"": True}})
    
    # 2. Test Genesis
    genesis = await BlockchainService.create_genesis_block()
    
    # 3. Test Append
    event_data = {
        "zone_id": "A-17",
        "zone_name": "Nilgiri",
        "event_type": "AI_PREDICTION",
        "fire_probability": 0.75,
        "risk_level": "HIGH"
    }
    block1 = await BlockchainService.append_block(event_data)
    
    # 4. Verify linking
    assert block1.previous_hash == genesis.current_hash
    
    # 5. Verify hashing
    # IMPORTANT: use by_alias=False for snake_case to match dict creation
    block1_dict = block1.model_dump(by_alias=False)
    # The current_hash was added to the record, so it must be removed for verification
    recalculated_hash = calculate_hash(block1_dict)
    assert recalculated_hash == block1.current_hash
    print("Hashing and linking verified.")
    
    await close_db()

if __name__ == "__main__":
    asyncio.run(test())
