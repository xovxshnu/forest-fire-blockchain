import hashlib
import json

def calculate_hash(block: dict) -> str:
    # Exclude hash integrity fields and meta-audit fields
    exclude_fields = {
        'current_hash', 
        'ethereum_tx_hash', 
        'ethereum_block_number', 
        'ethereum_chain_id', 
        'ethereum_status',
        'ethereum_error_message'
    }
    data = {k: v for k, v in block.items() if k not in exclude_fields}
    # Deterministic serialization
    serialized = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
