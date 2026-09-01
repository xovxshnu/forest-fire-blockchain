from app.models.base import CamelModel
from typing import Optional

class BlockchainRecord(CamelModel):
    id: str
    timestamp: str
    zone_id: Optional[str] = None
    zone_name: Optional[str] = None
    action: str
    status: str
    tx_hash: Optional[str] = None
    risk_score: Optional[float] = None
    
    # New chain fields
    index: Optional[int] = None
    event_type: Optional[str] = None
    fire_probability: Optional[float] = None
    risk_level: Optional[str] = None
    previous_hash: Optional[str] = None
    current_hash: Optional[str] = None
    
    # Ethereum audit fields
    ethereum_tx_hash: Optional[str] = None
    ethereum_block_number: Optional[int] = None
    ethereum_chain_id: Optional[int] = None
    ethereum_status: Optional[str] = None
    ethereum_error_message: Optional[str] = None
