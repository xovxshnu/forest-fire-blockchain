"""Ethereum broadcast capability (Phase 5 Step 14.8.2).

Read-only, secret-free operational capability. Field names follow the project
CamelModel/API convention (camelCase). No private key, provider URI, contract,
or account is ever included in this payload.
"""
from typing import Optional

from app.models.base import CamelModel


class EthereumCapability(CamelModel):
    # True when the full web3 environment is present (not "can broadcast").
    configured: bool

    # Safety gate ON (default) → no transaction can be broadcast.
    dry_run: bool

    # True only when configured AND ETHEREUM_DRY_RUN=0 (explicit enable).
    broadcast_enabled: bool

    # Provider chain ID when safely readable; null otherwise (never fabricated).
    chain_id: Optional[int] = None