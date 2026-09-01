"""BiLSTM temporal fire-risk service (Phase 2 upgrade).

Separate pipeline for FUTURE forest-fire risk alongside the existing
RandomForest baseline in ml/predict.py (which is untouched).

A sliding window of daily environmental observations (7 days by default) is
passed through a bidirectional LSTM which predicts the NEXT-day fire risk as a
probability; that probability is mapped to LOW / MEDIUM / HIGH / CRITICAL using
the same operational risk-policy thresholds as the RandomForest baseline for
consistency.

Resilience rules (mirror image_verification_service):
  * UNAVAILABLE (status) whenever the feature is not configured, the artifact
    is missing/unreadable, torch is absent, the sequence fails validation, or
    inference errors. Never a fabricated probability.
  * Lazy, thread-safe, cached model load.
  * The artifact path and model name always come from configuration, never
    hard-coded secrets/paths baked into code.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path
from typing import List, Optional, Union

from app import config

AI_BILSTM_STATUS_OK = "OK"
AI_BILSTM_STATUS_UNAVAILABLE = "UNAVAILABLE"
AI_BILSTM_STATUS_INVALID_INPUT = "INVALID_INPUT"

_FEATURE_COLUMNS = [
    "temperature", "humidity", "wind_speed", "rain",
    "ffmc", "dmc", "dc", "isi", "bui",
]
_REGION_COLUMNS = ["Bejaia", "Sidi-Bel Abbes"]
_DEFAULT_SEQ_LEN = 7
_DEFAULT_HORIZON = 1

logger = logging.getLogger(__name__)


def _ensure_model_package_importable() -> None:
    """Add ai-model/src to sys.path so FireBiLSTM is importable; never raises."""
    if "bilstm_model" in sys.modules:
        return
    try:
        root = Path(__file__).resolve().parents[3]
        src = root / "ai-model" / "src"
        if src.is_dir() and str(src) not in sys.path:
            sys.path.insert(0, str(src))
    except Exception:  # pragma: no cover - path resolution should not fail
        logger.debug("could not resolve ai-model src for BiLSTM")


_torch = None
_torch_nn = None


def _load_optional_libraries() -> bool:
    """Import torch lazily; True only when available."""
    global _torch, _torch_nn
    if _torch is None:
        try:
            import torch
            import torch.nn.functional as torch_functional
        except Exception as exc:  # pragma: no cover - optional dep
            logger.warning("BiLSTM service unavailable: %s", exc)
            _torch = False
            return False
        _torch = torch
        _torch_nn = torch_functional
    return bool(_torch)


_loaded = None
_load_lock = threading.Lock()


def reset_bilstm_model_cache() -> None:
    """Drop the cached model (test helper)."""
    global _loaded
    with _load_lock:
        _loaded = None


def bilstm_available() -> bool:
    """True when the model is configured and loadable."""
    try:
        model = _load_model()
        return model is not None
    except Exception:  # pragma: no cover - defensive
        return False


def get_bilstm_model_metadata() -> Optional[dict]:
    """Return {name, version, architecture, ...} or None when unavailable."""
    model = _load_model()
    if model is None:
        return None
    return dict(model.get("metadata") or {})


def _risk_level(probability: float, policy: dict) -> str:
    for level in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
        bounds = policy.get(level, {}).get("probability_range")
        if not bounds or len(bounds) != 2:
            continue
        lo, hi = float(bounds[0]), float(bounds[1])
        if lo <= probability < hi or (level == "CRITICAL" and probability == hi):
            return level
    return "UNKNOWN"


def _load_risk_policy() -> Optional[dict]:
    path = config.get_bilstm_risk_policy_path()
    if not path or not os.path.isfile(path):
        logger.debug("BiLSTM risk policy missing: %s", path)
        return None
    try:
        import json
        with open(path, "r", encoding="utf-8") as f:
            policy = json.load(f)
        if not isinstance(policy, dict) or "LOW" not in policy:
            return None
        return policy
    except Exception as exc:  # noqa: BLE001 - return None, degrade safely
        logger.warning("BiLSTM risk policy unreadable: %s", exc)
        return None


def _default_risk_policy() -> dict:
    """Canonical fallback thresholds (documented, not fabricated)."""
    return {
        "LOW": {"probability_range": [0.0, 0.2]},
        "MEDIUM": {"probability_range": [0.2, 0.5]},
        "HIGH": {"probability_range": [0.5, 0.75]},
        "CRITICAL": {"probability_range": [0.75, 1.0]},
    }


def _load_model() -> Optional[dict]:
    """Load and cache {model, manifest, metadata, policy}; None when unavailable."""
    global _loaded
    if _loaded is not None:
        return _loaded
    with _load_lock:
        if _loaded is not None:
            return _loaded

        model_name = config.get_bilstm_model_name()
        if not model_name:
            logger.debug("BiLSTM disabled (no model name configured)")
            return None
        model_path = config.get_bilstm_model_path()
        if not model_path or not os.path.isfile(model_path):
            logger.debug("BiLSTM artifact missing: %s", model_path)
            return None
        if not _load_optional_libraries():
            return None
        try:
            _ensure_model_package_importable()
            from bilstm_model import FireBiLSTM
            torch = _torch

            checkpoint = torch.load(
                model_path, map_location="cpu", weights_only=False
            )
            manifest = (checkpoint or {}).get("manifest") or {}
            input_size = int(manifest.get("input_size_per_timestep", 11))
            hidden = int(manifest.get("architecture", "").split("hidden=")[1].split()[0]) \
                if "hidden=" in str(manifest.get("architecture", "")) else 64
            model = FireBiLSTM(input_size=input_size, hidden_size=hidden, num_classes=2)
            model.load_state_dict(checkpoint["state_dict"])
            model.eval()

            policy = _load_risk_policy() or _default_risk_policy()
            _loaded = {
                "model": model,
                "manifest": manifest,
                "policy": policy,
                "metadata": {
                    "name": model_name,
                    "version": "v1",
                    "architecture": manifest.get(
                        "architecture", "FireBiLSTM (bidirectional LSTM)"
                    ),
                    "artifact": os.path.basename(model_path),
                    "sequence_length": int(manifest.get("sequence_length", _DEFAULT_SEQ_LEN)),
                    "prediction_horizon": int(manifest.get("prediction_horizon", _DEFAULT_HORIZON)),
                    "input_features": list(manifest.get("input_features", _FEATURE_COLUMNS)),
                    "params": manifest.get("params"),
                    "test_metrics": manifest.get("test_metrics"),
                    "experimental": bool(manifest.get("experimental", True)),
                },
            }
            logger.info("BiLSTM model loaded: %s", model_path)
        except Exception as exc:  # noqa: BLE001 - never crash on model load
            logger.warning("BiLSTM model load failed: %s", exc)
            _loaded = None
        return _loaded


def _make_unavailable(explanation: str, model_name: Optional[str] = None) -> dict:
    return {
        "status": AI_BILSTM_STATUS_UNAVAILABLE,
        "probability": None,
        "risk_level": None,
        "predicted_class": None,
        "model": model_name,
        "prediction_horizon": None,
        "explanation": explanation,
    }


def _make_invalid_input(explanation: str, model_name: Optional[str] = None) -> dict:
    return {
        "status": AI_BILSTM_STATUS_INVALID_INPUT,
        "probability": None,
        "risk_level": None,
        "predicted_class": None,
        "model": model_name,
        "prediction_horizon": None,
        "explanation": explanation,
    }


def validate_sequence(
    sequence: List[dict],
    region: Optional[str] = None,
    *,
    model: Optional[dict] = None,
    model_name: Optional[str] = None,
) -> tuple:
    """Validate a raw sequence against the model's expected contract.

    Returns (errors: List[str], normalized: Optional[dict]) where normalized
    holds the tensor-ready arrays and metadata needed by predict_sequence:
      {sequence, region_vec, seq_len, input_features, scaler_mean, scaler_std}
    A non-empty error list means validation failed and prediction must not run.
    """
    loaded = model or _load_model()
    if loaded is None:
        return ["model unavailable"], None
    manifest = loaded["manifest"]
    seq_len = int(manifest.get("sequence_length", _DEFAULT_SEQ_LEN))
    horizon = int(manifest.get("prediction_horizon", _DEFAULT_HORIZON))
    feature_cols = list(manifest.get("input_features", _FEATURE_COLUMNS))
    region_cols = list(manifest.get("static_features", {}).get("region", _REGION_COLUMNS))
    mean = _as_float_list(manifest.get("normalize", {}).get("mean"))
    std = _as_float_list(manifest.get("normalize", {}).get("std"))

    errors = []
    if not isinstance(sequence, list) or not sequence:
        errors.append("sequence must be a non-empty list of daily records")
        return errors, None
    if len(sequence) != seq_len:
        errors.append(f"sequence must contain exactly {seq_len} daily records (got {len(sequence)})")
        return errors, None
    if region is not None:
        region = str(region).strip()
        if region not in region_cols:
            errors.append(f"region must be one of {region_cols} (got '{region}')")
            region = None
    else:
        errors.append(
            "region is required: the temporal model is conditioned on a "
            f"region (one of {region_cols})"
        )

    numeric_errors = []
    for i, rec in enumerate(sequence):
        if not isinstance(rec, dict):
            numeric_errors.append(f"record {i}: must be a dict")
            continue
        for col in feature_cols:
            if col not in rec:
                numeric_errors.append(f"record {i}: missing feature '{col}'")
            else:
                try:
                    float(rec[col])
                except (TypeError, ValueError):
                    numeric_errors.append(f"record {i}: feature '{col}' must be numeric")
    if numeric_errors:
        errors.extend(numeric_errors[:5])
        if len(numeric_errors) > 5:
            errors.append(f"...and {len(numeric_errors) - 5} more validation errors")
        return errors, None

    # Build normalized sequence exactly as at training time.
    if len(mean) != len(feature_cols) or len(std) != len(feature_cols):
        errors.append("model manifest normalization is incompatible with feature set")
        return errors, None

    region_vec = [0.0] * len(region_cols)
    if region in region_cols:
        region_vec[region_cols.index(region)] = 1.0

    sequence_rows = []
    for rec in sequence:
        row = [float(rec[c]) for c in feature_cols]
        sequence_rows.append(row)
    import numpy as np  # noqa: WPS433 - numpy may be absent in exotic deploys
    raw = np.asarray(sequence_rows, dtype=np.float64)
    mean_arr = np.asarray(mean, dtype=np.float64)
    std_arr = np.asarray(std, dtype=np.float64)
    std_arr[std_arr == 0] = 1.0
    normalized = (raw - mean_arr) / std_arr

    seq = np.concatenate([
        normalized,
        np.tile(np.asarray(region_vec, dtype=np.float64), (seq_len, 1)),
    ], axis=1).astype(np.float32)

    if errors:
        return errors, None
    return [], {
        "sequence": seq,
        "seq_len": seq_len,
        "horizon": horizon,
        "input_features": feature_cols,
        "region_cols": region_cols,
        "manifest": manifest,
    }


def _as_float_list(values) -> list:
    if not values:
        return []
    return [float(v) for v in values]


def predict_sequence(
    sequence: List[dict],
    region: Optional[str] = None,
    *,
    model_name: Optional[str] = None,
) -> dict:
    """Predict next-day fire risk from a window of daily observations.

    Returns a result dict with status OK / UNAVAILABLE / INVALID_INPUT. On OK,
    `probability` is the model's fire probability in [0, 1], `risk_level` is
    mapped via the shared risk policy, and `prediction_horizon` states the
    horizon in days. Any failure degrades to an honest non-OK status.
    """
    if model_name is None:
        model_name = config.get_bilstm_model_name()
    if not model_name:
        return _make_unavailable(
            "No temporal fire-risk model is currently configured."
        )
    if not _load_optional_libraries():
        return _make_unavailable(
            "Temporal model dependencies are unavailable.", model_name=model_name
        )
    loaded = _load_model()
    if loaded is None:
        return _make_unavailable(
            "Temporal fire-risk model is not available for prediction.",
            model_name=model_name,
        )

    errors, prepared = validate_sequence(
        sequence, region, model=loaded, model_name=model_name
    )
    if errors:
        return _make_invalid_input(
            f"Temporal input validation failed: {'; '.join(errors)}",
            model_name=model_name,
        )

    seq = prepared["sequence"]
    horizon = prepared["horizon"]
    model = loaded["model"]
    policy = loaded["policy"]
    torch = _torch

    try:
        with torch.no_grad():
            x = torch.from_numpy(seq).unsqueeze(0)
            logits = model(x)
            prob = float(_torch_nn.softmax(logits, dim=1)[0, 1].item())
        prob = max(0.0, min(1.0, prob))
        risk = _risk_level(prob, policy)
        predicted_class = "fire" if prob >= 0.5 else "not fire"
        return {
            "status": AI_BILSTM_STATUS_OK,
            "probability": round(prob, 4),
            "risk_level": risk,
            "predicted_class": predicted_class,
            "model": model_name,
            "prediction_horizon": horizon,
            "explanation": (
                f"BiLSTM models the {horizon}-day-ahead fire risk from the "
                f"provided window of daily observations."
            ),
        }
    except Exception as exc:  # noqa: BLE001 - inference failure -> UNAVAILABLE
        logger.warning("BiLSTM inference failed: %s", exc)
        return _make_unavailable(
            "Temporal fire-risk inference failed.", model_name=model_name
        )