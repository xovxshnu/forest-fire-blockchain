"""AI Image / Fire Verification Service (Step 14.7.6).

Provides an architecture for AI image classification of citizen-report
photographs. Because no image-classification model is currently
configured for this deployment, every verification result is honest
UNAVAILABLE — never fabricated confidence or fire/non-fire labels.

Honesty rules:
  * No image model is loaded or invoked.
  * status is always "UNAVAILABLE" when no model is configured.
  * confidence is always null when unavailable.
  * The explanation describes the actual state of the system.
"""
from __future__ import annotations

from typing import Optional

from app import config

AI_IMAGE_VERIFICATION_UNAVAILABLE = "UNAVAILABLE"
AI_IMAGE_VERIFICATION_FIRE = "FIRE"
AI_IMAGE_VERIFICATION_NO_FIRE = "NO_FIRE"
AI_IMAGE_VERIFICATION_UNCERTAIN = "UNCERTAIN"


def get_image_verification_status() -> str:
    """Return the verification status string for the current deployment."""
    model_name = config.get_image_verification_model_name()
    if model_name is None:
        return AI_IMAGE_VERIFICATION_UNAVAILABLE
    return AI_IMAGE_VERIFICATION_UNAVAILABLE


def build_image_verification_result(
    report_image_url: Optional[str],
    model_name: Optional[str] = None,
) -> dict:
    """Build the image_verification field for a citizen report.

    If no image exists for the report, explain that no image was
    provided. If no model is configured, return UNAVAILABLE with an
    honest explanation. Never fabricate a confidence value.
    """
    if not report_image_url:
        return {
            "status": AI_IMAGE_VERIFICATION_UNAVAILABLE,
            "confidence": None,
            "model": None,
            "explanation": "No image was provided with this report.",
        }
    if model_name is None:
        model_name = config.get_image_verification_model_name()
    if model_name is None:
        return {
            "status": AI_IMAGE_VERIFICATION_UNAVAILABLE,
            "confidence": None,
            "model": None,
            "explanation": (
                "No image classification model is currently configured."
            ),
        }
    return {
        "status": AI_IMAGE_VERIFICATION_UNAVAILABLE,
        "confidence": None,
        "model": model_name,
        "explanation": (
            "Image classification model is not available for verification."
        ),
    }