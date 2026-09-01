"""Phase 5 Step 14.4 — fire incident intelligence engine tests.

Unit tests only: all DB access and correlation are mocked; no real MongoDB
writes, no FIRMS traffic, no Ethereum transactions. No incidents are ever
inserted into the production database.
"""
import asyncio
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pymongo.errors
from fastapi import HTTPException

from app.models.fire_detection import FireDetection
from app.models.fire_incident import FireIncident
from app.services.fire_correlation_service import FireCorrelationService
from app.services.incident_service import (
    ALLOWED_TRANSITIONS,
    INCIDENT_STATUS_ASSESSING,
    INCIDENT_STATUS_DETECTED,
    INCIDENT_STATUS_DISMISSED,
    INCIDENT_STATUS_RESOLVED,
    INCIDENT_STATUS_RESPONDING,
    INCIDENT_STATUS_VERIFIED,
    INCIDENT_STATUS_ACKNOWLEDGED,
    VALID_STATUSES,
    IncidentNotFoundError,
    IncidentService,
    InvalidTransitionError,
    InvalidStatusError,
)
from app.services.response_resource_service import ResponseResourceService
from app.services.fire_service import FireService

FIXED_NOW = datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc)


def make_fire(lat=12.99, lng=79.16, fire_id="fd-1", confidence="82") -> FireDetection:
    return FireDetection(
        fire_id=fire_id,
        latitude=lat,
        longitude=lng,
        detected_at=datetime(2026, 8, 30, 8, 45, tzinfo=timezone.utc),
        created_at=datetime(2026, 8, 30, 8, 46, tzinfo=timezone.utc),
        source="NASA FIRMS",
        source_id=f"src-{fire_id}",
        satellite="N",
        instrument="VIIRS",
        confidence=confidence,
        brightness=315.2,
    )


def correlation(
    level: str,
    risk_level: str = "high",
    risk_score: float = 0.87,
    distance: float = 2.05,
    fire_id: str = "fd-1",
):
    if level in ("HIGH", "MEDIUM"):
        nearest = {
            "fireId": fire_id,
            "forestId": "F-102",
            "forestName": "Chennai Forest Region X",
            "distanceKm": distance,
            "riskScore": risk_score,
            "riskLevel": risk_level,
            "monitoringEnabled": False,
            "state": "Tamil Nadu",
            "district": "Chennai",
            "lat": 12.9716,
            "lng": 79.1588,
        }
        return {
            "fireId": fire_id,
            "fire": make_fire(fire_id=fire_id).model_dump(by_alias=True, mode="json"),
            "nearestForest": nearest,
            "distanceKm": distance,
            "relationship": "NEAR_FOREST",
            "forestRisk": {"name": "Chennai Forest Region X", "riskScore": risk_score,
                           "riskLevel": risk_level, "monitoringEnabled": False},
            "correlationLevel": level,
            "correlationRule": f"fire {distance} km away; forest risk {risk_level}",
            "proximityRadiusKm": 25.0,
        }
    return {
        "fireId": fire_id,
        "fire": make_fire(fire_id=fire_id).model_dump(by_alias=True, mode="json"),
        "nearestForest": None,
        "distanceKm": 1400.0,
        "relationship": "OUTSIDE_PROXIMITY",
        "forestRisk": None,
        "correlationLevel": level,
        "correlationRule": "fire beyond the proximity radius",
        "proximityRadiusKm": 25.0,
    }


def incident_doc(incident_id="inc-1", fire_id="fd-1", status="DETECTED", priority="CRITICAL", assignments=None):
    doc = {
        "incidentId": incident_id,
        "fireId": fire_id,
        "forestId": "F-102",
        "forestName": "Chennai Forest Region X",
        "latitude": 12.99,
        "longitude": 79.16,
        "distanceKm": 2.05,
        "relationship": "NEAR_FOREST",
        "correlationLevel": "HIGH",
        "forestRiskLevel": "high",
        "forestRiskScore": 0.87,
        "satelliteConfidence": "82",
        "satelliteDetectedAt": "2026-08-30T08:45:00Z",
        "status": status,
        "priority": priority,
        "createdAt": "2026-08-31T10:00:00Z",
        "updatedAt": "2026-08-31T10:00:00Z",
    }
    if assignments is not None:
        doc["assignments"] = assignments
    return doc


