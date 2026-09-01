"""Phase 5 Step 14.7.3 — citizen report → live intelligence → incident promotion.

Unit tests only: every external subsystem is mocked (correlation, FIRMS
read-side, incident engine, resource intelligence, report persistence). No
MongoDB writes, no FIRMS traffic, no Ethereum transactions, no fabricated
publications. The production citizen_fire_reports collection stays empty.
"""
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.models.citizen_fire_report import (
    REPORT_STATUS_CORRELATED,
    REPORT_STATUS_INCIDENT_CREATED,
    REPORT_STATUS_NEW,
    CitizenFireReport,
)
from app.models.fire_detection import FireDetection
from app.models.fire_incident import FireIncident
from app.routes.citizen_reports import (
    analyze_citizen_report,
    get_citizen_report_intelligence,
)
from app.services.citizen_report_intelligence_service import (
    CONFIDENCE_HIGH,
    CONFIDENCE_LOW,
    CONFIDENCE_MEDIUM,
    CONFIDENCE_UNKNOWN,
    CitizenReportIntelligenceService,
    CitizenReportNotFoundError,
)
from app.services.citizen_report_service import (
    ALLOWED_REPORT_TRANSITIONS,
    CitizenReportService,
    InvalidReportStatusError,
    InvalidReportTransitionError,
)
from app.services.fire_correlation_service import FireCorrelationService
from app.services.fire_service import FireService
from app.services.incident_service import IncidentService
from app.services.response_resource_service import ResponseResourceService

FIXED_NOW = datetime(2026, 8, 31, 12, 0, 0, tzinfo=timezone.utc)


def make_report(
    report_id="FR-2026-000042",
    status=REPORT_STATUS_NEW,
    lat=11.1225,
    lng=76.3445,
    incident_id=None,
    image_url=None,
):
    return CitizenFireReport(
        report_id=report_id,
        title="Smoke near forest road",
        description="Grey smoke rising above the tree line.",
        latitude=lat,
        longitude=lng,
        image_url=image_url,
        image_filename=f"{report_id}.png" if image_url else None,
        image_content_type="image/png" if image_url else None,
        image_size=42 if image_url else None,
        reported_at=datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
        created_at=datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
        updated_at=datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
        status=status,
        incident_id=incident_id,
    )


def make_detection(fire_id="fd-1", lat=11.15, lng=76.32, confidence="80", satellite="N"):
    return FireDetection(
        fire_id=fire_id,
        latitude=lat,
        longitude=lng,
        detected_at=datetime(2026, 8, 31, 9, 0, tzinfo=timezone.utc),
        created_at=datetime(2026, 8, 31, 9, 0, tzinfo=timezone.utc),
        confidence=confidence,
        satellite=satellite,
        instrument="VIIRS",
        source="NASA FIRMS",
        source_id=f"src-{fire_id}",
        location={"type": "Point", "coordinates": [lng, lat]},
    )


def correlation(level="HIGH", risk_level="high", risk_score=0.87, distance=3.2):
    if level in ("HIGH", "MEDIUM", "LOW"):
        nearest = {
            "subjectId": "FR-2026-000042",
            "forestId": "F-102",
            "forestName": "Mudumalai Tiger Reserve",
            "distanceKm": distance,
            "riskScore": risk_score,
            "riskLevel": risk_level,
            "monitoringEnabled": True,
            "state": "Tamil Nadu",
            "district": "The Nilgiris",
            "lat": 11.2,
            "lng": 76.3,
        }
        return {
            "subjectId": "FR-2026-000042",
            "nearestForest": nearest,
            "distanceKm": distance,
            "relationship": "NEAR_FOREST",
            "forestRisk": {"name": nearest["forestName"], "riskScore": risk_score,
                           "riskLevel": risk_level, "monitoringEnabled": True},
            "correlationLevel": level,
            "correlationRule": "test correlation",
            "proximityRadiusKm": 25.0,
        }
    return {
        "subjectId": "FR-2026-000042",
        "nearestForest": None,
        "distanceKm": None,
        "relationship": "OUTSIDE_PROXIMITY",
        "forestRisk": None,
        "correlationLevel": "OUTSIDE_PROXIMITY",
        "correlationRule": "no forest within proximity",
        "proximityRadiusKm": 25.0,
    }


