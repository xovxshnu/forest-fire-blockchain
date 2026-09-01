"""Ethereum safety capability API (Phase 5 Step 14.8.2).

    GET /ethereum/capability

Read-only operational capability report. It never returns the private key,
provider URI, contract address, or any credential — only whether broadcasting
is safely OFF (dry-run) or explicitly enabled.
"""
from fastapi import APIRouter

from app.models.ethereum_capability import EthereumCapability
from app.services.ethereum_service import EthereumService

router = APIRouter(prefix="/ethereum", tags=["Ethereum"])


@router.get("/capability", response_model=EthereumCapability)
async def get_ethereum_capability():
    """Report safe broadcasting capability without exposing any secret."""
    return EthereumService.capability()