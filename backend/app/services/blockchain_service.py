from typing import List, Optional, Dict
import uuid
from datetime import datetime

from app.db import get_database
from app.models.blockchain_record import BlockchainRecord
from app.ml.chain_utils import calculate_hash

class BlockchainService:
    @staticmethod
    async def get_all_records() -> List[BlockchainRecord]:
        documents = await get_database().blockchain_records.find({}, {"_id": False}).to_list(None)
        return [BlockchainRecord.model_validate(document) for document in documents]

    @staticmethod
    async def get_linked_chain() -> List[BlockchainRecord]:
        cursor = get_database().blockchain_records.find({"index": {"$gte": 0}}).sort("index", 1)
        documents = await cursor.to_list(None)
        return [BlockchainRecord.model_validate(document) for document in documents]

    @staticmethod
    async def get_latest_block() -> Optional[BlockchainRecord]:
        doc = await get_database().blockchain_records.find({"index": {"$gte": 0}}).sort("index", -1).limit(1).to_list(1)
        return BlockchainRecord.model_validate(doc[0]) if doc else None

    @staticmethod
    async def create_genesis_block() -> BlockchainRecord:
        genesis_block = {
            "id": str(uuid.uuid4()),
            "timestamp": "2026-08-26T00:00:00Z",
            "zone_id": "0",
            "zone_name": "GENESIS",
            "action": "GENESIS",
            "status": "COMPLETED",
            "index": 0,
            "event_type": "GENESIS",
            "previous_hash": "0" * 64,
        }
        genesis_block["current_hash"] = calculate_hash(genesis_block)
        await get_database().blockchain_records.insert_one(genesis_block)
        return BlockchainRecord.model_validate(genesis_block)

    @staticmethod
    async def append_block(event_data: dict) -> BlockchainRecord:
        latest_block = await BlockchainService.get_latest_block()
        if not latest_block:
            latest_block = await BlockchainService.create_genesis_block()
            
        new_block = {
            "id": str(uuid.uuid4()),
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "zone_id": event_data.get("zone_id", "0"),
            "zone_name": event_data.get("zone_name", "UNKNOWN"),
            "action": event_data.get("action", "AI_PREDICTION"),
            "status": "COMPLETED",
            "index": latest_block.index + 1,
            "event_type": event_data.get("event_type", "AI_PREDICTION"),
            "fire_probability": event_data.get("fire_probability"),
            "risk_level": event_data.get("risk_level"),
            "previous_hash": latest_block.current_hash,
        }
        new_block["current_hash"] = calculate_hash(new_block)
        await get_database().blockchain_records.insert_one(new_block)
        return BlockchainRecord.model_validate(new_block)

    @staticmethod
    async def update_block_ethereum_data(block_id: str, eth_data: Dict):
        update_data = {
            "ethereum_tx_hash": eth_data.get("transaction_hash"),
            "ethereum_block_number": eth_data.get("block_number"),
            "ethereum_chain_id": eth_data.get("chain_id"),
            "ethereum_status": eth_data.get("transaction_status"),
            "ethereum_error_message": eth_data.get("error_message")
        }
        await get_database().blockchain_records.update_one(
            {"id": block_id},
            {"$set": update_data}
        )

    @staticmethod
    async def verify_chain() -> Dict:
        cursor = get_database().blockchain_records.find({"index": {"$gte": 0}}).sort("index", 1)
        documents = await cursor.to_list(None)
        if not documents:
            return {"valid": True, "blocks_checked": 0, "invalid_block": None, "reason": None}

        chain = [BlockchainRecord.model_validate(document) for document in documents]

        for i, (block, document) in enumerate(zip(chain, documents)):
            # 1. Index check
            if block.index != i:
                return {"valid": False, "blocks_checked": i + 1, "invalid_block": i, "reason": "INVALID_INDEX_SEQUENCE"}
            
            # 2. Genesis check
            if i == 0:
                if block.event_type != "GENESIS" or block.previous_hash != "0" * 64:
                    return {"valid": False, "blocks_checked": 1, "invalid_block": 0, "reason": "INVALID_GENESIS"}
            
            # 3. Hash check
            # Use the stored document, not model_dump(), so Pydantic Optional
            # defaults (None) cannot change the SHA-256 payload.
            # Exclude current_hash and Ethereum fields added after hashing.
            block_dict = {k: v for k, v in document.items() if k != "_id"}
            stored_hash = block_dict.pop('current_hash', None)
            block_dict.pop('ethereum_tx_hash', None)
            block_dict.pop('ethereum_block_number', None)
            block_dict.pop('ethereum_chain_id', None)
            block_dict.pop('ethereum_status', None)
            block_dict.pop('ethereum_error_message', None)
            
            recalculated = calculate_hash(block_dict)
            if recalculated != stored_hash:
                return {"valid": False, "blocks_checked": i + 1, "invalid_block": i, "reason": "HASH_MISMATCH"}
            
            # 4. Previous hash check
            if i > 0:
                if block.previous_hash != chain[i-1].current_hash:
                    return {"valid": False, "blocks_checked": i + 1, "invalid_block": i, "reason": "PREVIOUS_HASH_MISMATCH"}
                    
        return {"valid": True, "blocks_checked": len(chain), "invalid_block": None, "reason": None}