def make_incident_doc(report_id="FR-2026-000042", incident_id="inc-abc"):
    now = datetime(2026, 8, 31, 10, 5, tzinfo=timezone.utc)
    incident = FireIncident(
        incident_id=incident_id,
        fire_id=report_id,
        source_type="CITIZEN_REPORT",
        source_report_id=report_id,
        evidence_sources=["CITIZEN_REPORT", "NASA_FIRMS"],
        forest_id="F-102",
        forest_name="Mudumalai Tiger Reserve",
        latitude=11.1225,
        longitude=76.3445,
        distance_km=3.2,
        relationship="NEAR_FOREST",
        correlation_level="HIGH",
        forest_risk_level="high",
        forest_risk_score=0.87,
        status="DETECTED",
        priority="HIGH",
        timeline=[{"event": "incident_created", "at": now.isoformat()}],
        created_at=now,
        updated_at=now,
    )
    return incident.model_dump(by_alias=True)


def mock_incident_db(existing=None):
    db = MagicMock()
    incidents = MagicMock()
    incidents.find_one = AsyncMock(return_value=existing)
    incidents.insert_one = AsyncMock(return_value=MagicMock())
    db.fire_incidents = incidents
    return db


BASE_PATCHES = ["app.services.incident_service.get_database"]


class CitizenReportIntelligenceTest(unittest.TestCase):
    def test_correlate_point_registered(self):
        self.assertTrue(hasattr(FireCorrelationService, "correlate_point"))

    def test_evidence_rules(self):
        high_firms = CitizenReportIntelligenceService.evaluate_evidence(True, "none")
        self.assertEqual(high_firms["confidenceLevel"], CONFIDENCE_HIGH)
        self.assertIn("NASA_FIRMS", high_firms["sources"])
        self.assertEqual(high_firms["label"], "Operational Evidence Confidence")
        self.assertIn("not a calibrated fire probability", high_firms["disclaimer"])
        self.assertNotIn("%", high_firms["disclaimer"])

        high_ai = CitizenReportIntelligenceService.evaluate_evidence(False, "HIGH")
        self.assertEqual(high_ai["confidenceLevel"], CONFIDENCE_HIGH)

        medium = CitizenReportIntelligenceService.evaluate_evidence(False, "moderate")
        self.assertEqual(medium["confidenceLevel"], CONFIDENCE_MEDIUM)

        low = CitizenReportIntelligenceService.evaluate_evidence(False, None)
        self.assertEqual(low["confidenceLevel"], CONFIDENCE_LOW)
        self.assertEqual(low["sources"], ["CITIZEN_REPORT"])
        self.assertEqual(low["count"], 1)

        unknown = CitizenReportIntelligenceService.evaluate_evidence(
            False, None, intelligence_unavailable=True
        )
        self.assertEqual(unknown["confidenceLevel"], CONFIDENCE_UNKNOWN)

    def test_ai_from_forest_never_fabricated(self):
        self.assertEqual(CitizenReportIntelligenceService._ai_from_forest(None), (None, None))
        self.assertEqual(
            CitizenReportIntelligenceService._ai_from_forest({"riskLevel": "unknown"}), (None, None)
        )
        level, score = CitizenReportIntelligenceService._ai_from_forest(
            {"riskLevel": "HIGH", "riskScore": 0.87}
        )
        self.assertEqual(level, "high")
        self.assertEqual(score, 0.87)

    def test_report_transition_matrix(self):
        self.assertEqual(ALLOWED_REPORT_TRANSITIONS[REPORT_STATUS_NEW], {REPORT_STATUS_CORRELATED})
        self.assertEqual(
            ALLOWED_REPORT_TRANSITIONS[REPORT_STATUS_CORRELATED], {REPORT_STATUS_INCIDENT_CREATED}
        )


class CitizenReportIntelligenceAsyncTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._patcher = patch(
            "app.services.citizen_report_intelligence_service.find_corroborating_reports",
            AsyncMock(return_value={
                "corroboratingReports": [],
                "corroboratingCount": 0,
                "corroborationRadiusKm": 5.0,
                "corroborationTimeWindowMinutes": 30.0,
            }),
        )
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    async def test_missing_report_raises(self):
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=None)):
            with self.assertRaises(CitizenReportNotFoundError):
                await CitizenReportIntelligenceService.assess("FR-2026-999999")

    async def test_analysis_endpoint_404(self):
        async def _raise(*a, **k):
            raise CitizenReportNotFoundError("report FR-2026-999999 not found")

        with patch.object(
            CitizenReportIntelligenceService, "assess", new=AsyncMock(side_effect=_raise)
        ):
            with self.assertRaises(HTTPException) as ctx:
                await analyze_citizen_report("FR-2026-999999")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_intelligence_endpoint_404(self):
        async def _raise(*a, **k):
            raise CitizenReportNotFoundError("report FR-2026-999999 not found")

        with patch.object(
            CitizenReportIntelligenceService, "assess", new=AsyncMock(side_effect=_raise)
        ):
            with self.assertRaises(HTTPException) as ctx:
                await get_citizen_report_intelligence("FR-2026-999999")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_report_coordinates_are_used(self):
        """The assessment must pass the report's REAL GPS everywhere."""
        report = make_report(lat=11.125, lng=76.345)
        correlate = AsyncMock(return_value=correlation())
        fires = AsyncMock(return_value=[])
        resources = AsyncMock(return_value={"nearest": None})
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", correlate), \
             patch.object(FireService, "get_nearby_fires", fires), \
             patch.object(ResponseResourceService, "nearest", resources), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        correlate.assert_awaited_once_with(11.125, 76.345, subject_id=report.report_id)
        fires.assert_awaited_once()
        args = fires.await_args.args
        self.assertEqual(args[0], 11.125)  # positional latitude
        self.assertEqual(args[1], 76.345)  # positional longitude

    async def test_forest_correlation_high(self):
        report = make_report()
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point",
                          AsyncMock(return_value=correlation("HIGH", risk_level="high"))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertEqual(out["forestCorrelation"]["correlationLevel"], "HIGH")
        self.assertEqual(out["forestCorrelation"]["relationship"], "NEAR_FOREST")
        self.assertEqual(out["forestCorrelation"]["nearestForest"]["forestName"],
                         "Mudumalai Tiger Reserve")
        self.assertEqual(out["eligible"], True)

    async def test_no_forest_outside_proximity(self):
        """Phase 3: no nearby forest → OUTSIDE_PROXIMITY, nearestForest null."""
        report = make_report()
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point",
                          AsyncMock(return_value=correlation("OUTSIDE_PROXIMITY"))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertEqual(out["forestCorrelation"]["relationship"], "OUTSIDE_PROXIMITY")
        self.assertIsNone(out["forestCorrelation"].get("nearestForest"))
        self.assertEqual(out["eligible"], False)
        self.assertEqual(out["forestCorrelation"].get("nearestForest"), None)

    async def test_firms_evidence_absent_honest(self):
        report = make_report()
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation())), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertFalse(out["firmsEvidence"])
        self.assertEqual(out["firmsDetections"], [])
        self.assertEqual(out["firmsNote"], "No nearby NASA FIRMS detections available.")

    async def test_firms_evidence_present_preserves_values(self):
        report = make_report()
        detections = [
            make_detection("fd-1", 11.15, 76.32, confidence="80", satellite="N"),
            make_detection("fd-2", 11.16, 76.33, confidence="low", satellite="J"),
        ]
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation())), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=detections)), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertTrue(out["firmsEvidence"])
        self.assertEqual(len(out["firmsDetections"]), 2)
        self.assertEqual(out["firmsDetections"][0]["fireId"], "fd-1")
        self.assertEqual(out["firmsDetections"][0]["confidence"], "80")
        self.assertIsNone(out["firmsNote"])
        # Absence of satellite evidence should never read as "no fire exists".
        self.assertNotIn("no fire", (out["firmsNote"] or "").lower())

    async def test_ai_available(self):
        report = make_report()
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point",
                          AsyncMock(return_value=correlation("MEDIUM", risk_level="high", risk_score=0.75))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertTrue(out["aiEvidence"])
        self.assertEqual(out["aiRiskLevel"], "high")
        self.assertEqual(out["aiRiskScore"], 0.75)
        self.assertIsNone(out["aiNote"])

    async def test_ai_unavailable_honest(self):
        report = make_report()
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point",
                          AsyncMock(return_value=correlation("LOW", risk_level="unknown", risk_score=None))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertFalse(out["aiEvidence"])
        self.assertIsNone(out["aiRiskLevel"])
        self.assertIsNone(out["aiRiskScore"])
        self.assertEqual(out["aiNote"], "AI risk data unavailable.")

    async def test_read_intelligence_never_persists(self):
        report = make_report()
        update = AsyncMock()
        create = AsyncMock(return_value={"status": "created", "created": True,
                                         "incident": make_incident_doc()})
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation())), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(CitizenReportService, "update_report_status", update), \
             patch.object(IncidentService, "create_incident_from_citizen_report", create), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        update.assert_not_awaited()
        create.assert_not_awaited()
        self.assertEqual(out["status"], REPORT_STATUS_NEW)
        self.assertIsNone(out["incident"])

    async def test_promotion_creates_incident_and_links(self):
        report = make_report()
        db = mock_incident_db(existing=None)
        update = AsyncMock(
            side_effect=lambda report_id, status, incident_id=None: make_report(
                status=status, incident_id=incident_id
            )
        )
        with patch("app.services.incident_service.get_database", return_value=db), \
             patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation("HIGH"))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(CitizenReportService, "update_report_status", update):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=True)
        self.assertTrue(out["incident"])
        self.assertTrue(out["incidentId"])
        self.assertEqual(out["status"], REPORT_STATUS_INCIDENT_CREATED)
        db.fire_incidents.insert_one.assert_awaited_once()
        insert_payload = db.fire_incidents.insert_one.await_args.args[0]
        self.assertEqual(insert_payload["sourceType"], "CITIZEN_REPORT")
        self.assertEqual(insert_payload["sourceReportId"], report.report_id)
        self.assertEqual(insert_payload["fireId"], report.report_id)
        self.assertIn("CITIZEN_REPORT", insert_payload["evidenceSources"])

    async def test_promotion_idempotent_no_duplicates(self):
        """Repeated analysis of the same report must NOT create a 2nd incident."""
        report = make_report()
        existing = make_incident_doc(incident_id="inc-existing")
        db = mock_incident_db(existing=None)
        update = AsyncMock(
            side_effect=lambda report_id, status, incident_id=None: make_report(
                status=status, incident_id=incident_id
            )
        )

        searches = {"n": 0}

        async def find_one(*a, **k):
            searches["n"] += 1
            if searches["n"] == 1:
                return None
            return existing

        db.fire_incidents.find_one.side_effect = find_one
        with patch("app.services.incident_service.get_database", return_value=db), \
             patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation("HIGH"))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(CitizenReportService, "update_report_status", update):
            out1 = await CitizenReportIntelligenceService.assess(report.report_id, persist=True)

        searches["n"] = 1  # next find_one returns existing
        with patch("app.services.incident_service.get_database", return_value=db), \
             patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation("HIGH"))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(CitizenReportService, "update_report_status", update):
            out2 = await CitizenReportIntelligenceService.assess(report.report_id, persist=True)

        self.assertTrue(out1["incident"])
        self.assertEqual(db.fire_incidents.insert_one.await_count, 1)
        # The repeated analysis reused the existing incident (same id) and did
        # not insert a second document.
        self.assertEqual(out2["incident"]["incidentId"], "inc-existing")
        self.assertEqual(db.fire_incidents.insert_one.await_count, 1)

    async def test_existing_incident_reuse_read_path(self):
        """GET intelligence reuses an already-promoted incident (idempotent read)."""
        report = make_report(status=REPORT_STATUS_INCIDENT_CREATED, incident_id="inc-existing")
        existing = make_incident_doc(incident_id="inc-existing")
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation())), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=FireIncident.model_validate(existing))):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertEqual(out["incident"]["incidentId"], "inc-existing")
        self.assertEqual(out["incidentId"], "inc-existing")

    async def test_not_eligible_keeps_correlated(self):
        report = make_report()
        update = AsyncMock(
            side_effect=lambda report_id, status, incident_id=None: make_report(
                status=status, incident_id=incident_id
            )
        )
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation("OUTSIDE_PROXIMITY"))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(CitizenReportService, "update_report_status", update):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=True)
        self.assertFalse(out["eligible"])
        self.assertIsNone(out["incident"])
        self.assertEqual(out["status"], REPORT_STATUS_CORRELATED)
        update.assert_awaited_once_with(report.report_id, REPORT_STATUS_CORRELATED)

    async def test_low_correlation_not_eligible_and_keeps_correlated(self):
        report = make_report()
        update = AsyncMock(
            side_effect=lambda report_id, status, incident_id=None: make_report(
                status=status, incident_id=incident_id
            )
        )
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation("LOW"))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(CitizenReportService, "update_report_status", update):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=True)
        self.assertFalse(out["eligible"])
        self.assertIsNone(out["incident"])
        self.assertEqual(out["status"], REPORT_STATUS_CORRELATED)

    async def test_evidence_high_citizen_firms(self):
        report = make_report()
        detections = [make_detection()]
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation("MEDIUM"))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=detections)), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertEqual(out["evidence"]["confidenceLevel"], CONFIDENCE_HIGH)
        self.assertIn("NASA_FIRMS", out["evidence"]["sources"])

    async def test_evidence_low_citizen_only(self):
        """LOW confidence: citizen report without an elevated corroborating signal.

        The AI source may still be listed when a weak (low) stored risk exists —
        the source is real — but no elevated signal pushes confidence above LOW.
        """
        report = make_report()
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation("MEDIUM", risk_level="low", risk_score=0.1))), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertEqual(out["evidence"]["confidenceLevel"], CONFIDENCE_LOW)
        self.assertEqual(out["evidence"]["sources"], ["CITIZEN_REPORT", "AI_FOREST_RISK"])
        self.assertEqual(out["evidence"]["count"], 2)

    async def test_evidence_unknown_on_intelligence_failure(self):
        report = make_report()
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point",
                          AsyncMock(side_effect=RuntimeError("geo unavailable"))), \
             patch.object(FireService, "get_nearby_fires",
                          AsyncMock(side_effect=RuntimeError("firms unavailable"))), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertEqual(out["evidence"]["confidenceLevel"], CONFIDENCE_UNKNOWN)
        self.assertIsNone(out["forestCorrelation"])
        self.assertFalse(out["firmsEvidence"])

    async def test_timeline_ordering_and_real_timestamps(self):
        report = make_report()
        detections = [make_detection()]
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation())), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=detections)), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        events = [e["event"] for e in out["timeline"]]
        self.assertEqual(events[0], "citizen_report_received")
        self.assertIn("forest_correlation_completed", events)
        self.assertIn("satellite_evidence_checked", events)
        self.assertIn("ai_risk_checked", events)
        self.assertIn("evidence_assessed", events)
        self.assertEqual(events[-1], "resources_evaluated")
        # Real timestamps: first event equals the stored reportedAt; all parseable.
        self.assertEqual(out["timeline"][0]["at"], "2026-08-31T10:00:00+00:00")
        for event in out["timeline"]:
            datetime.fromisoformat(event["at"])

    async def test_resources_empty_honest_note(self):
        report = make_report()
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation())), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest",
                          AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertIsNone(out["resources"]["fireStation"])
        self.assertIsNone(out["resources"]["forestOffice"])
        self.assertIsNone(out["resources"]["policeStation"])
        self.assertEqual(out["resources"]["note"], "No verified response resources available.")

    async def test_resources_present_per_type(self):
        report = make_report()

        def nearest_by_type(latitude=None, longitude=None, resource_type=None, **kwargs):
            names = {"FIRE_STATION": "Fire Station A", "FOREST_OFFICE": "Forest Office B",
                     "POLICE_STATION": "Police Station C"}
            return {"nearest": {"resourceId": f"r-{resource_type}",
                                "name": names.get(resource_type), "resourceType": resource_type,
                                "latitude": 11.1, "longitude": 76.3, "distanceKm": 4.5}}

        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation())), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", new=AsyncMock(side_effect=nearest_by_type)), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertEqual(out["resources"]["fireStation"]["name"], "Fire Station A")
        self.assertEqual(out["resources"]["forestOffice"]["name"], "Forest Office B")
        self.assertEqual(out["resources"]["policeStation"]["name"], "Police Station C")
        self.assertIsNone(out["resources"]["note"])
        self.assertEqual(out["resources"]["proximityRadiusKm"], 25.0)

    async def test_citizen_photo_evidence_flags(self):
        report = make_report(image_url="/citizen/reports/FR-2026-000042/image")
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation())), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        self.assertTrue(out["citizenEvidence"]["imageAvailable"])
        self.assertIsNone(out["incident"])

    async def test_evidence_label_not_probability(self):
        report = make_report()
        with patch.object(CitizenReportService, "get_report", AsyncMock(return_value=report)), \
             patch.object(FireCorrelationService, "correlate_point", AsyncMock(return_value=correlation())), \
             patch.object(FireService, "get_nearby_fires", AsyncMock(return_value=[make_detection()])), \
             patch.object(ResponseResourceService, "nearest", AsyncMock(return_value={"nearest": None})), \
             patch.object(IncidentService, "get_incident_by_fire", AsyncMock(return_value=None)):
            out = await CitizenReportIntelligenceService.assess(report.report_id, persist=False)
        json_out = str(out).lower()
        # The assessment is labeled as operational evidence, never presented as
        # a calibrated numeric fire probability.
        self.assertEqual(out["evidence"]["label"], "Operational Evidence Confidence")
        self.assertIn("not a calibrated fire probability", out["evidence"]["disclaimer"])
        self.assertNotIn("%", json_out)


