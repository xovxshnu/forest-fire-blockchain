"""Multi-source fire confirmation engine.

Phase 3 — deterministic evidence-fusion across three signals with distinct
semantics:

    CNN (image)        -> current-fire IMAGE evidence
    FIRMS/VIIRS        -> satellite ACTIVE-FIRE observation
    BiLSTM (temporal)  -> environmental prediction of FUTURE fire risk

Design promises (must hold forever):

  * Probabilities are NEVER averaged. The verdict comes from an explicit,
    ordered policy table (confirmation-policy-v1) below.
  * Elevated BiLSTM risk is NEVER treated as proof of a current fire. BiLSTM
    HIGH alone -> FUTURE_RISK, not CONFIRMED_FIRE.
  * A satellite hotspot only corroborates when it is spatially relevant
    (within radius) AND temporally fresh; stale hotspots are recorded but age
    is explicitly accounted for and never upgrades an image alone.
  * Source failure degrades to honest per-source UNAVAILABLE, reusing each
    existing service contract (image_verification_service,
    bilstm_service, FireService). Nothing here retrains a model, replaces
    FIRMS retrieval, or fabricates a confidence score.
  * The verdict maps to the existing incident lifecycle (see
    incident_service) only as a suggestion — no incident is created and no
    emergency notification fires from this engine.
"""
from __future__ import annotations

import base64
import math
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from app import config
from app.models.fire_confirmation import (
    ConfirmedHotspot,
    FireConfirmationInput,
    FireConfirmationResult,
    SatelliteEvidence,
)
from app.services.fire_service import FireService
from app.services.geo import haversine_km
from app.services.image_verification_service import (
    AI_IMAGE_VERIFICATION_FIRE,
    AI_IMAGE_VERIFICATION_NO_FIRE,
    AI_IMAGE_VERIFICATION_UNCERTAIN,
    AI_IMAGE_VERIFICATION_UNAVAILABLE,
    classify_image_bytes,
)
from app.services.firms_service import (
    FIRMSConfigError,
    FIRMSService,
    FIRMSTransportError,
    FIRMSValidationError,
)
from app.services.bilstm_service import (
    AI_BILSTM_STATUS_OK,
    predict_sequence as bilstm_predict,
)
from app.services.incident_service import (
    INCIDENT_STATUS_ASSESSING,
    INCIDENT_STATUS_DETECTED,
    INCIDENT_STATUS_VERIFIED,
)

CONFIRMATION_POLICY_VERSION = "confirmation-policy-v1"

# Verdict categories (aligned with the existing incident lifecycle).
VERDICT_CONFIRMED = "CONFIRMED"
VERDICT_PROBABLE = "PROBABLE"
VERDICT_NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"
VERDICT_FUTURE_RISK = "FUTURE_RISK"
VERDICT_NO_CURRENT_FIRE_EVIDENCE = "NO_CURRENT_FIRE_EVIDENCE"
VERDICT_UNAVAILABLE = "UNAVAILABLE"

# Satellite evidence states.
SATELLITE_STATE_FRESH_NEAR = "FRESH_NEAR"
SATELLITE_STATE_STALE_NEAR = "STALE_NEAR"
SATELLITE_STATE_DISTANT_ONLY = "DISTANT_ONLY"
SATELLITE_STATE_NONE = "NONE"
SATELLITE_STATE_UNAVAILABLE = "UNAVAILABLE"

ELEVATED_RISK_LEVELS = {"HIGH", "CRITICAL"}

# Verdict -> incident lifecycle suggestion (never auto-applied here).
VERDICT_INCIDENT_STATUS: Dict[str, Optional[str]] = {
    VERDICT_CONFIRMED: INCIDENT_STATUS_VERIFIED,
    VERDICT_PROBABLE: INCIDENT_STATUS_ASSESSING,
    VERDICT_NEEDS_CONFIRMATION: INCIDENT_STATUS_DETECTED,
    VERDICT_FUTURE_RISK: None,
    VERDICT_NO_CURRENT_FIRE_EVIDENCE: None,
    VERDICT_UNAVAILABLE: None,
}


