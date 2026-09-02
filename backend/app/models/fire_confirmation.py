"""Multi-source fire confirmation model.

Phase 3 — Evidence-fusion input/output schema. The confirmation engine fuses
three independent signals with distinct semantics:

    CNN (image)        -> current-fire image evidence
    FIRMS/VIIRS        -> satellite active-fire observation
    BiLSTM (temporal)  -> environmental prediction of FUTURE fire risk

The fusion is a deterministic policy (see confirmation_service) — never a
naive probability average, and future risk is never treated as proof of a
current fire. Verdict categories align with the existing incident lifecycle.
"""
from datetime import datetime
from typing import Dict, List, Optional

from app.models.base import CamelModel


class FireConfirmationInput(CamelModel):
    """Evidence for one confirmation evaluation at a single event point.

    Sources are each optional; the engine reports honest UNAVAILABLE whenever
    a source could not be evaluated. At least one usable source is expected
    before a verdict is produced.
    """

    latitude: float
    longitude: float
    event_time: datetime

    # CNN evidence: either a pre-computed image-verification result dict
    # (status/confidence/isFire/model) or raw image bytes in the calling
    # layer that produced it. The service reuses the Phase 1 image
    # verification pipeline; it never re-trains or changes that contract.
    cnn_result: Optional[dict] = None

    # Alternative CNN source: base64-encoded image bytes. When cnn_result is
    # absent, the service decodes these and runs the existing Phase 1 CNN via
    # classify_image_bytes.
    image_bytes_base64: Optional[str] = None
    image_content_type: Optional[str] = "image/jpeg"

    # FIRMS/VIIRS evidence: pre-fetched detections (the service reuses the
    # existing FIRMS ingestion/retrieval layer). Each detection is a
    # FireDetection-shaped dict with latitude, longitude, detectedAt.
    satellite_detections: Optional[List[dict]] = None

    # When satellite_detections is not provided, optionally resolve fresh
    # detections from the persisted fire_detections collection via the
    # existing FireService.get_nearby_fires (reused, not duplicated here).
    use_database_satellites: bool = False

    # When satellite_detections is not provided, optionally pull current
    # FIRMS observations live from NASA FIRMS (Phase 10). The confirmation
    # policy and verdict semantics are unchanged; FIRMS merely supplies the
    # satellite observation stream. If FIRMS is disabled/misconfigured or the
    # live call fails, the satellite block degrades to an honest UNAVAILABLE
    # rather than aborting the evaluation.
    use_live_firms: bool = False
    # Live source to query (FIRMS area source token, e.g. VIIRS_SNPP_NRT).
    # Overrides the module default when set.
    live_firms_source: Optional[str] = None

    # BiLSTM evidence: pre-computed temporal-risk result dict
    # (status/probability/riskLevel/...). The service reuses the Phase 2
    # BiLSTM pipeline; it is never retrained or re-manifested here.
    bilstm_result: Optional[dict] = None

    # Alternative BiLSTM source: raw daily-sequence window + region. When
    # bilstm_result is absent and this sequence is present, the service runs
    # the existing Phase 2 predict_sequence.
    temporal_sequence: Optional[List[dict]] = None
    region: Optional[str] = None

    # Policy / distance overrides. None -> the configured defaults.
    satellite_radius_km: Optional[float] = None
    freshness_hours: Optional[float] = None
    satellite_max_age_hours: Optional[float] = None


class ConfirmedHotspot(CamelModel):
    """Spatially/temporally relevant satellite hotspot details."""

    fire_id: Optional[str] = None
    latitude: float
    longitude: float
    detected_at: datetime
    distance_km: float
    age_hours: float
    fresh: bool
    satellite: Optional[str] = None
    instrument: Optional[str] = None
    confidence: Optional[str] = None


class SatelliteEvidence(CamelModel):
    """Processed satellite evidence block for the verdict."""

    status: str
    hotspots_considered: int
    relevant_hotspots: List[ConfirmedHotspot]
    nearest_distance_km: Optional[float] = None
    spatial_radius_km: float
    freshness_hours: float
    max_age_hours: float
    explanation: str

    # Phase 10 live FIRMS provenance (additive, never required). When the
    # satellite block came from a live NASA FIRMS read these fields describe
    # the product and retrieval time so clients can distinguish LIVE data from
    # DEMO/persisted data. `retrieved_at` is the API retrieval time — always
    # separate from the satellite observation (`detected_at`) times.
    source: Optional[str] = None
    product: Optional[str] = None
    live: bool = False
    retrieved_at: Optional[datetime] = None
    # Live-read accounting: how many observations the live FIRMS fetch skipped.
    stale_omitted: Optional[int] = None
    spatially_filtered_out: Optional[int] = None


class FireConfirmationResult(CamelModel):
    """Output of the deterministic evidence-fusion policy."""

    verdict: str
    current_fire_evidence: bool
    future_risk: bool
    reason_code: str
    explanation: str
    policy_version: str

    # Source evidence blocks (honest UNAVAILABLE when a source could not run).
    cnn: Optional[dict] = None
    satellite: Optional[SatelliteEvidence] = None
    bilstm: Optional[dict] = None

    # Source timestamps of each evidence stream when available.
    source_timestamps: Dict[str, Optional[datetime]] = None

    # Geographic distance between the event point and the nearest relevant
    # satellite hotspot, when applicable.
    distance_to_nearest_hotspot_km: Optional[float] = None

    # Effective policy thresholds used for this evaluation (transparency).
    policy: Optional[dict] = None

    # If this verdict were fed into the incident workflow, the eligible
    # incident lifecycle status (see incident_service). Always None for
    # verdicts that carry no current-fire action (FUTURE_RISK and below).
    incident_status_suggestion: Optional[str] = None