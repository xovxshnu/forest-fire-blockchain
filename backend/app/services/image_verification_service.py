"""AI Image / Fire Verification Service (Step 14.7.6, upgraded Phase 1).

A real convolutional image classifier verifies citizen-report photographs as
FIRE / NO_FIRE (or UNCERTAIN when the model is not confident enough), and
honestly reports UNAVAILABLE whenever the model cannot be used.

Honesty and resilience rules (unchanged contract inherited from the original
stub, now implementing real inference):
  * status is UNAVAILABLE when no model is configured, the artifact is missing
    or unreadable, image decoding fails, or an inference error occurs.
  * confidence is null whenever status is UNAVAILABLE.
  * A FIRE / NO_FIRE / UNCERTAIN label is only ever produced by an actual
    forward pass over real image bytes — never fabricated.
  * The explanation describes the actual state of the system.

The model artifact is loaded lazily and cached. Absence of the optional
PyTorch dependency (or the artifact) must never prevent the rest of the
application from running.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path
from typing import Optional

from app import config

AI_IMAGE_VERIFICATION_UNAVAILABLE = "UNAVAILABLE"
AI_IMAGE_VERIFICATION_FIRE = "FIRE"
AI_IMAGE_VERIFICATION_NO_FIRE = "NO_FIRE"
AI_IMAGE_VERIFICATION_UNCERTAIN = "UNCERTAIN"

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------- model meta
_MODEL_NAME_DEFAULT = "fire_cnn_v1"
_MODEL_VERSION_DEFAULT = "v1"


def _ensure_model_package_importable() -> None:
    """Add ai-model/src to sys.path so the canonical FireCNN is importable.

    Guarded: never raises; worst case the loader reports UNAVAILABLE.
    """
    if "fire_cnn_model" in sys.modules:
        return
    try:
        root = Path(__file__).resolve().parents[3]  # .../backend/app/services -> root
        src = root / "ai-model" / "src"
        if src.is_dir() and str(src) not in sys.path:
            sys.path.insert(0, str(src))
    except Exception:  # pragma: no cover - path resolution should not fail
        logger.debug("could not resolve ai-model src for image CNN")


_torch = None
_torch_nn = None
_PILImage = None
_torchvision_transforms = None


def _load_optional_libraries() -> bool:
    """Import torch / PIL lazily; returns True only when all are available."""
    global _torch, _torch_nn, _PILImage, _torchvision_transforms
    if _torch is None:
        try:
            import torch
            import torch.nn  # noqa: F401
            import torch.nn.functional as torch_functional
            from PIL import Image
            from torchvision import transforms
        except Exception as exc:  # pragma: no cover - optional deps
            logger.warning("image verification unavailable: %s", exc)
            _torch = False
            return False
        _torch = torch
        _torch_nn = torch_functional
        _PILImage = Image
        _torchvision_transforms = transforms
    return bool(_torch)


def get_image_verification_status() -> str:
    """Report the module-level image verification status.

    A fire/no-fire label is inherently per-image and lives on each result, so
    the module-level status is UNAVAILABLE (exactly as the original stub
    behaved). Use `classify_image_bytes` for real per-image verification.
    """
    return AI_IMAGE_VERIFICATION_UNAVAILABLE


# ------------------------------------------------------------------- loader
_loaded_model = None
_load_lock = threading.Lock()


def image_verification_available() -> bool:
    """True when a model is configured and loadable (no image required)."""
    try:
        return _load_model() is not None
    except Exception:  # pragma: no cover - defensive
        return False


def get_image_verification_model_metadata() -> Optional[dict]:
    """Return {name, version, architecture} or None when unavailable."""
    model = _load_model()
    if model is None:
        return None
    return model.get("metadata")


def _load_model() -> Optional[dict]:
    """Load and cache {model, manifest, metadata}; None when unavailable."""
    global _loaded_model
    if _loaded_model is not None:
        return _loaded_model
    with _load_lock:
        if _loaded_model is not None:
            return _loaded_model

        model_name = config.get_image_verification_model_name()
        if not model_name:
            logger.debug("image verification disabled (no model name configured)")
            return None
        model_path = config.get_image_verification_model_path()
        if not model_path or not os.path.isfile(model_path):
            logger.debug("image verification model artifact missing: %s", model_path)
            return None

        if not _load_optional_libraries():
            return None
        try:
            _ensure_model_package_importable()
            from fire_cnn_model import FireCNN
            torch = _torch

            checkpoint = torch.load(
                model_path, map_location="cpu", weights_only=False
            )
            manifest = (checkpoint or {}).get("manifest") or {}
            num_classes = int(manifest.get("num_classes", 2))
            model = FireCNN(num_classes=num_classes)
            model.load_state_dict(checkpoint["state_dict"])
            model.eval()
            _loaded_model = {
                "model": model,
                "manifest": manifest,
                "metadata": {
                    "name": model_name,
                    "version": _MODEL_VERSION_DEFAULT,
                    "architecture": manifest.get(
                        "architecture", "FireCNN (from-scratch compact CNN)"
                    ),
                    "artifact": os.path.basename(model_path),
                    "experimental": bool(manifest.get("experimental", False)),
                    "val_accuracy": manifest.get("val_accuracy"),
                },
            }
            logger.info("image verification model loaded: %s", model_path)
        except Exception as exc:  # noqa: BLE001 - never crash on model load
            logger.warning("image verification model load failed: %s", exc)
            _loaded_model = None
        return _loaded_model


def reset_image_verification_model_cache() -> None:
    """Drop the cached model (test helper)."""
    global _loaded_model
    with _load_lock:
        _loaded_model = None


def _make_unavailable(explanation: str, model_name: Optional[str] = None) -> dict:
    return {
        "status": AI_IMAGE_VERIFICATION_UNAVAILABLE,
        "confidence": None,
        "model": model_name,
        "isFire": None,
        "explanation": explanation,
    }


def classify_image_bytes(
    image_bytes: Optional[bytes],
    content_type: Optional[str] = None,
    *,
    model_name: Optional[str] = None,
) -> dict:
    """Run real CNN inference over raw image bytes.

    Returns a result dict with status FIRE / NO_FIRE / UNCERTAIN / UNAVAILABLE.
    Any failure (missing model, unreadable image, inference error) degrades to
    an honest UNAVAILABLE — never a fabricated label.
    """
    if not image_bytes:
        return _make_unavailable("No image bytes were provided for verification.")
    if model_name is None:
        model_name = config.get_image_verification_model_name()
    if not model_name:
        return _make_unavailable(
            "No image classification model is currently configured."
        )

    loaded = _load_model()
    if loaded is None:
        return _make_unavailable(
            "Image classification model is not available for verification.",
            model_name=model_name,
        )

    if not _load_optional_libraries():
        return _make_unavailable(
            "Image classification model dependencies are unavailable.",
            model_name=model_name,
        )

    try:
        image = _decode_image(image_bytes, content_type)
        if image is None:
            return _make_unavailable(
                "Could not decode the image for verification.",
                model_name=model_name,
            )
        return _predict(loaded, image, model_name)
    except Exception as exc:  # noqa: BLE001 - any inference failure -> UNAVAILABLE
        logger.warning("image verification inference failed: %s", exc)
        return _make_unavailable(
            "Image verification inference failed.", model_name=model_name
        )


def _decode_image(image_bytes: bytes, content_type: Optional[str]):
    """Decode raw bytes to a PIL RGB image; None on decode failure."""
    try:
        image = _PILImage.open(__import__("io").BytesIO(image_bytes))
        image.load()
        return image.convert("RGB")
    except Exception:  # noqa: BLE001 - malformed bytes are not a fatal error
        return None


def _predict(loaded: dict, image, model_name: str) -> dict:
    manifest = loaded["manifest"]
    model = loaded["model"]
    torch = _torch
    transforms = _torchvision_transforms

    resize = int(manifest.get("resize", 160))
    mean = tuple(manifest.get("normalize", {}).get("mean", (0.485, 0.456, 0.406)))
    std = tuple(manifest.get("normalize", {}).get("std", (0.229, 0.224, 0.225)))

    transform = transforms.Compose([
        transforms.Resize((resize, resize)),
        transforms.ToTensor(),
        transforms.Normalize(mean, std),
    ])
    tensor = transform(image).unsqueeze(0)

    with torch.no_grad():
        logits = model(tensor)
        probs = _torch_nn.softmax(logits, dim=1)[0]
        confidence = float(probs.max().item())
        idx = int(logits.argmax(dim=1).item())

    classes = manifest.get("classes") or []
    class_name = classes[idx] if idx < len(classes) else None
    threshold = config.get_image_verification_uncertain_threshold()

    if confidence < threshold:
        return {
            "status": AI_IMAGE_VERIFICATION_UNCERTAIN,
            "confidence": round(confidence, 4),
            "model": model_name,
            "isFire": None,
            "explanation": "The model could not confidently classify this image.",
        }

    is_fire = class_name == "fire"
    status = AI_IMAGE_VERIFICATION_FIRE if is_fire else AI_IMAGE_VERIFICATION_NO_FIRE
    return {
        "status": status,
        "confidence": round(confidence, 4),
        "model": model_name,
        "isFire": is_fire,
        "explanation": (
            "Fire detected in the image." if is_fire
            else "No fire detected in the image."
        ),
    }


def build_image_verification_result(
    report_image_url: Optional[str],
    model_name: Optional[str] = None,
) -> dict:
    """Build the image_verification field for a citizen report.

    Backward-compatible with the original stub: given only a URL (no image
    bytes available in this context) it cannot perform a real forward pass, so
    it reports UNAVAILABLE with an honest explanation. Real inference lives in
    `classify_image_bytes`, which is invoked by the report routes/intelligence
    once the stored image bytes are read.
    """
    if not report_image_url:
        return _make_unavailable("No image was provided with this report.")
    if model_name is None:
        model_name = config.get_image_verification_model_name()
    if model_name is None:
        return _make_unavailable(
            "No image classification model is currently configured."
        )
    return _make_unavailable(
        "Image classification model is not available for verification; "
        "image bytes are required for inference.",
        model_name=model_name,
    )
