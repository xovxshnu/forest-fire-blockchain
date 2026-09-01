"""Citizen Report Live Intelligence response (Phase 5 Step 14.7.3).

Read/analyze payload for a single real citizen fire report. All nested
sources are produced by the intelligence engine from real, stored data:
    report               → the persisted citizen report (camelCase model)
    forestCorrelation    → FireCorrelationService output (nearestForest...)
    firmsDetections      → persisted NASA FIRMS detections (read-only)
    aiRiskLevel/Score    → stored forest AI risk (nearest correlated forest)
    evidence             → deterministic "Operational Evidence Confidence"
    incident             → existing FireIncident (promoted or null)
    resources            → nearest verified emergency resources (per type)
    timeline             → operational events with real server timestamps
"""
from datetime import datetime
from typing import List, Optional

from pydantic import Field

from app.models.base import CamelModel
from app.models.citizen_fire_report import CitizenFireReport


class CitizenReportIntelligence(CamelModel):
    report_id: str
    status: str
    assessed_at: datetime

    report: CitizenFireReport

    # Descriptive citizen evidence (the single always-present source).
    citizen_evidence: dict

    # Reused spatial-correlation engine output; null only when the assessment
    # could not be produced.
    forest_correlation: Optional[dict] = None

    firms_evidence: bool
    firms_detections: List[dict] = Field(default_factory=list)
    firms_note: Optional[str] = None

    ai_evidence: bool
    ai_risk_level: Optional[str] = None
    ai_risk_score: Optional[float] = None
    ai_note: Optional[str] = None

    # {"sources": [...], "count": n, "confidenceLevel": ..., "label": ...,
    #  "disclaimer": ...}
    evidence: dict

    eligible: bool
    incident: Optional[dict] = None
    incident_id: Optional[str] = None

    resources: dict
    timeline: List[dict] = Field(default_factory=list)

    # AI image verification (Step 14.7.6) — populated when an image
    # exists and verification is applicable; otherwise absent.
    image_verification: Optional[dict] = None

    # Corroborating citizen reports (Step 14.7.7).
    corroboration: Optional[dict] = None