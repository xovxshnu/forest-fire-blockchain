import uuid
from datetime import datetime
from fastapi import APIRouter, HTTPException
from app.models.predict import PredictInput, PredictResponse
from app.models.alert import Alert
from app.models.temporal_risk import TemporalRiskInput, TemporalRiskResponse
from app.ml.predict import predict_fire
from app.services.bilstm_service import predict_sequence as predict_temporal_risk
from app.services.zone_service import ZoneService
from app.services.blockchain_service import BlockchainService
from app.services.ethereum_service import EthereumService
from app.db import get_database
from typing import List, Optional

router = APIRouter(tags=["Prediction"])

async def log_to_blockchain_and_ethereum(result: dict, zone_id: Optional[str] = None):
    # 1. Log to local MongoDB blockchain
    block = None
    db = get_database()
    try:
        zone_name = "UNKNOWN"
        if zone_id:
            zone = await ZoneService.get_zone_by_id(zone_id)
            if zone:
                zone_name = zone.name
        
        event_data = {
            "zone_id": zone_id,
            "zone_name": zone_name,
            "event_type": "AI_PREDICTION",
            "action": f"AI predicted {result['risk_level']} forest fire risk",
            "fire_probability": result["fire_probability"],
            "risk_level": result["risk_level"]
        }
        block = await BlockchainService.append_block(event_data)
        
        # 2. Create linked Alert
        alert = Alert(
            id=str(uuid.uuid4()),
            tier="emergency_alert" if result["risk_level"] == "CRITICAL" else "critical_prevention_alert",
            title=f"Forest Fire Risk: {result['risk_level']}",
            message=f"AI predicted {result['risk_level']} forest fire risk for {zone_name} (Prob: {result['fire_probability']})",
            timestamp=datetime.utcnow().isoformat() + "Z",
            zone_id=zone_id or "0",
            zone_name=zone_name,
            blockchain_record_id=block.id
        )
        await db.alerts.insert_one(alert.model_dump())
        
        print(f"Local blockchain block created: {block.id}, Alert created: {alert.id}")
    except Exception as e:
        print(f"Local blockchain/alert logging failed: {e}")
        return # Cannot continue if local logging fails

    # 3. Log to Ethereum Sepolia
    try:
        eth_service = EthereumService()
        eth_data = eth_service.record_fire_event(zone_id or "0", result["fire_probability"], result["risk_level"])
        
        # 4. Update local block with Ethereum details
        await BlockchainService.update_block_ethereum_data(block.id, eth_data)
        print(f"Local block {block.id} updated with Ethereum status: {eth_data['transaction_status']}")

    except Exception as e:
        print(f"Ethereum logging process failed: {e}")
        # Update block with failure status if not already done.
        # Step 14.8.2: never fabricate a transaction hash — a failed or
        # dry-run-blocked broadcast has no hash to report.
        fail_data = {
            "transaction_hash": None,
            "block_number": 0,
            "transaction_status": "FAILED",
            "chain_id": 0,
            "error_message": str(e)
        }
        await BlockchainService.update_block_ethereum_data(block.id, fail_data)

@router.post("/predict", response_model=PredictResponse)
async def predict_risk(data: PredictInput, zone_id: Optional[str] = None):
    input_data = data.model_dump()
    result = predict_fire(input_data)

    if result["risk_level"] in ["HIGH", "CRITICAL"]:
        await log_to_blockchain_and_ethereum(result, zone_id)

    return PredictResponse(**result)


@router.post("/temporal-risk", response_model=TemporalRiskResponse)
async def temporal_risk(data: TemporalRiskInput):
    """Phase 2 — future fire-risk via the BiLSTM temporal pipeline.

    Predicts the NEXT-day fire risk from a window of daily environmental
    observations. Separate from /predict (RandomForest baseline, unchanged).
    """
    records = [rec.model_dump() for rec in data.sequence]
    result = predict_temporal_risk(records, data.region)
    return TemporalRiskResponse(**result)

@router.get("/risk-history", response_model=List[float])
async def get_risk_history(zone_id: str):
    trend = await ZoneService.get_zone_trend(zone_id)
    if trend is None:
        raise HTTPException(status_code=404, detail=f"Risk history for zone {zone_id} not found")
    return trend