def mock_db_incidents(find_one_returns=None, find_docs=None):
    db = MagicMock()
    incidents = MagicMock()
    find_one = AsyncMock()
    if isinstance(find_one_returns, list):
        find_one.side_effect = find_one_returns
    else:
        find_one.return_value = find_one_returns
    incidents.find_one = find_one
    cursor = AsyncMock()
    cursor.to_list.return_value = find_docs if find_docs is not None else []
    incidents.find.return_value = cursor
    incidents.insert_one = AsyncMock()
    incidents.update_one = AsyncMock()
    db.fire_incidents = incidents
    return db, incidents


def make_citizen_report(lat=11.1225, lng=76.3445, report_id="FR-2026-000042"):
    from app.models.citizen_fire_report import CitizenFireReport, REPORT_STATUS_NEW
    return CitizenFireReport(
        report_id=report_id,
        title="Smoke near forest road",
        description="Grey smoke rising above the tree line.",
        latitude=lat,
        longitude=lng,
        image_url=None,
        image_filename=None,
        image_content_type=None,
        image_size=None,
        reported_at=datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
        created_at=datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
        updated_at=datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
        status=REPORT_STATUS_NEW,
        incident_id=None,
    )


class PriorityEngineTests(unittest.TestCase):
    def test_priority_rules_table(self):
        cases = [
            # (correlation, forest risk, expected)
            ("HIGH", "critical", "CRITICAL"),
            ("HIGH", "high", "CRITICAL"),
            ("HIGH", "moderate", "HIGH"),
            ("HIGH", "low", "HIGH"),
            ("HIGH", "unknown", "HIGH"),
            ("MEDIUM", "critical", "HIGH"),
            ("MEDIUM", "high", "HIGH"),
            ("MEDIUM", "moderate", "MEDIUM"),
            ("MEDIUM", "low", "MEDIUM"),
            ("LOW", "high", "LOW"),
            ("OUTSIDE_PROXIMITY", "high", "LOW"),
            ("HIGH", None, "HIGH"),  # unknown risk → UPPER tier within HIGH corr
            ("MEDIUM", None, "MEDIUM"),
        ]
        for corr, risk, expected in cases:
            with self.subTest(corr=corr, risk=risk):
                self.assertEqual(
                    IncidentService.calculate_priority(corr, risk), expected
                )

    def test_priority_is_not_ai_risk(self):
        # Same forest risk but different correlation → different priority tiers.
        self.assertEqual(
            IncidentService.calculate_priority("HIGH", "low"), "HIGH"
        )
        self.assertEqual(
            IncidentService.calculate_priority("MEDIUM", "low"), "MEDIUM"
        )

    def test_eligibility_gate(self):
        self.assertTrue(IncidentService.is_eligible("HIGH"))
        self.assertTrue(IncidentService.is_eligible("MEDIUM"))
        self.assertFalse(IncidentService.is_eligible("LOW"))
        self.assertFalse(IncidentService.is_eligible("OUTSIDE_PROXIMITY"))


