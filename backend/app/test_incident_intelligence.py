"""Phase 11 — End-to-end incident workflow orchestration tests.

Unit tests only. Every external boundary is mocked (NASA FIRMS retrieval,
MongoDB, SMS provider, dispatch simulator, blockchain ledger). No network
calls, real SMS, real emergency services, or live blockchain transactions.

The real phase services under test (confirmation-policy-v1, spread, geofence
policy, road-risk policy) run their actual code paths so their vocabularies
and gating are genuinely exercised inside the orchestrator.
"""
import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app import config
from app.models.dispatch import DispatchInput, DispatchResponse
from app.models.fire_confirmation import FireConfirmationInput
from app.models.fire_detection import FireDetection
from app.models.fire_incident import FireIncident
from app.models.citizen_fire_report import CitizenFireReport
from app.models.road_risk import RoadRiskInput
from app.models.sms_notification import SmsNotifyResponse
from app.models.user import ROLE_RESIDENT, DemoUser
from app.services import incident_intelligence_service as iis
from app.services.blockchain_service import BlockchainService
from app.services.citizen_report_service import CitizenReportService
from app.services.confirmation_service import confirm_fire
from app.services.dispatch_service import DispatchService
from app.services.fire_correlation_service import FireCorrelationService
from app.services.fire_service import FireService
from app.services.firms_service import FIRMSConfigError, FIRMSService, FIRMSTransportError
from app.services.geofencing_service import DemoUserService
from app.services.incident_service import IncidentService
from app.services.sms_service import SmsNotificationService

NOW = datetime.now(timezone.utc)
FIRE_LAT = 11.51
FIRE_LNG = 78.52


def run(coro):
    return asyncio.run(coro)


def make_fire(fire_id="fire-1") -> FireDetection:
    return FireDetection(
        fire_id=fire_id,
        latitude=FIRE_LAT,
        longitude=FIRE_LNG,
        detected_at=NOW - timedelta(hours=1),
        created_at=NOW - timedelta(hours=1),
        satellite="N",
        instrument="VIIRS",
        confidence="high",
        source="NASA_FIRMS",
        source_id="src-1",
    )


def make_incident(incident_id="inc-1", fire_id="fire-1") -> FireIncident:
    return FireIncident(
        incident_id=incident_id,
        fire_id=fire_id,
        latitude=FIRE_LAT,
        longitude=FIRE_LNG,
        status="DETECTED",
        priority="HIGH",
        created_at=NOW - timedelta(minutes=30),
        updated_at=NOW - timedelta(minutes=30),
    )


def make_report(report_id="report-1") -> CitizenFireReport:
    return CitizenFireReport(
        report_id=report_id,
        title="Smoke near Nilgiris",
        description="Visible smoke column.",
        latitude=FIRE_LAT,
        longitude=FIRE_LNG,
        reported_at=NOW - timedelta(minutes=45),
        created_at=NOW - timedelta(minutes=45),
        updated_at=NOW - timedelta(minutes=45),
    )


def firma_observation(fire: FireDetection = None) -> dict:
    fire = fire or make_fire()
    obs = fire.model_dump(by_alias=True, mode="json")
    obs["product"] = "VIIRS_SNPP_NRT"
    obs["detectionAgeHours"] = 1.0
    return obs


def firms_ok(observations=None) -> dict:
    observations = observations if observations is not None else [firma_observation()]
    return {
        "status": "ok",
        "provider": "NASA_FIRMS",
        "source": "VIIRS_SNPP_NRT",
        "product": "VIIRS_SNPP_NRT",
        "area": None,
        "query": {"lat": FIRE_LAT, "lng": FIRE_LNG, "radiusKm": 25.0, "days": 1},
        "capability": {"enabled": True},
        "retrievedAt": NOW.isoformat(),
        "timeWindow": {"start": (NOW - timedelta(days=1)).isoformat(), "end": NOW.isoformat()},
        "maxAgeHours": 10.0,
        "received": len(observations),
        "valid": len(observations),
        "rejected": 0,
        "staleOmitted": 0,
        "spatiallyFilteredOut": 0,
        "count": len(observations),
        "observations": observations,
        "notice": "NOT official ground truth.",
    }


