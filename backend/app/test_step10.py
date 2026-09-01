import asyncio
from app.services.blockchain_service import BlockchainService
from app.services.ethereum_service import EthereumService
from app.ml.predict import predict_fire

async def test_step10():
    # 1. Setup
    print("Starting Step 10 Verification...")
    
    # 2. Test LOW/MEDIUM (No Ethereum)
    print("Testing LOW risk...")
    low_result = {"fire_probability": 0.1, "risk_level": "LOW"}
    # This should NOT trigger EthereumService
    # How to verify? Maybe mock?
    
    # 3. Test HIGH/CRITICAL (Should trigger Ethereum)
    print("Testing HIGH risk...")
    high_result = {"fire_probability": 0.8, "risk_level": "HIGH"}
    
    # To test properly, I need to call the same logic as in routes/prediction.py
    # This will involve running the full flow and checking the database.
    
    # Let's check verification first
    print("Checking chain verification...")
    result = await BlockchainService.verify_chain()
    print(f"Verification result: {result}")
    
    # Actually, I can't easily call routes directly without a FastAPI test client.
    # But I can use the services directly.
    
if __name__ == "__main__":
    asyncio.run(test_step10())
