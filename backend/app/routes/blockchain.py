from fastapi import APIRouter
from typing import List
from app.models.blockchain_record import BlockchainRecord
from app.services.blockchain_service import BlockchainService

router = APIRouter(prefix="/blockchain", tags=["Blockchain"])

@router.get("/records", response_model=List[BlockchainRecord])
async def get_blockchain_records():
    return await BlockchainService.get_all_records()

@router.get("/verify")
async def verify_blockchain():
    return await BlockchainService.verify_chain()