def demo_users() -> list:
    return [
        DemoUser(
            id="u1",
            name="Alice",
            phone="919000000001",
            latitude=FIRE_LAT,
            longitude=FIRE_LNG,
            consent_sms=True,
            role=ROLE_RESIDENT,
            created_at=NOW - timedelta(days=5),
            updated_at=NOW - timedelta(days=1),
        ),
        DemoUser(
            id="u2",
            name="Bob",
            phone="919000000002",
            latitude=FIRE_LAT + 4.0,
            longitude=FIRE_LNG + 4.0,
            consent_sms=True,
            role=ROLE_RESIDENT,
            created_at=NOW - timedelta(days=5),
            updated_at=NOW - timedelta(days=1),
        ),
        DemoUser(
            id="u3",
            name="Carol",
            phone="919000000003",
            latitude=FIRE_LAT - 3.0,
            longitude=FIRE_LNG - 3.0,
            consent_sms=False,
            role=ROLE_RESIDENT,
            created_at=NOW - timedelta(days=5),
            updated_at=NOW - timedelta(days=1),
        ),
    ]


def dispatch_response(incident_id="inc-1", fire_id="fire-1") -> DispatchResponse:
    return DispatchResponse(
        status="DISPATCH_RECOMMENDED",
        dispatch_id="disp-1",
        incident_id=incident_id,
        fire_id=fire_id,
        confirmation_verdict="CONFIRMED",
        priority="HIGH",
        dispatch_status="DISPATCH_RECOMMENDED",
        recommended_resource={
            "resourceId": "res-1",
            "resourceType": "fire-truck",
            "distanceKm": 42.0,
        },
        distance_km=42.0,
        reason="current evidence; high priority",
        reason_code="DISPATCH_RECOMMENDED",
        response_resource_summary={"fire-truck": 1},
        assignment_simulated=True,
        human_review_required=True,
        auto_assign_requested=False,
    )


def sms_response(incident_id="inc-1", fire_id="fire-1") -> SmsNotifyResponse:
    return SmsNotifyResponse(
        status="OK",
        incident_id=incident_id,
        fire_id=fire_id,
        enabled=False,
        dry_run=True,
        provider="dryrun-simulator",
        eligibility_status="FRESH_NEAR",
        total_evaluated=3,
        eligible_recipients=1,
        sent_count=1,
        skipped_count=0,
        failed_count=0,
        duplicate_count=0,
        disabled_count=1,
        notifications=[
            {"userId": "u1", "status": "dry_run", "maskedPhone": "9190****0001"}
        ],
    )


def blockchain_verify_ok() -> dict:
    return {"valid": True, "blocksChecked": 3, "invalidBlock": None, "reason": None}


class FakeMongo:
    def __init__(self, existing_blockchain_marker=False):
        self._marker_found = existing_blockchain_marker
        self.stored_runs = []
        self.blockchain_records = SimpleNamespace()
        self.blockchain_records.find_one = AsyncMock(
            return_value={"event_type": "INCIDENT_WORKFLOW:run-1"} if existing_blockchain_marker else None
        )
        self.blockchain_records.insert_one = AsyncMock()
        self.incident_workflow_runs = SimpleNamespace()
        self.incident_workflow_runs.insert_one = AsyncMock(
            side_effect=self._store_run
        )
        self.incident_workflow_runs.find_one = AsyncMock(
            side_effect=self._find_run
        )

    def _store_run(self, doc):
        self.stored_runs.append(doc)

    def _find_run(self, query, *args, **kwargs):
        run_id = query.get("runId") if isinstance(query, dict) else None
        for doc in self.stored_runs:
            if doc.get("runId") == run_id:
                return doc
        return None


