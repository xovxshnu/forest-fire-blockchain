"""Phase 5 Step 14.8.2 — Ethereum dry-run safety gate tests.

Purpose: prove the fail-safe gate. Unless ETHEREUM_DRY_RUN=0 is set
explicitly, no Ethereum transaction can ever be signed or broadcast.

Safeguards used here:
  * ALL Ethereum providers are mocked via unittest.mock — never a real RPC.
  * No real private key or provider is used. Dummy values only.
  * Dry-run paths construct the service with NO web3 client at all.
"""
import asyncio
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.ml.chain_utils import calculate_hash
from app.routes import ethereum as ethereum_routes
from app.routes.ethereum import get_ethereum_capability
from app.routes.prediction import log_to_blockchain_and_ethereum
from app.services.ethereum_service import EthereumService

# Clearly fake values — never real credentials.
DUMMY_ETH_ENV = {
    "WEB3_PROVIDER_URI": "http://127.0.0.1:9/dummy-rpc",
    "PRIVATE_KEY": "0x" + "11" * 32,
    "CONTRACT_ADDRESS": "0x" + "22" * 20,
}


def _dry_run_record():
    """record_fire_event result with the safety gate ON."""
    return {
        "transaction_hash": None,
        "block_number": None,
        "transaction_status": "DRY_RUN",
        "chain_id": None,
        "error_message": None,
        "dry_run": True,
    }


class TestDryRunGate(unittest.TestCase):
    """Gate default/parse behavior + absence of ANY broadcast machinery."""

    def test_dry_run_enabled_value_1_returns_dry_run(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "1", **DUMMY_ETH_ENV}, clear=False):
            service = EthereumService()
            self.assertTrue(service.dry_run)
            self.assertFalse(service.broadcast_enabled)
            self.assertIsNone(service.web3)
            self.assertIsNone(service.account)
            self.assertIsNone(service.contract)

    def test_missing_variable_defaults_to_dry_run(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ETHEREUM_DRY_RUN", None)
            service = EthereumService()
            self.assertTrue(service.dry_run)
            self.assertFalse(service.broadcast_enabled)

    def test_empty_variable_defaults_to_dry_run(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "", **DUMMY_ETH_ENV}, clear=False):
            service = EthereumService()
            self.assertTrue(service.dry_run)

    def test_invalid_values_default_to_dry_run(self):
        for bad in ("true", "yes", "banana", "on", "2", " ", "TRUE"):
            with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": bad, **DUMMY_ETH_ENV}, clear=False):
                service = EthereumService()
                self.assertTrue(service.dry_run, f"value {bad!r} must be dry-run")

    def test_only_literal_zero_enables_broadcast_flag(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "0", **DUMMY_ETH_ENV}, clear=False):
            with patch("app.services.ethereum_service.Web3") as mock_web3_class:
                mock_web3_class.return_value.is_connected.return_value = True
                mock_web3_class.return_value.eth.account.from_key.return_value = MagicMock()
                mock_web3_class.return_value.eth.contract.return_value = MagicMock()
                mock_web3_class.to_checksum_address.return_value = "0x" + "22" * 20
                service = EthereumService()
                self.assertFalse(service.dry_run)
                self.assertTrue(service.broadcast_enabled)

    def test_dry_run_record_result_has_no_fabricated_hash(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "1", **DUMMY_ETH_ENV}, clear=False):
            service = EthereumService()
            result = service.record_fire_event("Z1", 0.9, "CRITICAL")
            self.assertEqual(result["transaction_status"], "DRY_RUN")
            self.assertIsNone(result["transaction_hash"])
            self.assertIsNone(result["block_number"])
            self.assertIsNone(result["error_message"])
            self.assertTrue(result["dry_run"])
            self.assertNotIn("0x", str(result))

    def test_dry_run_never_constructs_web3_client(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "1", **DUMMY_ETH_ENV}, clear=False):
            with patch("app.services.ethereum_service.Web3") as mock_web3_class:
                service = EthereumService()
                service.record_fire_event("Z1", 0.9, "CRITICAL")
                # The Web3 class must never even be instantiated in dry-run,
                # so send_raw_transaction / wait_for_transaction_receipt are
                # structurally impossible to reach.
                mock_web3_class.assert_not_called()


