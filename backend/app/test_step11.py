"""Phase 3 Step 11 — end-to-end integration tests for the prediction pipeline.

Pipeline under test:
    POST /predict handler (predict_risk)
        → risk-level gate (HIGH / CRITICAL only)
        → BlockchainService.append_block()
        → SHA-256 current_hash
        → EthereumService.record_fire_event()  [always mocked]
        → BlockchainService.update_block_ethereum_data()
        → BlockchainService.verify_chain()

Ethereum is always mocked. No real Sepolia transactions are sent.
predict_fire is mocked so each scenario has a deterministic risk_level.
MongoDB uses an isolated database so production chain records are untouched.
"""
import asyncio
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

backend_path = Path(__file__).resolve().parent.parent
if str(backend_path) not in sys.path:
    sys.path.append(str(backend_path))

# The backend venv may not include the ML stack. Step 11 mocks predict_fire,
# so pandas/joblib are only required at import time of app.ml.predict.
try:
    import pandas  # noqa: F401
except ImportError:
    from unittest.mock import MagicMock
    sys.modules["pandas"] = MagicMock()

try:
    import joblib  # noqa: F401
except ImportError:
    from unittest.mock import MagicMock
    sys.modules["joblib"] = MagicMock()

import app.db as db_module
from app.db import close_db, connect_db, get_database
from app.ml.chain_utils import calculate_hash
from app.models.predict import PredictInput
from app.routes.prediction import predict_risk
from app.services.blockchain_service import BlockchainService

TEST_DB_NAME = "forest_fire_db_step11_test"

# Valid PredictInput body. Values are unused because predict_fire is mocked.
SAMPLE_INPUT = PredictInput(
    day=15,
    month=8,
    temperature=32.0,
    humidity=40.0,
    wind_speed=12.0,
    rain=0.0,
    ffmc=80.0,
    dmc=20.0,
    dc=40.0,
    isi=10.0,
    bui=20.0,
)

ETH_SUCCESS = {
    "transaction_hash": "0x" + "ab" * 32,
    "block_number": 12345,
    "transaction_status": "CONFIRMED",
    "chain_id": 11155111,
}

ETH_FAILURE_EXCEPTION = RuntimeError("simulated sepolia rpc timeout")


def _prediction_result(risk_level: str, fire_probability: float) -> dict:
    return {
        "fire_probability": fire_probability,
        "predicted_class": "fire" if fire_probability >= 0.5 else "not fire",
        "risk_level": risk_level,
    }


async def _fetch_zone_blocks(zone_id: str) -> list:
    return await get_database().blockchain_records.find(
        {"zone_id": zone_id},
        {"_id": False},
    ).sort("index", 1).to_list(None)


async def _run_predict(risk_level: str, fire_probability: float, zone_id: str, ethereum_behavior: str = "success"):
    """Call the real predict_risk handler with mocked ML + Ethereum."""
    result = _prediction_result(risk_level, fire_probability)
    with patch("app.routes.prediction.predict_fire", return_value=result):
        with patch("app.routes.prediction.EthereumService") as MockEth:
            instance = MockEth.return_value
            if ethereum_behavior == "success":
                instance.record_fire_event.return_value = ETH_SUCCESS
            elif ethereum_behavior == "raise":
                instance.record_fire_event.side_effect = ETH_FAILURE_EXCEPTION
            else:
                raise ValueError(f"Unknown ethereum_behavior: {ethereum_behavior}")
            response = await predict_risk(SAMPLE_INPUT, zone_id=zone_id)
            return response, MockEth, instance


def _assert_valid_hash(value: str, label: str) -> None:
    assert value, f"{label} is missing"
    assert len(value) == 64, f"{label} length is {len(value)}, expected 64"
    int(value, 16)  # valid hex


# ---------------------------------------------------------------------------
# TEST 1 — HIGH RISK
# ---------------------------------------------------------------------------
async def test_1_high_risk():
    zone_id = f"step11-high-{uuid.uuid4()}"
    latest_before = await BlockchainService.get_latest_block()

    response, MockEth, eth_instance = await _run_predict("HIGH", 0.65, zone_id)

    assert response.risk_level == "HIGH", f"expected HIGH, got {response.risk_level}"
    assert response.fire_probability == 0.65

    blocks = await _fetch_zone_blocks(zone_id)
    assert len(blocks) == 1, f"HIGH risk should create exactly 1 block, got {len(blocks)}"
    block = blocks[0]

    _assert_valid_hash(block.get("current_hash"), "current_hash")
    _assert_valid_hash(block.get("previous_hash"), "previous_hash")
    assert block["risk_level"] == "HIGH"
    assert block["event_type"] == "AI_PREDICTION"
    assert block["fire_probability"] == 0.65

    if latest_before is None:
        genesis = await get_database().blockchain_records.find_one({"index": 0}, {"_id": False})
        assert genesis is not None, "genesis block should be created on empty chain"
        assert genesis["previous_hash"] == "0" * 64
        assert block["previous_hash"] == genesis["current_hash"]
    else:
        assert block["previous_hash"] == latest_before.current_hash

    MockEth.assert_called_once()
    eth_instance.record_fire_event.assert_called_once_with(zone_id, 0.65, "HIGH")