def base_patches():
    """Common mocks for an unobstructed run: external boundaries mocked,
    real phase policies exercised."""
    patches = [
        patch.object(FIRMSService, "fetch_live_observations", new=AsyncMock(return_value=firms_ok())),
        patch.object(DemoUserService, "list_users", new=AsyncMock(return_value=demo_users())),
        patch.object(DispatchService, "create_dispatch", new=AsyncMock(return_value=dispatch_response())),
        patch.object(SmsNotificationService, "notify", new=AsyncMock(return_value=sms_response())),
        patch.object(BlockchainService, "verify_chain", new=AsyncMock(return_value=blockchain_verify_ok())),
    ]
    return patches


class IncidentIntelligenceReferenceTests(unittest.TestCase):
    def setUp(self):
        self.fire = make_fire()
        self.incident = make_incident()
        self.fake = FakeMongo()

    def test_reference_kind_must_be_valid(self):
        with self.assertRaises(LookupError):
            run(iis.IncidentIntelligenceService.resolve_reference("zone", "z-1"))

    def test_resolve_missing_fire_raises(self):
        with patch.object(FireService, "get_fire_by_id", new=AsyncMock(return_value=None)):
            with self.assertRaises(LookupError):
                run(iis.IncidentIntelligenceService.resolve_reference("fire", "missing"))

    def test_resolve_fire_with_incident(self):
        with patch.object(FireService, "get_fire_by_id", new=AsyncMock(return_value=self.fire)):
            with patch.object(
                IncidentService, "get_incident_by_fire", new=AsyncMock(return_value=self.incident)
            ):
                resolved = run(iis.IncidentIntelligenceService.resolve_reference("fire", "fire-1"))
        self.assertEqual(resolved["kind"], "fire")
        self.assertEqual(resolved["context"]["incidentId"], "inc-1")

    def test_resolve_report_without_incident(self):
        report = make_report()
        with patch.object(CitizenReportService, "get_report", new=AsyncMock(return_value=report)):
            resolved = run(
                iis.IncidentIntelligenceService.resolve_reference("citizen_report", "report-1")
            )
        self.assertEqual(resolved["context"]["incidentId"], None)
        self.assertEqual(resolved["context"]["fireId"], None)


class IncidentIntelligenceWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.fire = make_fire()
        self.incident = make_incident()
        self.report = make_report()
        self.fake = FakeMongo()
        self.static = [
            patch.object(FireService, "get_fire_by_id", new=AsyncMock(return_value=self.fire)),
            patch.object(
                IncidentService, "get_incident_by_fire", new=AsyncMock(return_value=self.incident)
            ),
            patch.object(
                IncidentService, "get_incident", new=AsyncMock(return_value=self.incident)
            ),
            patch.object(
                iis, "get_database", return_value=self.fake
            ),
        ]
        for patch_ in self.static:
            patch_.start()
            self.addCleanup(patch_.stop)

    def _run(self, kind="fire", reference_id="fire-1", options=None, **overrides):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        if kind == "citizen_report":
            for p in [
                patch.object(CitizenReportService, "get_report", new=AsyncMock(return_value=self.report)),
            ]:
                p.start()
                self.addCleanup(p.stop)
        return run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind=kind, reference_id=reference_id, options=options or {}
            )
        )

    # ------------------------------------------------ core success paths
    def test_fire_reference_full_success(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["workflowVersion"], "incident-workflow-v1")
        self.assertEqual(result["reference"]["kind"], "fire")
        self.assertEqual(result["incident"]["status"], "ok")
        self.assertEqual(result["satelliteEvidence"]["status"], "ok")
        self.assertEqual(result["confirmation"]["status"], "ok")
        self.assertEqual(result["spread"]["status"], "ok")
        self.assertEqual(result["geofence"]["status"], "ok")
        self.assertEqual(result["sms"]["status"], "not_run")
        self.assertEqual(result["responder"]["status"], "ok")
        self.assertEqual(result["roadRisk"]["status"], "ok")
        self.assertEqual(result["blockchain"]["status"], "ok")

    def test_citizen_report_reference(self):
        for p in [
            patch.object(CitizenReportService, "get_report", new=AsyncMock(return_value=self.report)),
        ]:
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="citizen_report", reference_id="report-1"
            )
        )
        self.assertEqual(result["reference"]["kind"], "citizen_report")
        self.assertEqual(result["incident"]["status"], "unavailable")
        self.assertEqual(result["imageEvidence"]["status"], "unavailable")
        self.assertEqual(result["confirmation"]["status"], "ok")

    def test_incident_reference(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="incident", reference_id="inc-1"
            )
        )
        self.assertEqual(result["reference"]["kind"], "incident")
        self.assertEqual(result["incident"]["status"], "ok")
        self.assertEqual(result["incident"]["result"]["incidentId"], "inc-1")
        self.assertEqual(result["responder"]["status"], "ok")

    def test_confirmation_policy_v1_is_preserved(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        verdict = result["confirmation"]["result"]["verdict"]
        vocabulary = {
            "CONFIRMED", "PROBABLE", "NEEDS_CONFIRMATION", "FUTURE_RISK",
            "NO_CURRENT_FIRE_EVIDENCE", "UNAVAILABLE",
        }
        self.assertIn(verdict, vocabulary)
        self.assertNotIn("score", result["confirmation"]["result"])
        self.assertNotIn("fusedScore", result["confirmation"]["result"])
        self.assertEqual(result["confirmation"]["result"]["policyVersion"], "confirmation-policy-v1")

    # ---------------------------------------------------- honest degradation
    def test_cnn_unavailable_never_no_fire(self):
        report = make_report()  # image_filename None
        for p in [
            patch.object(CitizenReportService, "get_report", new=AsyncMock(return_value=report)),
        ]:
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="citizen_report", reference_id="report-1"
            )
        )
        self.assertEqual(result["imageEvidence"]["status"], "unavailable")
        self.assertIsNone(result["imageEvidence"]["result"])
        self.assertIn("no citizen image", result["imageEvidence"]["error"])

    def test_cnn_ok_via_report_image(self):
        report = make_report()
        report.image_filename = "photo.jpg"
        for p in [
            patch.object(CitizenReportService, "get_report", new=AsyncMock(return_value=report)),
            patch.object(
                iis, "_classify_report_image",
                return_value={"status": "FIRE", "confidence": 0.97, "isFire": True,
                              "model": "fire-cnn-v1", "explanation": "Fire detected."},
            ),
        ]:
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="citizen_report", reference_id="report-1"
            )
        )
        self.assertEqual(result["imageEvidence"]["status"], "ok")
        self.assertEqual(result["imageEvidence"]["result"]["status"], "FIRE")

    def test_firms_unavailable_other_results_survive(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        with patch.object(
            FIRMSService, "fetch_live_observations",
            new=AsyncMock(side_effect=FIRMSTransportError("upstream broken")),
        ):
            result = run(
                iis.IncidentIntelligenceService.run_workflow(
                    reference_kind="fire", reference_id="fire-1"
                )
            )
        self.assertEqual(result["satelliteEvidence"]["status"], "unavailable")
        self.assertEqual(result["confirmation"]["status"], "ok")
        self.assertEqual(result["spread"]["status"], "ok")
        self.assertEqual(result["roadRisk"]["status"], "ok")

    def test_firms_empty_still_runs_confirmation(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        with patch.object(
            FIRMSService, "fetch_live_observations",
            new=AsyncMock(return_value=firms_ok(observations=[])),
        ):
            result = run(
                iis.IncidentIntelligenceService.run_workflow(
                    reference_kind="fire", reference_id="fire-1"
                )
            )
        self.assertEqual(result["satelliteEvidence"]["status"], "ok")
        self.assertEqual(result["satelliteEvidence"]["result"]["count"], 0)
        self.assertEqual(result["confirmation"]["status"], "ok")

    def test_firms_config_off_is_unavailable(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        with patch.object(
            FIRMSService, "fetch_live_observations",
            new=AsyncMock(side_effect=FIRMSConfigError("FIRMS_ENABLED is off")),
        ):
            result = run(
                iis.IncidentIntelligenceService.run_workflow(
                    reference_kind="fire", reference_id="fire-1"
                )
            )
        self.assertEqual(result["satelliteEvidence"]["status"], "unavailable")

    def test_bilstm_unavailable_without_temporal_input(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        self.assertEqual(result["futureRisk"]["status"], "unavailable")
        self.assertIn("temporal sequence", result["futureRisk"]["error"])

    def test_bilstm_ok_with_real_temporal_input(self):
        sequence = [
            {"date": (NOW - timedelta(days=i)).isoformat(), "temp": 30, "humidity": 40}
            for i in range(7)
        ]
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        bilstm_payload = {
            "status": "OK", "probability": 0.8, "risk_level": "HIGH",
            "predicted_class": "fire", "model": "bilstm-fire-v1", "prediction_horizon": 1,
            "explanation": "Next-day risk elevated.",
        }
        with patch.object(iis, "predict_sequence", return_value=bilstm_payload):
            result = run(
                iis.IncidentIntelligenceService.run_workflow(
                    reference_kind="fire", reference_id="fire-1",
                    options={"temporalSequence": sequence},
                )
            )
        self.assertEqual(result["futureRisk"]["status"], "ok")
        self.assertEqual(result["futureRisk"]["result"]["riskLevel"], "HIGH")

    def test_bilstm_model_unavailable_is_honest(self):
        sequence = [{"date": NOW.isoformat(), "temp": 30, "humidity": 40}]
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        with patch.object(
            iis, "predict_sequence",
            return_value={"status": "UNAVAILABLE", "explanation": "model deps missing"},
        ):
            result = run(
                iis.IncidentIntelligenceService.run_workflow(
                    reference_kind="fire", reference_id="fire-1",
                    options={"temporalSequence": sequence},
                )
            )
        self.assertEqual(result["futureRisk"]["status"], "unavailable")

    # ------------------------------------------------------ spread + beacon
    def test_spread_estimates_danger_zone_with_disclaimer(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        spread = result["spread"]["result"]
        self.assertEqual(spread["dangerZoneDisclaimer"], "ESTIMATED DANGER ZONE — NOT an official evacuation boundary.")
        self.assertIsNotNone(spread.get("dangerZonePolygon"))

    def test_geofence_counts_once_no_raw_phones(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        payload = result["geofence"]["result"]
        self.assertIsInstance(payload.get("eligibleForAlert"), int)
        self.assertGreaterEqual(payload["eligibleForAlert"], 0)
        self.assertNotIn("919000000001", str(payload))
        self.assertNotIn("919000000002", str(payload))

    def test_sms_not_run_by_default(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        self.assertEqual(result["sms"]["status"], "not_run")
        self.assertIn("requestSms", result["sms"]["error"])
        SmsNotificationService.notify.assert_not_awaited()

    def test_sms_explicit_request_stays_dry_run(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1",
                options={"requestSms": True},
            )
        )
        self.assertEqual(result["sms"]["status"], "ok")
        self.assertTrue(result["sms"]["result"]["dryRun"])
        SmsNotificationService.notify.assert_awaited_once()

    def test_responder_is_simulated_dispatch(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        self.assertEqual(result["responder"]["status"], "ok")
        self.assertEqual(result["responder"]["result"]["status"], "DISPATCH_RECOMMENDED")
        self.assertIn("SIMULATED", result["responder"]["result"]["displayNotice"])

    def test_responder_blocked_for_unreferenced_report(self):
        report = make_report()  # no incident/fire
        for p in [
            patch.object(CitizenReportService, "get_report", new=AsyncMock(return_value=report)),
        ]:
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="citizen_report", reference_id="report-1"
            )
        )
        self.assertEqual(result["responder"]["status"], "not_run")

    def test_road_risk_no_road_data_honest(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        self.assertEqual(result["roadRisk"]["status"], "ok")
        self.assertIn(result["roadRisk"]["result"]["status"], {
            "ROAD_AT_RISK", "CLOSURE_RECOMMENDED", "MONITOR",
            "NO_CURRENT_ROAD_RISK", "NO_RECOMMENDATION", "NO_ROAD_DATA",
        })

    def test_road_risk_demo_data_explicitly_requested(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1",
                options={"roadDataReference": "demo"},
            )
        )
        self.assertEqual(result["roadRisk"]["status"], "ok")
        import json
        self.assertIn("DEMONSTRATION", json.dumps(result["roadRisk"]))

    # ---------------------------------------------------------- blockchain
    def test_blockchain_unavailable_other_results_survive(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        with patch.object(
            BlockchainService, "verify_chain",
            new=AsyncMock(side_effect=RuntimeError("ledger offline")),
        ):
            result = run(
                iis.IncidentIntelligenceService.run_workflow(
                    reference_kind="fire", reference_id="fire-1"
                )
            )
        self.assertEqual(result["blockchain"]["status"], "error")
        self.assertEqual(result["confirmation"]["status"], "ok")
        self.assertEqual(result["spread"]["status"], "ok")

    def test_blockchain_never_decides_fire_existence(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        self.assertTrue(result["blockchain"]["result"]["verification"]["valid"])
        self.assertNotEqual(result["confirmation"]["result"]["verdict"], "UNAVAILABLE")
        # The marker note must be explicit about the blockchain role.
        note = result["blockchain"]["result"]["rareNote"]
        self.assertIn("never determines", note)

    def test_blockchain_append_recorded_once_with_dedup(self):
        from app.models.blockchain_record import BlockchainRecord

        record = BlockchainRecord(
            id="block-1",
            timestamp=NOW.isoformat(),
            action="INCIDENT_WORKFLOW",
            status="PENDING",
            event_type="INCIDENT_WORKFLOW:run-1",
            zone_name="fire:fire-1",
            index=1,
            previous_hash="0" * 64,
            current_hash="1" * 64,
        )
        fake = self.fake
        for p in [
            patch.object(BlockchainService, "verify_chain", new=AsyncMock(return_value=blockchain_verify_ok())),
            patch.object(BlockchainService, "append_block", new=AsyncMock(return_value=record)),
            patch.object(DemoUserService, "list_users", new=AsyncMock(return_value=demo_users())),
            patch.object(DispatchService, "create_dispatch", new=AsyncMock(return_value=dispatch_response())),
        ]:
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1",
                options={"recordBlockchain": True},
            )
        )
        self.assertTrue(result["blockchain"]["result"]["recorded"])
        self.assertFalse(result["blockchain"]["result"]["duplicate"])
        fake.blockchain_records.find_one.assert_awaited()
        BlockchainService.append_block.assert_awaited_once()

    def test_persist_run_and_retrieve(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        self.fake.incident_workflow_runs.insert_one.assert_awaited_once()
        fetched = run(iis.IncidentIntelligenceService.get_run(result["runId"]))
        self.assertEqual(fetched["runId"], result["runId"])
        self.assertEqual(fetched["workflowVersion"], "incident-workflow-v1")

    # ------------------------------------------------- partial failure, honesty
    def test_multiple_failures_isolated_partial_success(self):
        report = make_report()
        for p in [
            patch.object(CitizenReportService, "get_report", new=AsyncMock(return_value=report)),
            patch.object(DemoUserService, "list_users", new=AsyncMock(return_value=demo_users())),
            patch.object(DispatchService, "create_dispatch", new=AsyncMock(return_value=dispatch_response())),
            patch.object(BlockchainService, "verify_chain", new=AsyncMock(side_effect=RuntimeError("ledger offline"))),
            patch.object(FIRMSService, "fetch_live_observations", new=AsyncMock(side_effect=FIRMSTransportError("down"))),
        ]:
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="citizen_report", reference_id="report-1"
            )
        )
        self.assertEqual(result["satelliteEvidence"]["status"], "unavailable")
        self.assertEqual(result["imageEvidence"]["status"], "unavailable")
        self.assertEqual(result["blockchain"]["status"], "error")
        self.assertEqual(result["confirmation"]["status"], "ok")
        self.assertEqual(result["spread"]["status"], "ok")
        self.assertEqual(result["roadRisk"]["status"], "ok")
        self.assertTrue(result["warnings"])

    def test_timeline_is_ordered_and_no_fabricated_timestamps(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        events = result["timeline"]
        sequences = [e["sequence"] for e in events]
        self.assertEqual(sequences, list(range(1, len(events) + 1)))
        # `at` must be real, parseable, non-decreasing server record times.
        previous = None
        for event in events:
            at = datetime.fromisoformat(event["at"])
            self.assertIsNotNone(at)
            if previous is not None:
                self.assertGreaterEqual(at, previous)
            previous = at
            self.assertIn(event["event"], {
                "incident_reference_resolved", "image_evidence_checked",
                "satellite_evidence_checked", "temporal_risk_checked",
                "confirmation_completed", "spread_estimated", "geofence_evaluated",
                "sms_evaluated", "responder_evaluated", "road_risk_evaluated",
                "blockchain_evidence_verified", "workflow_completed",
            })
        self.assertEqual(events[-1]["event"], "workflow_completed")

    def test_no_raw_phone_leakage_anywhere(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1",
                options={"requestSms": True},
            )
        )
        import json
        dumped = json.dumps(result)
        for raw in ("919000000001", "919000000002", "919000000003"):
            self.assertNotIn(raw, dumped)

    def test_no_real_emergency_service_claim(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        self.assertTrue(result["responder"]["result"]["assignmentSimulated"])
        self.assertIn("SIMULATED", result["responder"]["result"]["displayNotice"])

    def test_no_automatic_road_closure(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        road_status = result["roadRisk"]["result"]["status"]
        self.assertNotEqual(road_status, "ROAD_CLOSED")
        self.assertIn(road_status, {
            "ROAD_AT_RISK", "CLOSURE_RECOMMENDED", "MONITOR",
            "NO_CURRENT_ROAD_RISK", "NO_RECOMMENDATION", "NO_ROAD_DATA",
        })

    def test_sms_not_auto_sent_on_repeat_runs(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        for _ in range(2):
            result = run(
                iis.IncidentIntelligenceService.run_workflow(
                    reference_kind="fire", reference_id="fire-1"
                )
            )
            self.assertEqual(result["sms"]["status"], "not_run")
        SmsNotificationService.notify.assert_not_awaited()

    def test_promote_incident_is_explicit_and_idempotent(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        promote_mock = AsyncMock(
            return_value={
                "status": "existing", "created": False, "incident": None,
                "reason": "incident already exists for fire-1",
            }
        )
        with patch.object(IncidentService, "create_incident_from_fire", new=promote_mock):
            result = run(
                iis.IncidentIntelligenceService.run_workflow(
                    reference_kind="fire", reference_id="fire-1",
                    options={"promoteIncident": True},
                )
            )
            promote_mock.assert_awaited_once()
        self.assertTrue(any("incident promotion not performed" in w for w in result["warnings"]))

    def test_promotion_not_auto_created(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        result = run(
            iis.IncidentIntelligenceService.run_workflow(
                reference_kind="fire", reference_id="fire-1"
            )
        )
        self.assertEqual(result["incident"]["status"], "ok")
        self.assertEqual(result["incident"]["result"]["incidentId"], "inc-1")
        # Workflow must never silently create a new incident just for running.
        self.assertEqual(result["warnings"], [])

    def test_error_in_spread_degrades_geofence_road_risk(self):
        for p in base_patches():
            p.start()
            self.addCleanup(p.stop)
        with patch.object(iis, "predict_spread", side_effect=RuntimeError("crash")):
            result = run(
                iis.IncidentIntelligenceService.run_workflow(
                    reference_kind="fire", reference_id="fire-1"
                )
            )
        self.assertEqual(result["spread"]["status"], "error")
        self.assertEqual(result["geofence"]["status"], "unavailable")
        self.assertEqual(result["roadRisk"]["status"], "unavailable")
        self.assertEqual(result["sms"]["status"], "not_run")
        self.assertEqual(result["confirmation"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()