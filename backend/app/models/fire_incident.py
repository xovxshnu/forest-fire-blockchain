"""Fire Incident — the persistent operational lifecycle for a correlated
NASA FIRMS fire detection.

Sematic separation (never conflated):
    FireDetection            = observed satellite fire (NASA FIRMS)
    forestRiskScore/Level    = AI forest fire risk prediction (zone)
    correlationLevel         = spatial relationship fire ⟷ forest
    priority                 = operational priority (incident engine rule)

The incident references its source observation via `fireId`; it does not
duplicate the full FireDetection object.
"""
from datetime import datetime
from typing import List, Optional

from pydantic import Field

from app.models.base import CamelModel


class FireIncident(CamelModel):
    incident_id: str

    # Source observation reference (NASA FIRMS detection by default; a
    # citizen report ID when promoted via the citizen-report intelligence
    # engine). The incident never duplicates the full source object.
    fire_id: str

    # Source provenance (Step 14.7.3 — additive, backward compatible).
    # sourceType defaults to "FIRMS" so every pre-existing incident keeps its
    # established meaning; evidenceSources records the corroborating signals
    # that led to promotion.
    source_type: str = "FIRMS"
    source_report_id: Optional[str] = None
    evidence_sources: Optional[List[str]] = None

    # Operational event timeline (Step 14.7.3) — real server timestamps only.
    timeline: List[dict] = Field(default_factory=list)

    # Correlation event id for deduplication of corroborating reports (Step 14.7.7).
    correlation_event_id: Optional[str] = None

    # Operator resource assignments (Step 14.7.10).
    assignments: List[dict] = Field(default_factory=list)

    # Correlated forest zone (populated only for eligible correlations).
    forest_id: Optional[str] = None
    forest_name: Optional[str] = None

    # Fire location (from the detection, preserved for incident display).
    latitude: float
    longitude: float

    # Spatial correlation snapshot.
    distance_km: Optional[float] = None
    relationship: Optional[str] = None
    correlation_level: Optional[str] = None

    # Forest AI risk — kept separate from operational priority.
    forest_risk_level: Optional[str] = None
    forest_risk_score: Optional[float] = None

    # Satellite observation metadata.
    satellite_confidence: Optional[str] = None
    satellite_detected_at: Optional[datetime] = None

    # Lifecycle + operational priority (validated by incident_service).
    status: str = "DETECTED"
    priority: str = "LOW"

    created_at: datetime
    updated_at: datetime