class IncidentLifecycleTests(unittest.TestCase):
    def test_default_status_is_detected(self):
        incident = FireIncident(
            incident_id="inc-1", fire_id="fd-1", latitude=12.99, longitude=79.16,
            created_at=FIXED_NOW, updated_at=FIXED_NOW,
        )
        self.assertEqual(incident.status, INCIDENT_STATUS_DETECTED)

    def test_documented_transitions(self):
        self.assertEqual(
            ALLOWED_TRANSITIONS[INCIDENT_STATUS_DETECTED],
            {INCIDENT_STATUS_ASSESSING, INCIDENT_STATUS_ACKNOWLEDGED},
        )
        self.assertEqual(
            ALLOWED_TRANSITIONS[INCIDENT_STATUS_ACKNOWLEDGED],
            {INCIDENT_STATUS_RESPONDING, INCIDENT_STATUS_DISMISSED},
        )
        self.assertEqual(
            ALLOWED_TRANSITIONS[INCIDENT_STATUS_VERIFIED],
            {INCIDENT_STATUS_RESPONDING, INCIDENT_STATUS_DISMISSED},
        )
        self.assertEqual(
            ALLOWED_TRANSITIONS[INCIDENT_STATUS_RESPONDING], {INCIDENT_STATUS_RESOLVED}
        )
        # RESOLVED and DISMISSED are terminal.
        self.assertEqual(ALLOWED_TRANSITIONS[INCIDENT_STATUS_RESOLVED], set())
        self.assertEqual(ALLOWED_TRANSITIONS[INCIDENT_STATUS_DISMISSED], set())

    def test_acknowledged_status_is_valid(self):
        self.assertIn(INCIDENT_STATUS_ACKNOWLEDGED, VALID_STATUSES)

    def test_serialization_uses_camel_case(self):
        incident = FireIncident.model_validate(incident_doc())
        payload = incident.model_dump(by_alias=True, mode="json")
        self.assertIn("incidentId", payload)
        self.assertIn("fireId", payload)
        self.assertIn("correlationLevel", payload)
        self.assertIn("forestRiskLevel", payload)
        self.assertIn("satelliteDetectedAt", payload)
        self.assertIn("createdAt", payload)
        self.assertNotIn("incident_id", payload)


class IncidentServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_valid_correlated_fire_creates_incident(self):
        db, incidents = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("HIGH"),
        ):
            result = await IncidentService.create_incident_from_fire(make_fire())
        self.assertEqual(result["status"], "created")
        self.assertTrue(result["created"])
        incident = result["incident"]
        self.assertEqual(incident["status"], INCIDENT_STATUS_DETECTED)
        self.assertEqual(incident["fireId"], "fd-1")
        self.assertEqual(incident["forestId"], "F-102")
        incidents.insert_one.assert_awaited_once()
        inserted = incidents.insert_one.await_args.args[0]
        self.assertEqual(inserted["fireId"], "fd-1")

    async def test_high_correlation_priority_critical(self):
        db, _ = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("HIGH", risk_level="critical", risk_score=0.89),
        ):
            result = await IncidentService.create_incident_from_fire(make_fire())
        self.assertEqual(result["incident"]["priority"], "CRITICAL")

    async def test_medium_correlation_priority_medium(self):
        db, _ = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("MEDIUM", risk_level="moderate", risk_score=0.34),
        ):
            result = await IncidentService.create_incident_from_fire(make_fire())
        self.assertEqual(result["incident"]["priority"], "MEDIUM")

    async def test_low_correlation_does_not_auto_create(self):
        db, incidents = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("LOW"),
        ):
            result = await IncidentService.create_incident_from_fire(make_fire())
        self.assertEqual(result["status"], "not_eligible")
        self.assertFalse(result["created"])
        self.assertIsNone(result["incident"])
        incidents.insert_one.assert_not_awaited()

    async def test_outside_proximity_does_not_create(self):
        db, incidents = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("OUTSIDE_PROXIMITY"),
        ):
            result = await IncidentService.create_incident_from_fire(make_fire())
        self.assertEqual(result["status"], "not_eligible")
        incidents.insert_one.assert_not_awaited()

    async def test_low_correlation_can_create_when_explicitly_requested(self):
        db, incidents = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("LOW"),
        ):
            result = await IncidentService.create_incident_from_fire(make_fire(), allow_low=True)
        self.assertEqual(result["status"], "created")
        self.assertEqual(result["incident"]["priority"], "LOW")

    async def test_duplicate_incident_prevention_returns_existing(self):
        existing_doc = incident_doc()
        db, incidents = mock_db_incidents(find_one_returns=existing_doc)
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("HIGH"),
        ):
            result = await IncidentService.create_incident_from_fire(make_fire())
        self.assertEqual(result["status"], "existing")
        self.assertFalse(result["created"])
        self.assertEqual(result["incident"]["incidentId"], "inc-1")
        incidents.insert_one.assert_not_awaited()

    async def test_unique_index_guard_on_duplicate_insert(self):
        db, incidents = mock_db_incidents(
            find_one_returns=[None, incident_doc()]  # none first, existing on retry
        )
        incidents.insert_one.side_effect = pymongo.errors.DuplicateKeyError("dup")
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("HIGH"),
        ):
            result = await IncidentService.create_incident_from_fire(make_fire())
        self.assertEqual(result["status"], "existing")
        self.assertEqual(result["incident"]["incidentId"], "inc-1")

    async def test_satellite_provenance_and_forest_risk_kept_separate(self):
        db, _ = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("HIGH", risk_level="high", risk_score=0.87),
        ):
            result = await IncidentService.create_incident_from_fire(
                make_fire(confidence="82")
            )
        incident = result["incident"]
        # satellite observation metadata
        self.assertEqual(incident["satelliteConfidence"], "82")
        self.assertEqual(incident["satelliteDetectedAt"], "2026-08-30T08:45:00Z")
        # forest AI risk kept separate
        self.assertEqual(incident["forestRiskScore"], 0.87)
        self.assertEqual(incident["forestRiskLevel"], "high")
        # operational priority is a different field from AI risk
        self.assertEqual(incident["priority"], "CRITICAL")
        self.assertNotEqual(incident["priority"], incident["forestRiskLevel"])

    async def test_valid_status_transition_updates_updated_at(self):
        db, incidents = mock_db_incidents(
            find_one_returns=[
                incident_doc(status=INCIDENT_STATUS_DETECTED),
                incident_doc(status=INCIDENT_STATUS_ASSESSING),
            ]
        )
        with patch("app.services.incident_service.get_database", return_value=db):
            updated = await IncidentService.update_incident_status("inc-1", "ASSESSING")
        self.assertEqual(updated.status, INCIDENT_STATUS_ASSESSING)
        incidents.update_one.assert_awaited_once()
        update = incidents.update_one.await_args
        self.assertEqual(update.args[0], {"incidentId": "inc-1"})
        self.assertEqual(update.args[1]["$set"]["status"], INCIDENT_STATUS_ASSESSING)
        self.assertIn("updatedAt", update.args[1]["$set"])

    async def test_invalid_transition_rejected(self):
        db, incidents = mock_db_incidents(find_one_returns=incident_doc(status="DETECTED"))
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(InvalidTransitionError):
                await IncidentService.update_incident_status("inc-1", "RESOLVED")
        incidents.update_one.assert_not_awaited()

    async def test_resolved_cannot_return_to_responding(self):
        db, incidents = mock_db_incidents(find_one_returns=incident_doc(status="RESOLVED"))
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(InvalidTransitionError):
                await IncidentService.update_incident_status("inc-1", "RESPONDING")

    async def test_invalid_status_string_rejected(self):
        db, _ = mock_db_incidents(find_one_returns=incident_doc(status="DETECTED"))
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(InvalidStatusError):
                await IncidentService.update_incident_status("inc-1", "BANANA")

    async def test_missing_incident_raises_not_found(self):
        db, _ = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(IncidentNotFoundError):
                await IncidentService.update_incident_status("missing", "ASSESSING")

    async def test_list_incidents_filters_and_limit(self):
        docs = [incident_doc(incident_id="inc-2", status="VERIFIED", priority="HIGH")]

        class FakeCursor:
            def __init__(self, rows):
                self.rows = rows
            def sort(self, *a, **k):
                return self
            def limit(self, n):
                self.limited = n
                return self
            async def to_list(self, n=None):
                return self.rows

        db, incidents = mock_db_incidents(find_docs=[])
        incidents.find.return_value = FakeCursor(docs)
        with patch("app.services.incident_service.get_database", return_value=db):
            result = await IncidentService.list_incidents(
                status="verified", priority="high", forest_id="F-102", limit=25
            )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].incident_id, "inc-2")
        args = incidents.find.call_args.args
        self.assertEqual(args[0], {"status": "VERIFIED", "priority": "HIGH", "forestId": "F-102"})
        self.assertEqual(args[1], {"_id": False})
        self.assertEqual(incidents.find.return_value.limited, 25)

    async def test_list_active_excludes_resolved_and_dismissed(self):
        docs = [incident_doc()]

        class FakeCursor:
            def __init__(self, rows):
                self.rows = rows
            def sort(self, *a, **k):
                return self
            def limit(self, n):
                return self
            async def to_list(self, n=None):
                return self.rows

        db, incidents = mock_db_incidents(find_docs=[])
        incidents.find.return_value = FakeCursor(docs)
        with patch("app.services.incident_service.get_database", return_value=db):
            result = await IncidentService.list_active_incidents(limit=50)
        self.assertEqual(len(result), 1)
        query = incidents.find.call_args.args[0]
        self.assertEqual(query["status"], {"$nin": ["RESOLVED", "DISMISSED"]})

    async def test_no_firms_key_in_incident_payload(self):
        db, _ = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db), patch.object(
            FireCorrelationService, "correlate_fire", new_callable=AsyncMock,
            return_value=correlation("HIGH"),
        ):
            result = await IncidentService.create_incident_from_fire(make_fire())
        text = json.dumps(result)
        self.assertNotIn("FIRMS_API_KEY", text)
        self.assertNotIn("api_key", text.lower())


class IncidentRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_incidents_empty(self):
        from app.routes.incidents import get_incidents

        with patch.object(
            IncidentService, "list_incidents", new_callable=AsyncMock, return_value=[]
        ):
            self.assertEqual(await get_incidents(), [])

    async def test_get_incident_missing_404(self):
        from app.routes.incidents import get_incident

        with patch.object(IncidentService, "get_incident", new_callable=AsyncMock, return_value=None):
            with self.assertRaises(HTTPException) as ctx:
                await get_incident("missing")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_create_from_fire_missing_fire_404(self):
        from app.routes.incidents import create_incident_from_fire_endpoint

        with patch.object(FireService, "get_fire_by_id", new_callable=AsyncMock, return_value=None):
            with self.assertRaises(HTTPException) as ctx:
                await create_incident_from_fire_endpoint("missing")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_create_from_fire_created_returns_201(self):
        from app.routes.incidents import create_incident_from_fire_endpoint

        incident = FireIncident.model_validate(incident_doc())
        with patch.object(
            FireService, "get_fire_by_id", new_callable=AsyncMock,
            return_value=make_fire(fire_id="fd-1"),
        ), patch.object(
            IncidentService, "create_incident_from_fire", new_callable=AsyncMock,
            return_value={"status": "created", "created": True,
                          "incident": incident.model_dump(by_alias=True, mode="json"),
                          "reason": None},
        ):
            body, code = await create_incident_from_fire_endpoint("fd-1")
        self.assertEqual(code, 201)
        self.assertEqual(body["incidentId"], "inc-1")

    async def test_create_from_fire_not_eligible_returns_clear_result(self):
        from app.routes.incidents import create_incident_from_fire_endpoint

        with patch.object(
            FireService, "get_fire_by_id", new_callable=AsyncMock, return_value=make_fire(),
        ), patch.object(
            IncidentService, "create_incident_from_fire", new_callable=AsyncMock,
            return_value={"status": "not_eligible", "created": False,
                          "incident": None, "reason": "correlation LOW is not meaningful",
                          "fireId": "fd-1", "correlationLevel": "LOW"},
        ):
            result = await create_incident_from_fire_endpoint("fd-1")
        self.assertEqual(result["status"], "not_eligible")
        self.assertIsNone(result["incident"])

    async def test_patch_status_valid(self):
        from app.routes.incidents import update_incident_status_endpoint

        updated = FireIncident.model_validate(
            incident_doc(status=INCIDENT_STATUS_ASSESSING)
        )
        with patch.object(
            IncidentService, "update_incident_status", new_callable=AsyncMock,
            return_value=updated,
        ):
            result = await update_incident_status_endpoint(
                "inc-1", type("Body", (), {"status": "ASSESSING"})()
            )
        self.assertEqual(result.status, INCIDENT_STATUS_ASSESSING)

    async def test_patch_status_invalid_transition_400(self):
        from app.routes.incidents import update_incident_status_endpoint

        with patch.object(
            IncidentService, "update_incident_status", new_callable=AsyncMock,
            side_effect=InvalidTransitionError("DETECTED → RESOLVED not allowed"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await update_incident_status_endpoint(
                    "inc-1", type("Body", (), {"status": "RESOLVED"})()
                )
            self.assertEqual(ctx.exception.status_code, 400)

    async def test_patch_status_missing_404(self):
        from app.routes.incidents import update_incident_status_endpoint

        with patch.object(
            IncidentService, "update_incident_status", new_callable=AsyncMock,
            side_effect=IncidentNotFoundError("incident missing not found"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await update_incident_status_endpoint(
                    "missing", type("Body", (), {"status": "ASSESSING"})()
                )
            self.assertEqual(ctx.exception.status_code, 404)


    async def test_acknowledged_transition_from_detected(self):
        db, incidents = mock_db_incidents(
            find_one_returns=[
                incident_doc(status=INCIDENT_STATUS_DETECTED),
                incident_doc(status=INCIDENT_STATUS_ACKNOWLEDGED),
            ]
        )
        with patch("app.services.incident_service.get_database", return_value=db):
            updated = await IncidentService.update_incident_status(
                "inc-1", INCIDENT_STATUS_ACKNOWLEDGED
            )
        self.assertEqual(updated.status, INCIDENT_STATUS_ACKNOWLEDGED)

    async def test_acknowledged_transition_to_responding(self):
        db, incidents = mock_db_incidents(
            find_one_returns=[
                incident_doc(status=INCIDENT_STATUS_ACKNOWLEDGED),
                incident_doc(status=INCIDENT_STATUS_RESPONDING),
            ]
        )
        with patch("app.services.incident_service.get_database", return_value=db):
            updated = await IncidentService.update_incident_status(
                "inc-1", INCIDENT_STATUS_RESPONDING
            )
        self.assertEqual(updated.status, INCIDENT_STATUS_RESPONDING)

    async def test_acknowledged_transition_to_dismissed(self):
        db, incidents = mock_db_incidents(
            find_one_returns=[
                incident_doc(status=INCIDENT_STATUS_ACKNOWLEDGED),
                incident_doc(status=INCIDENT_STATUS_DISMISSED),
            ]
        )
        with patch("app.services.incident_service.get_database", return_value=db):
            updated = await IncidentService.update_incident_status(
                "inc-1", INCIDENT_STATUS_DISMISSED
            )
        self.assertEqual(updated.status, INCIDENT_STATUS_DISMISSED)

    async def test_acknowledged_from_assement_rejected(self):
        db, incidents = mock_db_incidents(find_one_returns=incident_doc(status="ASSESSING"))
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(InvalidTransitionError):
                await IncidentService.update_incident_status("inc-1", INCIDENT_STATUS_ACKNOWLEDGED)

    async def test_acknowledged_invalid_transition_rejected(self):
        db, incidents = mock_db_incidents(find_one_returns=incident_doc(status=INCIDENT_STATUS_ACKNOWLEDGED))
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(InvalidTransitionError):
                await IncidentService.update_incident_status("inc-1", INCIDENT_STATUS_ASSESSING)

    async def test_update_status_records_timeline_event(self):
        db, incidents = mock_db_incidents(
            find_one_returns=[
                incident_doc(status=INCIDENT_STATUS_DETECTED),
                incident_doc(status=INCIDENT_STATUS_ACKNOWLEDGED),
            ]
        )
        with patch("app.services.incident_service.get_database", return_value=db):
            await IncidentService.update_incident_status(
                "inc-1", INCIDENT_STATUS_ACKNOWLEDGED, actor_type="OPERATOR"
            )
        update_call = incidents.update_one.await_args
        update_arg = update_call.args[1]
        self.assertIn("$push", update_arg)
        pushed = update_arg["$push"]
        self.assertIn("timeline", pushed)
        timeline_event = pushed["timeline"]
        self.assertEqual(timeline_event["event"], "status_changed")
        self.assertEqual(timeline_event["previousStatus"], "DETECTED")
        self.assertEqual(timeline_event["newStatus"], "ACKNOWLEDGED")
        self.assertEqual(timeline_event["actorType"], "OPERATOR")

    async def test_update_status_actor_type_defaults_to_operator(self):
        db, incidents = mock_db_incidents(
            find_one_returns=[
                incident_doc(status=INCIDENT_STATUS_DETECTED),
                incident_doc(status=INCIDENT_STATUS_ACKNOWLEDGED),
            ]
        )
        with patch("app.services.incident_service.get_database", return_value=db):
            await IncidentService.update_incident_status("inc-1", INCIDENT_STATUS_ACKNOWLEDGED)
        update_call = incidents.update_one.await_args
        timeline_event = update_call.args[1]["$push"]["timeline"]
        self.assertEqual(timeline_event["actorType"], "OPERATOR")

    async def test_update_status_with_observer_actor_type(self):
        db, incidents = mock_db_incidents(
            find_one_returns=[
                incident_doc(status=INCIDENT_STATUS_DETECTED),
                incident_doc(status=INCIDENT_STATUS_ACKNOWLEDGED),
            ]
        )
        with patch("app.services.incident_service.get_database", return_value=db):
            await IncidentService.update_incident_status(
                "inc-1", INCIDENT_STATUS_ACKNOWLEDGED, actor_type="OBSERVER"
            )
        update_call = incidents.update_one.await_args
        timeline_event = update_call.args[1]["$push"]["timeline"]
        self.assertEqual(timeline_event["actorType"], "OBSERVER")


class IncidentAssignmentTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_assignments_empty(self):
        incident = incident_doc(assignments=[])
        db, incidents = mock_db_incidents(find_one_returns=incident)
        with patch("app.services.incident_service.get_database", return_value=db):
            result = await IncidentService.get_assignments("inc-1")
        self.assertEqual(result, [])

    async def test_get_assignments_present(self):
        assignments = [{"resourceId": "r-1", "status": "ASSIGNED"}]
        incident = incident_doc(assignments=assignments)
        db, incidents = mock_db_incidents(find_one_returns=incident)
        with patch("app.services.incident_service.get_database", return_value=db):
            result = await IncidentService.get_assignments("inc-1")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["resourceId"], "r-1")

    async def test_assign_resource_to_incident(self):
        incident = incident_doc()
        db, incidents = mock_db_incidents(find_one_returns=incident)
        resource_doc = {
            "resourceId": "r-1",
            "resourceType": "FIRE_STATION",
            "verified": True,
            "isTest": False,
            "available": True,
            "latitude": 12.0,
            "longitude": 77.0,
        }
        with patch.object(ResponseResourceService, "get_resource", AsyncMock(return_value=resource_doc)), \
             patch("app.services.incident_service.get_database", return_value=db):
            assignment = await IncidentService.assign_resource("inc-1", "r-1")
        self.assertEqual(assignment["resourceId"], "r-1")
        self.assertEqual(assignment["status"], "ASSIGNED")
        incidents.update_one.assert_awaited()

    async def test_assign_unavailable_resource_rejected(self):
        incident = incident_doc()
        db, incidents = mock_db_incidents(find_one_returns=incident)
        resource_doc = {
            "resourceId": "r-1",
            "resourceType": "FIRE_STATION",
            "verified": True,
            "isTest": False,
            "available": False,
        }
        with patch.object(ResponseResourceService, "get_resource", AsyncMock(return_value=resource_doc)), \
             patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(ValueError):
                await IncidentService.assign_resource("inc-1", "r-1")

    async def test_assign_test_resource_rejected(self):
        incident = incident_doc()
        db, incidents = mock_db_incidents(find_one_returns=incident)
        resource_doc = {
            "resourceId": "r-test",
            "resourceType": "FIRE_STATION",
            "verified": True,
            "isTest": True,
            "available": True,
        }
        with patch.object(ResponseResourceService, "get_resource", AsyncMock(return_value=resource_doc)), \
             patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(ValueError):
                await IncidentService.assign_resource("inc-1", "r-test")

    async def test_assign_unverified_resource_rejected(self):
        incident = incident_doc()
        db, incidents = mock_db_incidents(find_one_returns=incident)
        resource_doc = {
            "resourceId": "r-unverified",
            "resourceType": "FIRE_STATION",
            "verified": False,
            "isTest": False,
            "available": True,
        }
        with patch.object(ResponseResourceService, "get_resource", AsyncMock(return_value=resource_doc)), \
             patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(ValueError):
                await IncidentService.assign_resource("inc-1", "r-unverified")

    async def test_update_assignment_status(self):
        assignments = [{"resourceId": "r-1", "status": "ASSIGNED"}]
        incident = incident_doc(assignments=assignments)
        db, incidents = mock_db_incidents(find_one_returns=incident)
        with patch("app.services.incident_service.get_database", return_value=db):
            result = await IncidentService.update_assignment("inc-1", "r-1", "ACKNOWLEDGED")
        self.assertEqual(result["status"], "ACKNOWLEDGED")

    async def test_update_assignment_invalid_status_rejected(self):
        assignments = [{"resourceId": "r-1", "status": "ASSIGNED"}]
        incident = incident_doc(assignments=assignments)
        db, incidents = mock_db_incidents(find_one_returns=incident)
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(ValueError):
                await IncidentService.update_assignment("inc-1", "r-1", "INVALID")

    async def test_update_assignment_not_assigned_rejected(self):
        incident = incident_doc()
        db, incidents = mock_db_incidents(find_one_returns=incident)
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(ValueError):
                await IncidentService.update_assignment("inc-1", "r-unknown", "COMPLETED")

    async def test_get_timeline(self):
        timeline = [{"event": "status_changed", "at": "2026-08-31T10:00:00+00:00"}]
        doc = incident_doc()
        doc["timeline"] = timeline
        db, incidents = mock_db_incidents(find_one_returns=doc)
        with patch("app.services.incident_service.get_database", return_value=db):
            result = await IncidentService.get_timeline("inc-1")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["event"], "status_changed")

    async def test_missing_incident_raises_for_assignments(self):
        db, incidents = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(IncidentNotFoundError):
                await IncidentService.get_assignments("missing")

    async def test_missing_incident_raises_for_timeline(self):
        db, incidents = mock_db_incidents(find_one_returns=None)
        with patch("app.services.incident_service.get_database", return_value=db):
            with self.assertRaises(IncidentNotFoundError):
                await IncidentService.get_timeline("missing")

    async def test_create_incident_from_citizen_report_sets_correlation_event_id(self):
        db, incidents = mock_db_incidents(find_one_returns=None)
        corr = {**correlation("HIGH", distance=3.2), "correlationEventId": "evt-123"}
        with patch("app.services.incident_service.get_database", return_value=db), \
             patch.object(FireCorrelationService, "correlate_point",
                          AsyncMock(return_value=corr)):
            report = make_citizen_report()
            result = await IncidentService.create_incident_from_citizen_report(
                report, correlation=corr
            )
        self.assertTrue(result["created"])
        inserted = incidents.insert_one.await_args.args[0]
        self.assertIn("correlationEventId", inserted)
        self.assertEqual(inserted["correlationEventId"], "evt-123")


if __name__ == "__main__":
    unittest.main()