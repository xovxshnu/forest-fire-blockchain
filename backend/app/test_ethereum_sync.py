import asyncio
import json
import sys
from pathlib import Path

# Add backend to sys.path
backend_path = Path(__file__).resolve().parent.parent
sys.path.append(str(backend_path))

async def test_high_risk_prediction():
    print("Testing HIGH/CRITICAL risk prediction flow...")
    
    # Values likely to trigger HIGH risk
    payload = {
        "day": 27,
        "month": 8,
        "temperature": 35.0,
        "humidity": 20.0,
        "windSpeed": 15.0,
        "rain": 0.0,
        "ffmc": 95.0,
        "dmc": 30.0,
        "dc": 50.0,
        "isi": 20.0,
        "bui": 30.0
    }
    
    # We need a running server or we can call the function directly if we set up the environment
    # But it's easier to use the FastAPI app if it's running.
    # Alternatively, we can use TestClient but that won't run background tasks easily if they aren't backgrounded.
    # The route calls 'await log_to_blockchain_and_ethereum' so it's synchronous in terms of the request.
    
    from fastapi.testclient import TestClient
    from main import app
    
    with TestClient(app) as client:
        print("Sending prediction request...")
        response = client.post("/predict?zone_id=test_zone_123", json=payload)
        
        if response.status_code != 200:
            print(f"Prediction failed: {response.text}")
            return

        result = response.json()
        print(f"Prediction result: {result}")
        
        if result["riskLevel"] not in ["HIGH", "CRITICAL"]:
            print("Risk level not high enough to trigger Ethereum transaction. Adjusting payload...")
            # Try CRITICAL values
            payload["temperature"] = 40.0
            payload["ffmc"] = 99.0
            payload["isi"] = 30.0
            response = client.post("/predict?zone_id=test_zone_123", json=payload)
            result = response.json()
            print(f"New prediction result: {result}")

        # Now check the blockchain
        print("\nChecking local blockchain...")
        response = client.get("/blockchain/records")
        records = response.json()
        
        # Get the latest record
        latest = records[-1]
        print(f"Latest record ID: {latest['id']}")
        print(f"Event Type: {latest['eventType']}")
        print(f"Risk Level: {latest['riskLevel']}")
        print(f"Ethereum Status: {latest.get('ethereumStatus')}")
        print(f"Ethereum TX Hash: {latest.get('ethereumTxHash')}")
        print(f"Ethereum Block: {latest.get('ethereumBlockNumber')}")
        
        if latest.get('ethereumStatus') in ['CONFIRMED', 'FAILED']:
            print("SUCCESS: Ethereum status recorded in local block.")
        else:
            print("FAILURE: Ethereum status missing or incorrect.")

        # Verify chain integrity
        print("\nVerifying blockchain integrity...")
        response = client.get("/blockchain/verify")
        verify_result = response.json()
        print(f"Verification result: {verify_result}")
        
        if verify_result["valid"]:
            print("SUCCESS: Blockchain integrity preserved.")
        else:
            print(f"FAILURE: Blockchain integrity compromised! Reason: {verify_result.get('reason')}")

if __name__ == "__main__":
    asyncio.run(test_high_risk_prediction())