class TestDryRunNoBroadcast(unittest.TestCase):
    """Explicit: send_raw_transaction/receipt NEVER called in dry-run."""

    def test_no_broadcast_and_no_receipt_wait_in_dry_run(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "1", **DUMMY_ETH_ENV}, clear=False):
            service = EthereumService()
            fake_eth = MagicMock()
            service.web3 = MagicMock()
            service.web3.eth = fake_eth
            service.account = MagicMock()
            service.contract = MagicMock()
            service.dry_run = True  # ensure gate is ON regardless

            result = service.record_fire_event("Z1", 0.9, "CRITICAL")

            fake_eth.send_raw_transaction.assert_not_called()
            fake_eth.wait_for_transaction_receipt.assert_not_called()
            fake_eth.account.sign_transaction.assert_not_called()
            fake_eth.get_transaction_count.assert_not_called()
            service.contract.functions.recordFireEvent.assert_not_called()
            self.assertEqual(result["transaction_status"], "DRY_RUN")


class TestLiveModeMockedProvider(unittest.TestCase):
    """ETHEREUM_DRY_RUN=0: live path reachable with a fully mocked provider."""

    def _mock_web3(self, mock_web3_class):
        web3 = MagicMock()
        web3.is_connected.return_value = True
        account = MagicMock()
        account.address = "0x" + "33" * 20
        web3.eth.account.from_key.return_value = account
        contract = MagicMock()
        web3.eth.contract.return_value = contract
        web3.eth.get_transaction_count.return_value = 1
        web3.eth.chain_id = 11155111
        web3.eth.gas_price = 100
        signed = MagicMock()
        signed.raw_transaction = b"\x01" * 32
        web3.eth.account.sign_transaction.return_value = signed
        web3.eth.send_raw_transaction.return_value = b"\x02" * 32
        web3.eth.wait_for_transaction_receipt.return_value = {"blockNumber": 42, "status": 1}
        web3.to_hex.return_value = "0x" + "ab" * 32
        mock_web3_class.return_value = web3
        mock_web3_class.to_checksum_address.return_value = "0x" + "22" * 20
        return web3

    def test_live_broadcast_reachable_with_mocked_provider(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "0", **DUMMY_ETH_ENV}, clear=False):
            with patch("app.services.ethereum_service.Web3") as mock_web3_class:
                web3 = self._mock_web3(mock_web3_class)
                service = EthereumService()
                self.assertFalse(service.dry_run)
                self.assertTrue(service.broadcast_enabled)

                result = service.record_fire_event("Z1", 0.9, "CRITICAL")

                web3.eth.send_raw_transaction.assert_called_once()
                web3.eth.wait_for_transaction_receipt.assert_called_once()
                self.assertEqual(result["transaction_status"], "CONFIRMED")
                self.assertEqual(result["chain_id"], 11155111)
                self.assertTrue(result["transaction_hash"].startswith("0x"))
                self.assertFalse(result["dry_run"])

    def test_live_failure_reports_no_fabricated_hash(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "0", **DUMMY_ETH_ENV}, clear=False):
            with patch("app.services.ethereum_service.Web3") as mock_web3_class:
                web3 = self._mock_web3(mock_web3_class)
                web3.eth.send_raw_transaction.side_effect = RuntimeError("provider down")
                web3.eth.wait_for_transaction_receipt = MagicMock(side_effect=RuntimeError("never"))
                service = EthereumService()

                result = service.record_fire_event("Z1", 0.9, "CRITICAL")

                self.assertEqual(result["transaction_status"], "FAILED")
                self.assertIsNone(result["transaction_hash"])  # never fabricated
                self.assertNotIn("0x", str(result["transaction_hash"]))