# ---------------------------------------------------------------------------
# TEST 2 — CRITICAL RISK
# ---------------------------------------------------------------------------
async def test_2_critical_risk():
    zone_id = f"step11-critical-{uuid.uuid4()}"

    response, MockEth, eth_instance = await _run_predict("CRITICAL", 0.92, zone_id)

    assert response.risk_level == "CRITICAL"
    assert response.fire_probability == 0.92

    blocks = await _fetch_zone_blocks(zone_id)
    assert len(blocks) == 1, f"CRITICAL risk should create exactly 1 block, got {len(blocks)}"
    block = blocks[0]

    _assert_valid_hash(block.get("current_hash"), "current_hash")
    _assert_valid_hash(block.get("previous_hash"), "previous_hash")
    assert block["risk_level"] == "CRITICAL"
    assert block["event_type"] == "AI_PREDICTION"

    MockEth.assert_called_once()
    eth_instance.record_fire_event.assert_called_once_with(zone_id, 0.92, "CRITICAL")


# ---------------------------------------------------------------------------
# TEST 3 — LOW RISK
# ---------------------------------------------------------------------------
async def test_3_low_risk():
    zone_id = f"step11-low-{uuid.uuid4()}"

    response, MockEth, eth_instance = await _run_predict("LOW", 0.10, zone_id)

    assert response.risk_level == "LOW"
    assert response.fire_probability == 0.10

    blocks = await _fetch_zone_blocks(zone_id)
    assert len(blocks) == 0, f"LOW risk must not create a blockchain block, got {len(blocks)}"
    MockEth.assert_not_called()
    eth_instance.record_fire_event.assert_not_called()


# ---------------------------------------------------------------------------
# TEST 4 — MODERATE RISK
# The production risk policy uses MEDIUM (0.20–0.50), not the name MODERATE.
# This test exercises that actual moderate band.
# ---------------------------------------------------------------------------
async def test_4_moderate_risk():
    zone_id = f"step11-moderate-{uuid.uuid4()}"

    response, MockEth, eth_instance = await _run_predict("MEDIUM", 0.34, zone_id)

    assert response.risk_level == "MEDIUM"
    assert response.fire_probability == 0.34

    blocks = await _fetch_zone_blocks(zone_id)
    assert len(blocks) == 0, f"MEDIUM risk must not create a blockchain block, got {len(blocks)}"
    MockEth.assert_not_called()
    eth_instance.record_fire_event.assert_not_called()


# ---------------------------------------------------------------------------
# TEST 5 — ETHEREUM SUCCESS
# ---------------------------------------------------------------------------
async def test_5_ethereum_success():
    zone_id = f"step11-eth-success-{uuid.uuid4()}"

    response, MockEth, eth_instance = await _run_predict(
        "HIGH", 0.70, zone_id, ethereum_behavior="success"
    )

    assert response.risk_level == "HIGH"
    MockEth.assert_called_once()
    eth_instance.record_fire_event.assert_called_once()

    blocks = await _fetch_zone_blocks(zone_id)
    assert len(blocks) == 1
    block = blocks[0]

    assert block["ethereum_status"] == "CONFIRMED"
    assert block["ethereum_tx_hash"] == ETH_SUCCESS["transaction_hash"]
    assert block["ethereum_block_number"] == ETH_SUCCESS["block_number"]
    assert block["ethereum_chain_id"] == ETH_SUCCESS["chain_id"]
    assert block.get("ethereum_error_message") is None
    _assert_valid_hash(block["current_hash"], "current_hash")


# ---------------------------------------------------------------------------
# TEST 6 — ETHEREUM FAILURE
# record_fire_event is mocked to raise so the route's outer except path
# populates ethereum_error_message. The local block must still exist.
# ---------------------------------------------------------------------------
async def test_6_ethereum_failure():
    zone_id = f"step11-eth-fail-{uuid.uuid4()}"

    response, MockEth, eth_instance = await _run_predict(
        "CRITICAL", 0.88, zone_id, ethereum_behavior="raise"
    )

    assert response.risk_level == "CRITICAL"
    MockEth.assert_called_once()
    eth_instance.record_fire_event.assert_called_once()

    blocks = await _fetch_zone_blocks(zone_id)
    assert len(blocks) == 1, "local blockchain record must still exist after Ethereum failure"
    block = blocks[0]

    assert block["ethereum_status"] == "FAILED"
    assert block.get("ethereum_error_message"), "ethereum_error_message must be populated"
    assert "simulated sepolia rpc timeout" in block["ethereum_error_message"]
    assert block["ethereum_tx_hash"] == "0x" + "00" * 32
    assert block["ethereum_block_number"] == 0
    _assert_valid_hash(block["current_hash"], "current_hash")