def _cnn_state(cnn: Optional[dict]) -> str:
    """Normalize a Phase-1 image-verification result to a policy state."""
    if not isinstance(cnn, dict):
        return AI_IMAGE_VERIFICATION_UNAVAILABLE
    status = cnn.get("status")
    return status if status is not None else AI_IMAGE_VERIFICATION_UNAVAILABLE


def _bilstm_state(bil: Optional[dict]) -> str:
    """Normalize a Phase-2 BiLSTM result to {ELEVATED_RISK, LOW_RISK, UNAVAILABLE}."""
    if not isinstance(bil, dict) or bil.get("status") != AI_BILSTM_STATUS_OK:
        return "UNAVAILABLE"
    if bil.get("risk_level") in ELEVATED_RISK_LEVELS:
        return "ELEVATED_RISK"
    return "LOW_RISK"


def _detection_point(item) -> Optional[Tuple[float, float, datetime]]:
    """Read (lat, lng, detected_at) from a FireDetection or dict/dict-like."""
    if hasattr(item, "latitude") and hasattr(item, "longitude"):
        lat, lng = float(item.latitude), float(item.longitude)
        detected_at = getattr(item, "detected_at", None)
    else:
        try:
            lat = float(item.get("latitude") if isinstance(item, dict) else item[0])
            lng = float(item.get("longitude") if isinstance(item, dict) else item[1])
        except (TypeError, ValueError, IndexError):
            return None
        detected_at = item.get("detected_at") or item.get("detectedAt")
    if isinstance(detected_at, str):
        try:
            parsed = datetime.fromisoformat(detected_at.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            detected_at = parsed.astimezone(timezone.utc)
        except ValueError:
            return None
    if not isinstance(detected_at, datetime):
        return None
    if detected_at.tzinfo is None:
        detected_at = detected_at.replace(tzinfo=timezone.utc)
    detected_at = detected_at.astimezone(timezone.utc)
    return lat, lng, detected_at


def _satellite_state(
    detections: Optional[List[dict]],
    event_lat: float,
    event_lng: float,
    event_time: datetime,
    radius_km: float,
    freshness_hours: float,
    max_age_hours: float,
    unavailable_note: Optional[str] = None,
) -> Tuple[str, List[ConfirmedHotspot], Optional[float], int, str]:
    """Derive the satellite evidence state deterministically.

    Returns (state, relevant_hotspots, nearest_distance_km, considered, note).
    """
    if detections is None:
        return (
            SATELLITE_STATE_UNAVAILABLE,
            [],
            None,
            0,
            unavailable_note or "No FIRMS/VIIRS data was available for this event.",
        )

    relevant: List[ConfirmedHotspot] = []
    is_fresh = False
    is_stale = False
    considered = 0
    nearest_distance: Optional[float] = None

    for item in detections:
        point = _detection_point(item)
        if point is None:
            continue
        lat, lng, detected_at = point
        try:
            distance = haversine_km(event_lat, event_lng, lat, lng)
        except ValueError:
            continue
        considered += 1
        if nearest_distance is None or distance < nearest_distance:
            nearest_distance = round(distance, 3)

        if distance > radius_km:
            continue
        age_hours = (event_time - detected_at).total_seconds() / 3600.0
        if abs(age_hours) > max_age_hours:
            continue

        fresh = abs(age_hours) <= freshness_hours
        is_fresh = is_fresh or fresh
        is_stale = is_stale or not fresh

        relevant.append(
            ConfirmedHotspot(
                fire_id=(
                    item.get("fire_id") or item.get("fireId")
                    if isinstance(item, dict)
                    else getattr(item, "fire_id", None)
                ),
                latitude=round(lat, 6),
                longitude=round(lng, 6),
                detected_at=detected_at,
                distance_km=round(distance, 3),
                age_hours=round(age_hours, 3),
                fresh=fresh,
                satellite=(
                    item.get("satellite") if isinstance(item, dict)
                    else getattr(item, "satellite", None)
                ),
                instrument=(
                    item.get("instrument") if isinstance(item, dict)
                    else getattr(item, "instrument", None)
                ),
                confidence=(
                    str(item.get("confidence")) if isinstance(item, dict)
                    else getattr(item, "confidence", None)
                ),
            )
        )

    relevant.sort(key=lambda h: h.distance_km)

    if not considered:
        return (
            SATELLITE_STATE_NONE,
            relevant,
            None,
            0,
            "No FIRMS/VIIRS hotspots were found for this event.",
        )

    if is_fresh:
        state = SATELLITE_STATE_FRESH_NEAR
        note = "A spatially relevant, temporally fresh FIRMS/VIIRS hotspot corroborates the event."
    elif is_stale:
        state = SATELLITE_STATE_STALE_NEAR
        note = (
            "A spatially relevant satellite hotspot exists but is outside the "
            "freshness window; its age is accounted for and it does not give "
            "full current corroboration."
        )
    else:
        state = SATELLITE_STATE_DISTANT_ONLY
        note = (
            "No FIRMS/VIIRS hotspot is within the spatial relevance radius; "
            "satellite data does not corroborate this event."
        )
    return state, relevant, nearest_distance, considered, note


def _resolve_cnn(cnn: Optional[dict]) -> dict:
    """Return the CNN evidence block exactly as produced by Phase 1."""
    if not isinstance(cnn, dict):
        return {
            "status": AI_IMAGE_VERIFICATION_UNAVAILABLE,
            "confidence": None,
            "model": None,
            "explanation": "No image evidence was available for this event.",
        }
    return {
        "status": cnn.get("status", AI_IMAGE_VERIFICATION_UNAVAILABLE),
        "confidence": cnn.get("confidence"),
        "model": cnn.get("model"),
        "isFire": cnn.get("isFire"),
        "explanation": cnn.get("explanation"),
    }


def _resolve_bilstm(bil: Optional[dict]) -> Optional[dict]:
    """Return the BiLSTM evidence block exactly as produced by Phase 2."""
    if not isinstance(bil, dict):
        return None
    return {
        "status": bil.get("status", "UNAVAILABLE"),
        "probability": bil.get("probability"),
        "risk_level": bil.get("risk_level"),
        "model": bil.get("model"),
        "prediction_horizon": bil.get("prediction_horizon"),
        "explanation": bil.get("explanation"),
    }


# --------------------------------------------------------------------------- policy


def _apply_policy(
    cnn_state: str, sat_state: str, risk_state: str
) -> Tuple[str, str, str]:
    """Deterministic ordered policy table (confirmation-policy-v1).

    Returns (verdict, reason_code, explanation_basis).

    Source states:
        cnn_state  FIRE | NO_FIRE | UNCERTAIN | UNAVAILABLE
        sat_state  FRESH_NEAR | STALE_NEAR | DISTANT_ONLY | NONE | UNAVAILABLE
        risk_state ELEVATED_RISK | LOW_RISK | UNAVAILABLE
    """
    if (
        cnn_state == AI_IMAGE_VERIFICATION_UNAVAILABLE
        and sat_state == SATELLITE_STATE_UNAVAILABLE
        and risk_state == "UNAVAILABLE"
    ):
        return (
            VERDICT_UNAVAILABLE,
            "NO_USABLE_SOURCES",
            "no usable evidence source was available for this event",
        )

    # 1. Two independent current-fire sources agree -> CONFIRMED.
    if cnn_state == AI_IMAGE_VERIFICATION_FIRE and sat_state == SATELLITE_STATE_FRESH_NEAR:
        if risk_state == "ELEVATED_RISK":
            return (
                VERDICT_CONFIRMED,
                "ALL_SOURCES_AGREE",
                "image evidence, a fresh nearby satellite hotspot and elevated "
                "future fire risk all agree on a current fire",
            )
        return (
            VERDICT_CONFIRMED,
            "MULTI_SOURCE_CURRENT_EVIDENCE",
            "image evidence and a fresh nearby satellite hotspot both indicate "
            "a current fire",
        )

    # 2. Image evidence + spatially relevant but stale satellite observation.
    if cnn_state == AI_IMAGE_VERIFICATION_FIRE and sat_state == SATELLITE_STATE_STALE_NEAR:
        return (
            VERDICT_PROBABLE,
            "IMAGE_WITH_STALE_SATELLITE",
            "image evidence indicates a fire and a nearby satellite hotspot "
            "corroborates a recent burn; the hotspot is older than the "
            "freshness window so the fire is not fully confirmed",
        )

    # 3. Image evidence + elevated future risk.
    if cnn_state == AI_IMAGE_VERIFICATION_FIRE and risk_state == "ELEVATED_RISK":
        return (
            VERDICT_PROBABLE,
            "IMAGE_WITH_ELEVATED_RISK",
            "image evidence indicates a fire and environmental models predict "
            "elevated future fire risk; not independently corroborated by a "
            "fresh satellite hotspot",
        )

    # 4. Image evidence alone.
    if cnn_state == AI_IMAGE_VERIFICATION_FIRE:
        return (
            VERDICT_NEEDS_CONFIRMATION,
            "IMAGE_DETECTED",
            "image evidence indicates a possible fire with no fresh satellite "
            "corroboration",
        )

    # 5. Conflicting current-fire signals (image no-fire vs fresh hotspot).
    if (
        cnn_state == AI_IMAGE_VERIFICATION_NO_FIRE
        and sat_state == SATELLITE_STATE_FRESH_NEAR
    ):
        if risk_state == "ELEVATED_RISK":
            return (
                VERDICT_PROBABLE,
                "CONFLICT_WITH_ELEVATED_RISK",
                "a fresh satellite hotspot and elevated future risk suggest a "
                "fire but the image classified no fire; conflict prevents "
                "confirmation",
            )
        return (
            VERDICT_NEEDS_CONFIRMATION,
            "CONFLICTING_EVIDENCE",
            "a fresh satellite hotspot suggests a fire but the image "
            "classified no fire; the signals conflict and need review",
        )

    # 6. Fresh satellite hotspot + elevated future risk.
    if sat_state == SATELLITE_STATE_FRESH_NEAR and risk_state == "ELEVATED_RISK":
        return (
            VERDICT_PROBABLE,
            "SATELLITE_WITH_ELEVATED_RISK",
            "a fresh nearby satellite hotspot indicates an active fire and "
            "environmental models predict elevated future risk",
        )

    # 7. Fresh satellite hotspot alone.
    if sat_state == SATELLITE_STATE_FRESH_NEAR:
        return (
            VERDICT_NEEDS_CONFIRMATION,
            "SATELLITE_DETECTED",
            "a fresh nearby satellite hotspot indicates a possible active fire "
            "but no independent image evidence was available",
        )

    # 8. Stale satellite hotspot + elevated future risk.
    if sat_state == SATELLITE_STATE_STALE_NEAR and risk_state == "ELEVATED_RISK":
        return (
            VERDICT_PROBABLE,
            "STALE_SATELLITE_WITH_ELEVATED_RISK",
            "a nearby satellite hotspot shows a recent burn and elevated "
            "future risk supports the picture; the aged hotspot prevents full "
            "confirmation",
        )

    # 9. Stale satellite hotspot alone.
    if sat_state == SATELLITE_STATE_STALE_NEAR:
        return (
            VERDICT_NEEDS_CONFIRMATION,
            "STALE_SATELLITE_ONLY",
            "a nearby satellite hotspot shows a recent burn but is older than "
            "the freshness window and lacks independent corroboration",
        )

    # 10. Elevated future risk without any current-fire evidence.
    if risk_state == "ELEVATED_RISK":
        return (
            VERDICT_FUTURE_RISK,
            "FUTURE_RISK_ONLY",
            "environmental models predict elevated future fire risk but no "
            "current-fire evidence was observed; this is NOT a confirmed fire",
        )

    return (
        VERDICT_NO_CURRENT_FIRE_EVIDENCE,
        "NO_CURRENT_FIRE_EVIDENCE",
        "no current-fire evidence and no elevated future risk were observed",
    )


# --------------------------------------------------------------------------- entry

async def confirm_fire(input_: FireConfirmationInput) -> FireConfirmationResult:
    """Run the deterministic multi-source confirmation policy for one event.

    Reuses (never duplicates or retrains):
        - Phase 1 CNN: classify_image_bytes
        - Phase 2 BiLSTM: predict_sequence
        - FIRMS retrieval: FireService.get_nearby_fires (persisted detections)
        - geography: geo.haversine_km
        - incident lifecycle: status constants (read-only suggestion)
    """
    event_lat = float(input_.latitude)
    event_lng = float(input_.longitude)
    event_time = input_.event_time
    if event_time.tzinfo is None:
        event_time = event_time.replace(tzinfo=timezone.utc)
    else:
        event_time = event_time.astimezone(timezone.utc)

    effective_radius = float(
        input_.satellite_radius_km
        if input_.satellite_radius_km is not None
        else config.get_confirmation_satellite_radius_km()
    )
    effective_freshness = float(
        input_.freshness_hours
        if input_.freshness_hours is not None
        else config.get_confirmation_freshness_hours()
    )
    effective_max_age = float(
        input_.satellite_max_age_hours
        if input_.satellite_max_age_hours is not None
        else config.get_confirmation_satellite_max_age_hours()
    )

    # --- CNN evidence (reuse Phase 1 service). -----------------------------
    cnn_result = input_.cnn_result
    if not isinstance(cnn_result, dict) and input_.image_bytes_base64:
        try:
            image_bytes = base64.b64decode(input_.image_bytes_base64, validate=True)
        except (ValueError, TypeError):
            image_bytes = None
        cnn_result = classify_image_bytes(
            image_bytes, input_.image_content_type or "image/jpeg"
        )
    cnn_block = _resolve_cnn(cnn_result)
    cnn_state = _cnn_state(cnn_result)

    # --- BiLSTM evidence (reuse Phase 2 service). --------------------------
    bilstm_result = input_.bilstm_result
    if not isinstance(bilstm_result, dict) and input_.temporal_sequence:
        bilstm_result = bilstm_predict(input_.temporal_sequence, input_.region)
    bilstm_block = _resolve_bilstm(bilstm_result)
    risk_state = _bilstm_state(bilstm_result)

    # --- FIRMS/VIIRS evidence (reuse existing retrieval). ------------------
    detections = input_.satellite_detections
    if detections is None and input_.use_database_satellites:
        fetched = await FireService.get_nearby_fires(
            event_lat, event_lng, effective_radius, limit=100
        )
        detections = [d.model_dump(by_alias=False) for d in fetched]

    # Phase 10: optional live NASA FIRMS read. FIRMS never gates the verdict —
    # a live failure degrades the satellite block, and the remainder reverts
    # to the pre-existing DEMO path. The verdict stays policy-driven.
    satellite_live_meta: Optional[Dict[str, object]] = None
    live_unavailable_note: Optional[str] = None
    if detections is None and input_.use_live_firms:
        live_source = input_.live_firms_source or "VIIRS_SNPP_NRT"
        days = max(1, min(5, int(math.ceil(abs(effective_max_age) / 24.0))))
        try:
            live = await FIRMSService.fetch_live_observations(
                lat=event_lat,
                lng=event_lng,
                radius_km=effective_radius,
                source=live_source,
                day_range=days,
                max_age_hours=effective_max_age,
                max_results=config.get_firms_max_results(),
            )
            live_obs = live.get("observations") or []
            # [] (not None) so the satellite state reports NONE honestly —
            # FIRMS looked near the event and surfaced nothing current.
            detections = live_obs
            if not live_obs:
                live_unavailable_note = (
                    "NASA FIRMS was queried live but returned no current "
                    "active-fire observation near this event."
                )
            satellite_live_meta = {
                "live": True,
                "source": live.get("source"),
                "product": live.get("product"),
                "retrieved_at": live.get("retrievedAt"),
                "stale_omitted": live.get("staleOmitted"),
                "spatially_filtered_out": live.get("spatiallyFilteredOut"),
            }
        except (FIRMSConfigError, FIRMSTransportError, FIRMSValidationError) as exc:
            detections = None
            live_unavailable_note = str(exc)
            satellite_live_meta = {"live": True}

    sat_state, relevant, nearest_km, considered, sat_note = _satellite_state(
        detections,
        event_lat,
        event_lng,
        event_time,
        effective_radius,
        effective_freshness,
        effective_max_age,
        unavailable_note=live_unavailable_note,
    )

    # --- Deterministic policy. ---------------------------------------------
    verdict, reason_code, basis = _apply_policy(cnn_state, sat_state, risk_state)

    satellite_evidence = SatelliteEvidence(
        status=sat_state,
        hotspots_considered=considered,
        relevant_hotspots=relevant,
        nearest_distance_km=nearest_km,
        spatial_radius_km=round(effective_radius, 3),
        freshness_hours=round(effective_freshness, 3),
        max_age_hours=round(effective_max_age, 3),
        explanation=sat_note,
    )
    if satellite_live_meta:
        retrieved_raw = satellite_live_meta.get("retrieved_at")
        retrieved_at = None
        if isinstance(retrieved_raw, str):
            try:
                retrieved_at = datetime.fromisoformat(retrieved_raw.replace("Z", "+00:00"))
            except ValueError:
                retrieved_at = None
        satellite_evidence.retrieved_at = retrieved_at
        satellite_evidence.live = True if satellite_live_meta.get("live") else False
        satellite_evidence.source = satellite_live_meta.get("source")
        satellite_evidence.product = satellite_live_meta.get("product")
        satellite_evidence.stale_omitted = satellite_live_meta.get("stale_omitted")
        satellite_evidence.spatially_filtered_out = satellite_live_meta.get("spatially_filtered_out")

    current_fire_evidence = cnn_state == AI_IMAGE_VERIFICATION_FIRE or (
        sat_state == SATELLITE_STATE_FRESH_NEAR
    )
    future_risk = risk_state == "ELEVATED_RISK"

    explanation = (
        f"Verdict {verdict} ({reason_code}): image={cnn_state}, "
        f"satellite={sat_state}, future_risk={'ELEVATED' if future_risk else 'NONE' if risk_state != 'UNAVAILABLE' else 'UNAVAILABLE'}; "
        f"{basis}."
    )

    return FireConfirmationResult(
        verdict=verdict,
        current_fire_evidence=current_fire_evidence,
        future_risk=future_risk,
        reason_code=reason_code,
        explanation=explanation,
        policy_version=CONFIRMATION_POLICY_VERSION,
        cnn=cnn_block if cnn_state != AI_IMAGE_VERIFICATION_UNAVAILABLE else None,
        satellite=(
            satellite_evidence
            if detections is not None or input_.use_live_firms
            else None
        ),
        bilstm=bilstm_block,
        source_timestamps={
            "eventTime": event_time.isoformat(),
            "imageVerifiedAt": (
                datetime.now(timezone.utc).isoformat()
                if isinstance(cnn_result, dict) and cnn_result.get("status")
                else None
            ),
            "satelliteDetectedAt": (
                relevant[0].detected_at.isoformat() if relevant else None
            ),
            "temporalEvaluatedAt": (
                datetime.now(timezone.utc).isoformat()
                if isinstance(bilstm_result, dict)
                else None
            ),
        },
        distance_to_nearest_hotspot_km=nearest_km,
        policy={
            "version": CONFIRMATION_POLICY_VERSION,
            "spatialRadiusKm": round(effective_radius, 3),
            "freshnessHours": round(effective_freshness, 3),
            "satelliteMaxAgeHours": round(effective_max_age, 3),
            "elevatedRiskLevels": sorted(ELEVATED_RISK_LEVELS),
        },
        incident_status_suggestion=VERDICT_INCIDENT_STATUS[verdict],
    )