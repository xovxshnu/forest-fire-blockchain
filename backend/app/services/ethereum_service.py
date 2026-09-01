import os
import json
from pathlib import Path
from typing import Optional

from web3 import Web3
from dotenv import load_dotenv

from app.config import (
    ethereum_dry_run_enabled,
)

load_dotenv()

# Step 14.8.2 — fail-safe production hardening.
# The dry-run safety gate guarantees that development/test/monitoring/
# citizen-report/FIRMS workflows can NEVER broadcast a real Ethereum
# transaction unless ETHEREUM_DRY_RUN=0 is set explicitly in the environment.
# Default (missing / empty / any value other than "0") = dry-run ON.

class EthereumService:
    def __init__(self):
        self.provider_uri = os.getenv("WEB3_PROVIDER_URI")
        self.private_key = os.getenv("PRIVATE_KEY")
        self.contract_address = os.getenv("CONTRACT_ADDRESS")

        # Safety gate evaluated FIRST. While dry-run is ON the signing and
        # broadcast machinery is never even constructed, so a real
        # transaction cannot be sent from this process state.
        self.dry_run = ethereum_dry_run_enabled()
        self.broadcast_enabled = not self.dry_run

        if self.dry_run:
            # Dry-run: no web3 client, no signing account, no contract. The
            # record_fire_event() path returns a structured DRY_RUN result
            # without contacting the RPC provider.
            self.web3 = None
            self.account = None
            self.contract = None
            return

        if not all([self.provider_uri, self.private_key, self.contract_address]):
            raise ValueError("WEB3 configuration is incomplete in .env")

        self.web3 = Web3(Web3.HTTPProvider(self.provider_uri))
        if not self.web3.is_connected():
            raise ConnectionError("Failed to connect to Ethereum provider")

        self.account = self.web3.eth.account.from_key(self.private_key)

        # Load contract ABI
        base_dir = Path(__file__).resolve().parent.parent
        abi_path = base_dir / "ml" / "contract_abi.json"
        with open(abi_path, "r") as file:
            contract_abi = json.load(file)

        self.contract = self.web3.eth.contract(
            address=Web3.to_checksum_address(self.contract_address),
            abi=contract_abi
        )

    def record_fire_event(self, zone_id: str, fire_probability: float, risk_level: str):
        # ------------------------------------------------------------------
        # SAFETY GATE (Step 14.8.2): dry-run is the default and the only
        # broadcast-blocking path. When dry-run is ON we never sign, never
        # call send_raw_transaction, never wait for a receipt, and never
        # fabricate a transaction hash — an honest structured result is
        # returned instead.
        # ------------------------------------------------------------------
        if self.dry_run:
            return {
                "transaction_hash": None,
                "block_number": None,
                "transaction_status": "DRY_RUN",
                "chain_id": None,
                "error_message": None,
                "dry_run": True,
            }

        try:
            probability_percentage = int(round(fire_probability * 100))

            nonce = self.web3.eth.get_transaction_count(self.account.address)

            # Build transaction
            tx = self.contract.functions.recordFireEvent(
                zone_id,
                probability_percentage,
                risk_level
            ).build_transaction({
                "from": self.account.address,
                "nonce": nonce,
                "chainId": self.web3.eth.chain_id,
                "gas": 300000,
                "gasPrice": self.web3.eth.gas_price
            })

            # Sign and send transaction
            signed_tx = self.web3.eth.account.sign_transaction(tx, self.private_key)
            tx_hash = self.web3.eth.send_raw_transaction(signed_tx.raw_transaction)
            tx_hash_hex = self.web3.to_hex(tx_hash)

            # Wait for receipt
            receipt = self.web3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)

            return {
                "transaction_hash": tx_hash_hex,
                "block_number": receipt["blockNumber"],
                "transaction_status": "CONFIRMED" if receipt["status"] == 1 else "FAILED",
                "chain_id": self.web3.eth.chain_id,
                "error_message": None,
                "dry_run": False,
            }
        except Exception as e:
            print(f"Ethereum transaction failed: {e}")
            return {
                # Never fabricate a transaction hash (Step 14.8.2): a failed
                # or blocked broadcast has no hash to report.
                "transaction_hash": None,
                "block_number": 0,
                "transaction_status": "FAILED",
                "chain_id": 0,
                "error_message": str(e),
                "dry_run": False,
            }

    # ------------------------------------------------------------- capability
    @staticmethod
    def _web3_configured() -> bool:
        """True when the full web3 configuration is present in the environment."""
        values = (
            os.getenv("WEB3_PROVIDER_URI"),
            os.getenv("PRIVATE_KEY"),
            os.getenv("CONTRACT_ADDRESS"),
        )
        return bool(values[0] and values[1] and values[2]) and all(
            str(v or "").strip() for v in values
        )

    @staticmethod
    def _safe_read_chain_id() -> Optional[int]:
        """Read-only chain-ID probe (never a submission). Returns None when
        unavailable — chain IDs are never fabricated."""
        uri = os.getenv("WEB3_PROVIDER_URI")
        if not uri or not str(uri).strip():
            return None
        try:
            web3 = Web3(Web3.HTTPProvider(str(uri), request_kwargs={"timeout": 5}))
            chain_id = web3.eth.chain_id
            return int(chain_id) if isinstance(chain_id, int) else None
        except Exception:
            return None

    @classmethod
    def capability(cls) -> dict:
        """Safe operational capability — never exposes any secret value.

        Returns (camelCase, matching project API conventions):
            configured         → web3 env present (not "can broadcast")
            dryRun             → safety gate ON (default)
            broadcastEnabled   → configured AND dry-run explicitly OFF
            chainId            → read-only provider probe, or None
        """
        configured = cls._web3_configured()
        dry_run = ethereum_dry_run_enabled()
        chain_id = cls._safe_read_chain_id() if configured else None
        return {
            "configured": configured,
            "dryRun": dry_run,
            "broadcastEnabled": configured and (not dry_run),
            "chainId": chain_id,
        }