class ReportStatusTransitionAsyncTest(unittest.IsolatedAsyncioTestCase):
    # Transition tests call the REAL CitizenReportService.update_report_status
    # against a mocked database read-back.
    async def _status_db(self, report, updated):
        db = MagicMock()
        reports = MagicMock()
        reports.update_one = AsyncMock()
        reports.find_one = AsyncMock(side_effect=[report.model_dump(by_alias=True),
                                                  updated.model_dump(by_alias=True)])
        db.citizen_fire_reports = reports
        return db

    async def test_documented_flow_unique_to_server(self):
        self.assertEqual(
            ALLOWED_REPORT_TRANSITIONS[REPORT_STATUS_NEW], {REPORT_STATUS_CORRELATED}
        )

    async def test_invalid_status_rejected(self):
        report = make_report()
        db = MagicMock()
        db.citizen_fire_reports.find_one = AsyncMock(
            return_value=report.model_dump(by_alias=True)
        )
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            with self.assertRaises(InvalidReportStatusError):
                await CitizenReportService.update_report_status(report.report_id, "BOGUS")

    async def test_incident_created_cannot_be_set_by_client_from_new(self):
        """NEW → INCIDENT_CREATED directly is not an allowed transition."""
        report = make_report(status=REPORT_STATUS_NEW, incident_id=None)
        db = MagicMock()
        db.citizen_fire_reports.find_one = AsyncMock(
            return_value=report.model_dump(by_alias=True)
        )
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            with self.assertRaises(InvalidReportTransitionError):
                await CitizenReportService.update_report_status(
                    report.report_id, REPORT_STATUS_INCIDENT_CREATED, incident_id="inc-x"
                )

    async def test_new_to_correlated_valid(self):
        report = make_report(status=REPORT_STATUS_NEW)
        updated = make_report(status=REPORT_STATUS_CORRELATED)
        db = await self._status_db(report, updated)
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            result = await CitizenReportService.update_report_status(
                report.report_id, REPORT_STATUS_CORRELATED
            )
        self.assertEqual(result.status, REPORT_STATUS_CORRELATED)

    async def test_correlated_to_incident_created_links_incident(self):
        report = make_report(status=REPORT_STATUS_CORRELATED)
        updated = make_report(status=REPORT_STATUS_INCIDENT_CREATED, incident_id="inc-1")
        db = await self._status_db(report, updated)
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            result = await CitizenReportService.update_report_status(
                report.report_id, REPORT_STATUS_INCIDENT_CREATED, incident_id="inc-1"
            )
        self.assertEqual(result.status, REPORT_STATUS_INCIDENT_CREATED)
        db.citizen_fire_reports.update_one.assert_awaited_once()
        payload = db.citizen_fire_reports.update_one.await_args.args[1]["$set"]
        self.assertEqual(payload["incidentId"], "inc-1")


if __name__ == "__main__":
    unittest.main()