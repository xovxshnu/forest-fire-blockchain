"""Citizen Report Live Intelligence Service (Phase 5 Step 14.7.3).

Connects a real citizen fire report to the existing operational subsystems —
spatial correlation, persisted NASA FIRMS detections, stored forest AI risk,
the incident engine, and emergency resource intelligence — WITHOUT duplicating
any of their algorithms. Every subsystem is reused as-is.

    citizen report (real GPS + photo + description)
        → forest correlation       (FireCorrelationService.correlate_point)
        → NASA FIRMS nearby        (FireService.get_nearby_fires, read-only)
        → stored AI forest risk    (correlated nearestForest, reused)
        → deterministic evidence   (this service)
        → incident eligibility + promotion (IncidentService, idempotent)
        → emergency resource intel (ResponseResourceService.nearest, reused)

Honesty rules (non-negotiable):
  * No fabricated reports, detections, forests, resources or coordinates.
  * Absence of FIRMS or AI data means the signal is unavailable — never that
    the event is safe.
  * `confidenceLevel` is labeled "Operational Evidence Confidence": a
    deterministic operational assessment, never a calibrated fire probability.
  * Promotion happens ONLY through the explicit POST /analyze action; the
    read-only GET /intelligence assessment never mutates state.
  * Every timeline timestamp is a real server time.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from app import config
from app.models.citizen_fire_report import (
    REPORT_STATUS_CORRELATED,
    REPORT_STATUS_INCIDENT_CREATED,
    REPORT_STATUS_NEW,
)
from app.services.citizen_report_service import CitizenReportService
from app.services.fire_correlation_service import FireCorrelationService
from app.services.fire_service import FireService
from app.services.geo import haversine_km
from app.services.incident_service import (
    ELIGIBLE_CORRELATION_LEVELS,
    IncidentService,
)
from app.services.image_verification_service import (
    build_image_verification_result,
    classify_image_bytes,
)
from app.services.response_resource_service import ResponseResourceService
from app.services.citizen_report_correlation_service import (
    find_corroborating_reports,
    build_corroboration_field,
)

SOURCE_CITIZEN_REPORT = "CITIZEN_REPORT"
SOURCE_NASA_FIRMS = "NASA_FIRMS"
SOURCE_AI_FOREST_RISK = "AI_FOREST_RISK"

CONFIDENCE_HIGH = "HIGH"
CONFIDENCE_MEDIUM = "MEDIUM"
CONFIDENCE_LOW = "LOW"
CONFIDENCE_UNKNOWN = "UNKNOWN"

EVIDENCE_LABEL = "Operational Evidence Confidence"
EVIDENCE_DISCLAIMER = (
    "Deterministic operational assessment — not a calibrated fire probability."
)

FIRMS_NOTE_AVAILABLE = None
FIRMS_NOTE_ABSENT = "No nearby NASA FIRMS detections available."
AI_NOTE_ABSENT = "AI risk data unavailable."
RESOURCE_NOTE_ABSENT = "No verified response resources available."

RESOURCE_TYPES = ("FIRE_STATION", "FOREST_OFFICE", "POLICE_STATION")
_RESOURCE_TYPE_TO_KEY = {
    "FIRE_STATION": "fireStation",
    "FOREST_OFFICE": "forestOffice",
    "POLICE_STATION": "policeStation",
}
_FIRMS_LIMIT = 10


class CitizenReportNotFoundError(LookupError):
    """Raised when the citizen report does not exist (mapped to 404)."""


def _ts(value: datetime) -> str:
    return value.isoformat()


def _classify_report_image(report) -> dict:
    """Run real CNN verification over a report's stored image when present.

    Falls back to the legacy URL-only description (UNAVAILABLE) when there is
    no image or the stored bytes cannot be read, so report intelligence never
    breaks on missing/unreadable images.
    """
    if not report.image_filename:
        return build_image_verification_result(report.image_url)
    try:
        path = CitizenReportService.resolve_image_path(report.image_filename)
        if path is None:
            return build_image_verification_result(report.image_url)
        with open(path, "rb") as handle:
            image_bytes = handle.read()
    except OSError:
        return build_image_verification_result(report.image_url)
    return classify_image_bytes(image_bytes, report.image_content_type)


def _normalized_ai_level(level: Optional[str]) -> Optional[str]:
    level = (level or "").strip().lower() or None
    if level in ("low", "moderate", "high", "critical"):
        return level
    return None


def _ai_level_from_score(score: Optional[float]) -> Optional[str]:
    if score is None:
        return None
    value = float(score)
    if value >= 0.8:
        return "critical"
    if value >= 0.6:
        return "high"
    if value >= 0.3:
        return "moderate"
    return "low"


class CitizenReportIntelligenceService:
    # ------------------------------------------------------------- evidence
    @staticmethod
    def evaluate_evidence(
        firms: bool,
        ai_level: Optional[str],
        intelligence_unavailable: bool = False,
    ) -> Dict:
        """Deterministic operational evidence assessment (Step 14.7.3).

        Sources always include the citizen report; NASA FIRMS is included when
        any nearby persisted detection exists; AI risk is included when the
        correlated forest carries a known risk signal.

        Confidence (exact rules):
            UNKNOWN  ⇔ required intelligence could not be assessed
            HIGH     ⇔ citizen + FIRMS                OR
                       citizen + AI (HIGH/CRITICAL)    OR
                       FIRMS + AI (HIGH/CRITICAL)
            MEDIUM   ⇔ citizen + one elevated signal (FIRMS or MODERATE AI)
            LOW      ⇔ citizen report only (no corroborating signal)

        Returns {"sources", "count", "confidenceLevel", "label", "disclaimer"}.
        """
        ai = _normalized_ai_level(ai_level)
        sources = [SOURCE_CITIZEN_REPORT]
        if firms:
            sources.append(SOURCE_NASA_FIRMS)
        if ai is not None:
            sources.append(SOURCE_AI_FOREST_RISK)

        elevated_ai = ai in ("moderate", "high", "critical")
        if intelligence_unavailable:
            level = CONFIDENCE_UNKNOWN
        elif firms and ai in ("high", "critical"):
            level = CONFIDENCE_HIGH
        elif firms:
            level = CONFIDENCE_HIGH
        elif ai in ("high", "critical"):
            level = CONFIDENCE_HIGH
        elif elevated_ai:
            level = CONFIDENCE_MEDIUM
        else:
            level = CONFIDENCE_LOW

        return {
            "sources": sources,
            "count": len(sources),
            "confidenceLevel": level,
            "label": EVIDENCE_LABEL,
            "disclaimer": EVIDENCE_DISCLAIMER,
        }

    @staticmethod
    def _ai_from_forest(nearest_forest: Optional[Dict]) -> "tuple[Optional[str], Optional[float]]":
        """Reuse the correlated forest's stored AI risk (never fabricated)."""
        if not nearest_forest:
            return None, None
        score = nearest_forest.get("riskScore")
        score = float(score) if score is not None else None
        level = _normalized_ai_level(nearest_forest.get("riskLevel"))
        if level is not None:
            return level, score
        if score is not None:
            return _ai_level_from_score(score), score
        return None, None

    @staticmethod
    def _ai_available(level: Optional[str], score: Optional[float]) -> bool:
        return level is not None or score is not None

    # ------------------------------------------------------------ resources
    @staticmethod
    async def _resource_summary(latitude: float, longitude: float) -> Dict:
        radius = config.get_incident_resource_radius_km()
        result: Dict = {
            "fireStation": None,
            "forestOffice": None,
            "policeStation": None,
            "proximityRadiusKm": radius,
            "note": None,
        }
        for resource_type in RESOURCE_TYPES:
            key = _RESOURCE_TYPE_TO_KEY[resource_type]
            try:
                nearest = await ResponseResourceService.nearest(
                    latitude,
                    longitude,
                    resource_type=resource_type,
                    radius_km=radius,
                )
                result[key] = nearest.get("nearest")
            except Exception:
                result[key] = None
        if result["fireStation"] is None and result["forestOffice"] is None and result["policeStation"] is None:
            result["note"] = RESOURCE_NOTE_ABSENT
        return result

    # ------------------------------------------------------------ firms
    @staticmethod
    def _firms_summary(detection, latitude: float, longitude: float) -> Dict:
        return {
            "fireId": detection.fire_id,
            "latitude": detection.latitude,
            "longitude": detection.longitude,
            "detectedAt": _ts(detection.detected_at),
            "confidence": detection.confidence,
            "satellite": detection.satellite,
            "instrument": detection.instrument,
            "source": detection.source,
            "distanceKm": round(
                haversine_km(latitude, longitude, detection.latitude, detection.longitude), 3
            ),
        }

    # ------------------------------------------------------------ assessment
    @classmethod
    async def assess(cls, report_id: str, persist: bool = True) -> Dict:
        """Build live intelligence for one real report.

        persist=True  (POST /citizen/reports/{id}/analyze): advances status and
                       may promote the report into an existing FireIncident.
        persist=False (GET  /citizen/reports/{id}/intelligence): read-only
                       assessment — never changes status and never creates an
                       incident.

        Returns a dict shaped as CitizenReportIntelligence (camelCase JSON).
        """
        report = await CitizenReportService.get_report(report_id)
        if report is None:
            raise CitizenReportNotFoundError(f"report {report_id} not found")

        now = datetime.now(timezone.utc)
        timeline: List[Dict] = [
            {"event": "citizen_report_received", "at": _ts(report.reported_at)}
        ]
        unavailable = {"correlation": False, "firms": False, "ai": False}

        # 1. Forest correlation — reuses the existing engine for a point.
        correlation = None
        try:
            correlation = await FireCorrelationService.correlate_point(
                report.latitude, report.longitude, subject_id=report.report_id
            )
            timeline.append({"event": "forest_correlation_completed", "at": _ts(now)})
        except Exception:
            unavailable["correlation"] = True
            timeline.append({"event": "forest_correlation_unavailable", "at": _ts(now)})

        # 2. NASA FIRMS evidence — read-only, persisted detections only.
        detections: List = []
        try:
            radius = config.get_citizen_firms_evidence_radius_km()
            detections = await FireService.get_nearby_fires(
                report.latitude, report.longitude, radius_km=radius, limit=_FIRMS_LIMIT
            )
            timeline.append({"event": "satellite_evidence_checked", "at": _ts(now)})
        except Exception:
            unavailable["firms"] = True
            timeline.append({"event": "satellite_evidence_unavailable", "at": _ts(now)})

        # 3. AI risk — the correlated forest's stored risk (reused, not rerun).
        try:
            nearest_forest = (correlation or {}).get("nearestForest")
            ai_level, ai_score = cls._ai_from_forest(nearest_forest)
        except Exception:
            ai_level, ai_score = None, None
            unavailable["ai"] = True
        nearest_forest = (correlation or {}).get("nearestForest")
        ai_available = cls._ai_available(ai_level, ai_score)
        if not ai_available:
            # No correlated forest's stored AI signal exists: the signal is
            # unavailable — never an implicit "safe" reading.
            unavailable["ai"] = True
        timeline.append({"event": "ai_risk_checked", "at": _ts(now)})

        # 4b. AI image verification (Step 14.7.6).
        image_verification = _classify_report_image(report)
        timeline.append({"event": "image_verification_checked", "at": _ts(now)})

        # 4c. Citizen report corroboration (Step 14.7.7).
        corroboration_raw = await find_corroborating_reports(
            report.report_id,
            report.latitude,
            report.longitude,
            report.reported_at,
        )
        corroboration = build_corroboration_field(corroboration_raw)
        timeline.append({"event": "citizen_corroboration_checked", "at": _ts(now)})

        # 5. Multi-source evidence (deterministic).
        intelligence_unavailable = (
            unavailable["correlation"] and unavailable["firms"] and unavailable["ai"]
        )
        evidence = cls.evaluate_evidence(
            firms=bool(detections),
            ai_level=ai_level,
            intelligence_unavailable=intelligence_unavailable,
        )
        timeline.append(
            {
                "event": "evidence_assessed",
                "at": _ts(now),
                "confidence": evidence["confidenceLevel"],
            }
        )

        # 6. Incident eligibility — reuses the existing correlation gate.
        correlation_level = (correlation or {}).get("correlationLevel")
        eligible = bool(correlation_level and correlation_level in ELIGIBLE_CORRELATION_LEVELS)

        # 6. Promotion / status (persist only).
        incident = None
        if persist:
            if eligible:
                result = await IncidentService.create_incident_from_citizen_report(
                    report, correlation, evidence, timeline=timeline
                )
                if result.get("incident"):
                    incident = result["incident"]
            if report.status == REPORT_STATUS_NEW:
                updated = await CitizenReportService.update_report_status(
                    report.report_id, REPORT_STATUS_CORRELATED
                )
                report = updated
            if eligible and incident:
                updated = await CitizenReportService.update_report_status(
                    report.report_id,
                    REPORT_STATUS_INCIDENT_CREATED,
                    incident_id=(incident or {}).get("incidentId"),
                )
                report = updated
        else:
            existing = await IncidentService.get_incident_by_fire(report.report_id)
            if existing:
                incident = existing.model_dump(by_alias=True, mode="json")

        if incident:
            timeline.append({"event": "incident_created", "at": _ts(now)})

        # 7. Emergency resource intelligence (reused, never fabricated).
        resources = await cls._resource_summary(report.latitude, report.longitude)
        timeline.append({"event": "resources_evaluated", "at": _ts(now)})

        incident_id = (incident or {}).get("incidentId") if incident else None

        citizen_evidence = {
            "source": SOURCE_CITIZEN_REPORT,
            "reportId": report.report_id,
            "title": report.title,
            "reportedAt": _ts(report.reported_at),
            "latitude": report.latitude,
            "longitude": report.longitude,
            "imageAvailable": bool(report.image_url),
            "imageUrl": report.image_url,
        }

        return {
            "reportId": report.report_id,
            "status": report.status,
            "assessedAt": now,
            "report": report.model_dump(by_alias=True, mode="json"),
            "citizenEvidence": citizen_evidence,
            "forestCorrelation": correlation,
            "firmsEvidence": bool(detections),
            "firmsDetections": [
                cls._firms_summary(d, report.latitude, report.longitude) for d in detections
            ],
            "firmsNote": None if detections or unavailable["firms"] else FIRMS_NOTE_ABSENT,
            "aiEvidence": ai_available,
            "aiRiskLevel": ai_level,
            "aiRiskScore": ai_score,
            "aiNote": None if ai_available else AI_NOTE_ABSENT,
            "evidence": evidence,
            "eligible": eligible,
            "incident": incident,
            "incidentId": incident_id,
            "resources": resources,
            "timeline": timeline,
            "imageVerification": image_verification,
            "corroboration": corroboration,
        }