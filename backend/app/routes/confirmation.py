"""Multi-source fire confirmation API (Phase 3).

Exposes the deterministic evidence-fusion policy as an API only — no frontend
redesign, no incident auto-creation, no emergency notifications. Each endpoint
returns the transparent verdict structure produced by confirmation_service.
"""
from fastapi import APIRouter

from app.models.fire_confirmation import (
    FireConfirmationInput,
    FireConfirmationResult,
)
from app.services.confirmation_service import confirm_fire

router = APIRouter(prefix="/confirmation", tags=["Confirmation"])


@router.post("/fire", response_model=FireConfirmationResult)
async def confirm_fire_endpoint(input_: FireConfirmationInput):
    """Confirm (or not) a current fire from CNN + FIRMS/VIIRS + BiLSTM.

    Deterministic evidence fusion — not a probability average. Elevated BiLSTM
    risk alone yields FUTURE_RISK, never CONFIRMED_FIRE.
    """
    return await confirm_fire(input_)