# ---------------------------------------------------------------------------
# TEST 7 — BLOCKCHAIN INTEGRITY
# Ethereum metadata updates must not change current_hash or invalidate the chain.
# ---------------------------------------------------------------------------
async def test_7_blockchain_integrity():
    zone_id = f"step11-integrity-{uuid.uuid4()}"
    event_data = {
        "zone_id": zone_id,
        "zone_name": "Integrity Zone",
        "event_type": "AI_PREDICTION",
        "action": "AI predicted HIGH forest fire risk",
        "fire_probability": 0.80,
        "risk_level": "HIGH",
    }

    # 1. Local block creation
    block = await BlockchainService.append_block(event_data)
    original_hash = block.current_hash
    _assert_valid_hash(original_hash, "current_hash after append")

    after_create = await BlockchainService.verify_chain()
    assert after_create["valid"] is True, f"chain invalid after local create: {after_create}"

    stored = await get_database().blockchain_records.find_one({"id": block.id}, {"_id": False})
    assert calculate_hash(stored) == original_hash

    # 2. Ethereum CONFIRMED metadata update
    await BlockchainService.update_block_ethereum_data(block.id, {
        "transaction_hash": "0x" + "cd" * 32,
        "block_number": 99999,
        "chain_id": 11155111,
        "transaction_status": "CONFIRMED",
        "error_message": None,
    })

    confirmed = await get_database().blockchain_records.find_one({"id": block.id}, {"_id": False})
    assert confirmed["current_hash"] == original_hash, "CONFIRMED update mutated current_hash"
    assert confirmed["ethereum_status"] == "CONFIRMED"
    assert confirmed["ethereum_tx_hash"] == "0x" + "cd" * 32
    assert confirmed["ethereum_block_number"] == 99999
    assert confirmed["ethereum_chain_id"] == 11155111
    assert calculate_hash(confirmed) == original_hash, "SHA-256 mismatch after CONFIRMED update"

    after_confirmed = await BlockchainService.verify_chain()
    assert after_confirmed["valid"] is True, f"chain invalid after CONFIRMED update: {after_confirmed}"

    # 3. Ethereum FAILED metadata update
    await BlockchainService.update_block_ethereum_data(block.id, {
        "transaction_hash": "0x" + "00" * 32,
        "block_number": 0,
        "chain_id": 0,
        "transaction_status": "FAILED",
        "error_message": "simulated failure after confirm",
    })

    failed = await get_database().blockchain_records.find_one({"id": block.id}, {"_id": False})
    assert failed["current_hash"] == original_hash, "FAILED update mutated current_hash"
    assert failed["ethereum_status"] == "FAILED"
    assert failed["ethereum_error_message"] == "simulated failure after confirm"
    assert calculate_hash(failed) == original_hash, "SHA-256 mismatch after FAILED update"

    after_failed = await BlockchainService.verify_chain()
    assert after_failed["valid"] is True, f"chain invalid after FAILED update: {after_failed}"


TESTS = [
    ("TEST 1 HIGH risk", test_1_high_risk),
    ("TEST 2 CRITICAL risk", test_2_critical_risk),
    ("TEST 3 LOW risk", test_3_low_risk),
    ("TEST 4 MODERATE/MEDIUM risk", test_4_moderate_risk),
    ("TEST 5 Ethereum success", test_5_ethereum_success),
    ("TEST 6 Ethereum failure", test_6_ethereum_failure),
    ("TEST 7 Blockchain integrity", test_7_blockchain_integrity),
]


async def run_all() -> int:
    db_module.DATABASE_NAME = TEST_DB_NAME
    await connect_db()

    results = []
    try:
        for name, fn in TESTS:
            try:
                await fn()
                results.append((name, "PASS", None))
                print(f"PASS  {name}")
            except Exception as exc:
                results.append((name, "FAIL", exc))
                print(f"FAIL  {name}: {type(exc).__name__}: {exc}")
    finally:
        try:
            await get_database().client.drop_database(TEST_DB_NAME)
        except Exception as cleanup_error:
            print(f"Test database cleanup warning: {type(cleanup_error).__name__}")
        await close_db()

    passed = sum(1 for _, status, _ in results if status == "PASS")
    failed = sum(1 for _, status, _ in results if status == "FAIL")
    print("")
    print(f"Step 11 results: {passed} passed, {failed} failed, {len(results)} total")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run_all()))