class TestCapabilityEndpoint(unittest.IsolatedAsyncioTestCase):
    """GET /ethereum/capability semantics + no secret leakage."""

    def test_capability_dry_run_default_true_broadcast_false(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "1", **DUMMY_ETH_ENV}, clear=False):
            with patch.object(EthereumService, "_safe_read_chain_id", return_value=11155111):
                cap = asyncio.run(get_ethereum_capability())
                self.assertTrue(cap["dryRun"])
                self.assertFalse(cap["broadcastEnabled"])
                self.assertTrue(cap["configured"])
                self.assertEqual(cap["chainId"], 11155111)

    def test_capability_broadcast_false_when_live_not_configured(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "0"}, clear=False):
            os.environ.pop("WEB3_PROVIDER_URI", None)
            os.environ.pop("PRIVATE_KEY", None)
            os.environ.pop("CONTRACT_ADDRESS", None)
            cap = asyncio.run(get_ethereum_capability())
            self.assertFalse(cap["configured"])
            self.assertFalse(cap["broadcastEnabled"])
            self.assertFalse(cap["dryRun"])
            self.assertIsNone(cap["chainId"])

    def test_capability_broadcast_true_only_when_explicit_enable(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "0", **DUMMY_ETH_ENV}, clear=False):
            with patch.object(EthereumService, "_safe_read_chain_id", return_value=11155111):
                cap = asyncio.run(get_ethereum_capability())
                self.assertTrue(cap["configured"])
                self.assertFalse(cap["dryRun"])
                self.assertTrue(cap["broadcastEnabled"])

    def test_capability_reveals_no_secrets(self):
        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "1", **DUMMY_ETH_ENV}, clear=False):
            with patch.object(EthereumService, "_safe_read_chain_id", return_value=11155111):
                cap = asyncio.run(get_ethereum_capability())
                payload = str(cap)
                for secret in DUMMY_ETH_ENV.values():
                    self.assertNotIn(secret, payload)
                for field in ("providerUri", "privateKey", "contractAddress", "API_KEY"):
                    self.assertNotIn(field, payload)

    def test_route_registered(self):
        paths = [route.path for route in ethereum_routes.router.routes]
        self.assertIn("/ethereum/capability", paths)


class TestGatewayPath(unittest.IsolatedAsyncioTestCase):
    """The monitoring / predict chokepoint respects the gate.

    monitoring_loop() and POST /predict both funnel into
    log_to_blockchain_and_ethereum(), which uses EthereumService. With the
    gate ON, the real (dry) service must yield DRY_RUN and never broadcast.
    """

    @patch("app.routes.prediction.BlockchainService.update_block_ethereum_data", new_callable=AsyncMock)
    @patch("app.routes.prediction.BlockchainService.append_block", new_callable=AsyncMock)
    @patch("app.routes.prediction.ZoneService.get_zone_by_id", new_callable=AsyncMock)
    @patch("app.routes.prediction.get_database")
    async def test_chokepoint_dry_run_no_broadcast(
        self, mock_get_db, mock_zone, mock_append, mock_update
    ):
        mock_db = MagicMock()
        mock_db.alerts.insert_one = AsyncMock()
        mock_get_db.return_value = mock_db
        zone = MagicMock()
        zone.name = "Test Forest"
        mock_zone.return_value = zone
        mock_append.return_value = MagicMock(id="block-dry-1")

        with patch.dict(os.environ, {"ETHEREUM_DRY_RUN": "1", **DUMMY_ETH_ENV}, clear=False):
            await log_to_blockchain_and_ethereum(
                {"risk_level": "CRITICAL", "fire_probability": 0.95}, "Z1"
            )

        mock_update.assert_awaited_once()
        eth_data = mock_update.await_args.args[1]
        self.assertEqual(eth_data.get("transaction_status"), "DRY_RUN")
        self.assertIsNone(eth_data.get("transaction_hash"))


class TestLocalBlockchainIntegrity(unittest.TestCase):
    """Existing local SHA-256 chain hashing remains valid (unchanged)."""

    def test_calculate_hash_is_deterministic(self):
        block = {
            "id": "b1",
            "timestamp": "2026-08-30T00:00:00Z",
            "zone_id": "0",
            "zone_name": "GENESIS",
            "action": "GENESIS",
            "status": "COMPLETED",
            "index": 0,
            "event_type": "GENESIS",
            "previous_hash": "0" * 64,
        }
        first = calculate_hash(block)
        self.assertRegex(first, r"^[0-9a-f]{64}$")
        self.assertEqual(calculate_hash(dict(block)), first)

    def test_ethereum_fields_are_excluded_from_hash(self):
        block = {
            "id": "b2",
            "timestamp": "2026-08-30T00:00:00Z",
            "zone_id": "Z1",
            "zone_name": "Forest",
            "action": "AI_PREDICTION",
            "status": "COMPLETED",
            "index": 1,
            "event_type": "AI_PREDICTION",
            "previous_hash": "0" * 64,
            "current_hash": None,
        }
        with_eth = dict(block)
        with_eth["ethereum_tx_hash"] = "0x" + "ab" * 32
        with_eth["ethereum_status"] = "DRY_RUN"
        with_eth["ethereum_block_number"] = None
        with_eth["ethereum_chain_id"] = 11155111
        with_eth["ethereum_error_message"] = None
        self.assertEqual(calculate_hash(block), calculate_hash(with_eth))


if __name__ == "__main__":
    unittest.main()