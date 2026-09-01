from app.services.ethereum_service import EthereumService

try:
    ethereum = EthereumService()
    
    # 1. Initial count
    initial_count = ethereum.contract.functions.eventCount().call()
    print(f"Initial eventCount: {initial_count}")
    
    # 2. Test recordFireEvent
    print("Sending transaction...")
    result = ethereum.record_fire_event("TEST_ZONE_001", 0.74, "HIGH")
    print(f"Transaction result: {result}")
    
    # 3. Wait for receipt (Wait_for_transaction_receipt needs a transaction hash string, not a dict)
    # Actually, record_fire_event already waits, so I don't need to do it again here.
    
    # 4. Final count
    final_count = ethereum.contract.functions.eventCount().call()
    print(f"Updated eventCount: {final_count}")

except Exception as error:
    print("Ethereum transaction test failed")
    print(f"Error: {error}")
