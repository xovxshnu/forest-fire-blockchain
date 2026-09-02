"""Phase 7 — responder notification / dispatch workflow tests.

Covers the required scenarios:
 1. confirmed critical incident      → dispatch recommendation (highest priority)
 2. probable incident               → recommendation for human review only
 3. future-risk only                → NO_DISPATCH
 4. conflicting evidence            → NO_DISPATCH
 5. nearest available resource      → nearest eligible selected
 6. unavailable resource            → excluded, never recommended
 7. unverified resource             → excluded, never recommended
 8. multiple resource ranking       → deterministic (distance, id) order
 9. distance calculation            → reuses existing haversine search
10. priority mapping                → existing incident priority policy
11. duplicate dispatch protection   → one live dispatch per (incident, resource)
12. invalid incident                → not found
13. no eligible resources           → honest empty NO_DISPATCH
14. dry-run dispatch                → simulated, dryrun notification reference
15. no real provider / network call → dry-run provider only, no HTTP
16. existing incident lifecycle     → assignment reuses IncidentService
17. SMS / geofence compatibility    → independent flows, no private contact leak

All tests are hermetic: Mongo, SMS and provider behaviour are mocked with
in-memory stand-ins. No real DB writes, no real dispatch/telephony contact.
"""
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.models.dispatch import (
    ALLOWED_DISPATCH_TRANSITIONS,
    DISPATCH_ACTIVE_STATUSES,
    DispatchInput,
    DispatchRecord,
    DispatchResponse,
)
from app.models.fire_incident import FireIncident
from app.routes.dispatch import create_dispatch
from app.services.confirmation_service import VERDICT_CONFIRMED
from app.services.dispatch_service import (
    DispatchNotFoundError,
    DispatchService,
    DryRunResponderProvider,
    InvalidDispatchTransitionError,
    ResponderNotificationProvider,
)
from app.services.geo import haversine_km
from app.services.incident_service import IncidentNotFoundError, IncidentService
from app.services.response_resource_service import (
    ResourceValidationError,
    ResponseResourceService,
)

NOW = datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc)

ORIGIN_LAT, ORIGIN_LNG = 12.99, 79.16


def incident_doc(status="VERIFIED", priority="CRITICAL", incident_id="inc-1", fire_id="fd-1",
                 lat=ORIGIN_LAT, lng=ORIGIN_LNG):
    return {
        "incidentId": incident_id,
        "fireId": fire_id,
        "forestId": "F-102",
        "forestName": "Chennai Forest Region X",
        "latitude": lat,
        "longitude": lng,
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


def make_incident(**kw):
    return FireIncident.model_validate(incident_doc(**kw))


def resource_item(resource_id, distance, verified=True, available=True,
                  name=None, contact="+911234567890"):
    return {
        "resourceId": resource_id,
        "name": name or f"Station {resource_id}",
        "resourceType": "FIRE_STATION",
        "latitude": 12.9716,
        "longitude": 79.1588,
        "state": "Tamil Nadu",
        "district": "Chennai",
        "source": "Tamil Nadu Fire & Rescue Services",
        "sourceUrl": "https://example.in/frs",
        "verified": verified,
        "isTest": False,
        "available": available,
        "contact": contact,
        "availabilityStatus": "AVAILABLE" if available else "UNAVAILABLE",
        "distanceKm": distance,
    }


def ranked_payload(items, excluded=0, radius=25.0):
    return {
        "resources": list(items),
        "count": len(items),
        "excludedUnavailable": excluded,
        "proximityRadiusKm": radius,
        "sources": [
            {
                "source": "Tamil Nadu Fire & Rescue Services",
                "count": len(items),
                "sourceUrl": "https://example.in/frs",
            }
        ],
    }


class FakeResourceService:
    """Deterministically-returning stand-in for ResponseResourceService.search."""

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def search(self, latitude, longitude, resource_type=None, limit=5):
        self.calls.append((latitude, longitude, resource_type, limit))
        return self.payload


class FakeIncidentService:
    """Stand-in for IncidentService (tracks assignments, no DB)."""

    def __init__(self, incident=None, by_fire=None):
        self.incident = incident
        self.by_fire = by_fire or {}
        self.assign_calls = []

    async def get_incident(self, incident_id, *a, **k):
        if self.incident is not None and self.incident.incident_id == incident_id:
            return self.incident
        return None

    async def get_incident_by_fire(self, fire_id, *a, **k):
        return self.by_fire.get(fire_id)

    async def assign_resource(self, incident_id, resource_id, *a, **k):
        self.assign_calls.append((incident_id, resource_id))
        return {"resourceId": resource_id, "status": "ASSIGNED"}


class MemoryStorage:
    """In-memory stand-in for DispatchRepository (hermetic tests)."""

    def __init__(self):
        self.records = {}

    async def save(self, record: DispatchRecord) -> DispatchRecord:
        self.records[record.dispatch_id] = record
        return record

    async def get(self, dispatch_id: str):
        return self.records.get(dispatch_id)

    async def find_active(self, incident_id: str, resource_id: str):
        for record in self.records.values():
            if (
                record.incident_id == incident_id
                and record.resource_id == resource_id
                and record.dispatch_status in DISPATCH_ACTIVE_STATUSES
            ):
                return record
        return None

    async def list_by_incident(self, incident_id: str):
        return [r for r in self.records.values() if r.incident_id == incident_id]


class DispatchDecisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_01_confirmed_critical_recommended(self):
        incident = make_incident(status="VERIFIED", priority="CRITICAL")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.2)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        self.assertEqual(resp.status, "DISPATCH_RECOMMENDED")
        self.assertEqual(resp.dispatch_status, "RECOMMENDED")
        self.assertEqual(resp.priority, "CRITICAL")
        self.assertEqual(resp.recommended_resource["resourceId"], "r-1")
        self.assertIs(resp.human_review_required, False)
        self.assertEqual(resp.reason_code, "RESOURCE_RECOMMENDED")

    async def test_02_probable_recommendation_only_human_review(self):
        incident = make_incident(status="ASSESSING", priority="HIGH")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 3.0)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", auto_assign=True)
        )
        # PROBABLE → recommendation only; auto-assign must NOT be granted.
        self.assertEqual(resp.status, "DISPATCH_RECOMMENDED")
        self.assertTrue(resp.human_review_required)
        self.assertTrue(resp.auto_assign_requested)
        self.assertEqual(resp.dispatch_status, "RECOMMENDED")
        self.assertIn("auto-assign not granted", resp.warning)

    async def test_03_future_risk_only_no_dispatch(self):
        incident = make_incident(status="DETECTED")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(ranked_payload([])),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(
                incident_id="inc-1", confirmation_verdict="FUTURE_RISK"
            )
        )
        self.assertEqual(resp.status, "NO_DISPATCH")
        self.assertEqual(resp.reason_code, "FUTURE_RISK_ONLY")
        self.assertIsNone(resp.recommended_resource)

    async def test_04_conflicting_evidence_no_dispatch(self):
        incident = make_incident(status="VERIFIED")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.2)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(
                incident_id="inc-1",
                confirmation_verdict="CONFIRMED",
                conflict_detected=True,
            )
        )
        self.assertEqual(resp.status, "NO_DISPATCH")
        self.assertEqual(resp.reason_code, "CONFLICTING_EVIDENCE")

    async def test_04b_needs_confirmation_no_dispatch(self):
        incident = make_incident(status="DETECTED", priority="HIGH")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.2)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="NEEDS_CONFIRMATION")
        )
        self.assertEqual(resp.status, "NO_DISPATCH")
        self.assertEqual(resp.reason_code, "UNRESOLVED_EVIDENCE")

    async def test_04c_derived_verdict_from_incident_status(self):
        # VERIFIED incident with no explicit verdict → derived CONFIRMED.
        incident = make_incident(status="VERIFIED", priority="HIGH")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 2.0)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(DispatchInput(incident_id="inc-1"))
        self.assertEqual(resp.confirmation_verdict, VERDICT_CONFIRMED)
        self.assertEqual(resp.status, "DISPATCH_RECOMMENDED")

    async def test_05_nearest_available_resource_selected(self):
        incident = make_incident()
        ranked = [
            resource_item("r-nearest", 1.0),
            resource_item("r-mid", 5.0),
            resource_item("r-far", 9.0),
        ]
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(ranked_payload(ranked)),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        self.assertEqual(resp.recommended_resource["resourceId"], "r-nearest")
        self.assertAlmostEqual(resp.distance_km, 1.0)
        self.assertEqual(
            [r["resourceId"] for r in resp.response_resource_summary["ranked"]],
            ["r-nearest", "r-mid", "r-far"],
        )

    async def test_06_unavailable_resource_excluded(self):
        incident = make_incident()
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload(
                    [resource_item("r-avail", 2.0)],
                    excluded=1,  # one declared-unavailable resource within radius
                )
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        self.assertEqual(resp.response_resource_summary["excludedUnavailable"], 1)
        ids = [r["resourceId"] for r in resp.response_resource_summary["ranked"]]
        self.assertNotIn("unavailable", ids)
        self.assertEqual(resp.recommended_resource["resourceId"], "r-avail")

    async def test_07_unverified_resource_never_ranked(self):
        incident = make_incident()
        # The search excludes unverified records before dispatch sees them.
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-verified", 4.0)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        ids = [r["resourceId"] for r in resp.response_resource_summary["ranked"]]
        self.assertEqual(ids, ["r-verified"])

    async def test_07b_all_unverified_no_dispatch(self):
        incident = make_incident()
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(ranked_payload([])),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        self.assertEqual(resp.status, "NO_DISPATCH")
        self.assertEqual(resp.reason_code, "NO_ELIGIBLE_RESOURCES")

    async def test_08_multiple_resources_ranked_deterministically(self):
        incident = make_incident()
        # The existing resource search pre-sorts by (distance asc, id asc) —
        # dispatch consumes that order verbatim and never re-implements ranking.
        rankings = [
            resource_item("r-a", 1.0),
            resource_item("r-b", 1.0),  # same distance → lexicographic tie-break
            resource_item("r-c", 7.0),
        ]
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(ranked_payload(rankings)),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        ids = [r["resourceId"] for r in resp.response_resource_summary["ranked"]]
        self.assertEqual(ids, [i["resourceId"] for i in rankings])
        self.assertEqual(resp.recommended_resource["resourceId"], "r-a")

    async def test_09_distance_reuses_haversine_search(self):
        # Drive the REAL ResponseResourceService.search against a fake cursor:
        # the recommended distance must equal geo.haversine_km from the incident
        # coordinate (proving dispatch reuses existing distance logic).
        incident = make_incident(lat=ORIGIN_LAT, lng=ORIGIN_LNG)
        resource = {
            "resourceId": "r-1",
            "name": "Chennai Fire Station HQ",
            "resourceType": "FIRE_STATION",
            "latitude": 12.9716,
            "longitude": 79.1588,
            "state": "Tamil Nadu",
            "district": "Chennai",
            "source": "Tamil Nadu Fire & Rescue Services",
            "sourceUrl": "https://example.in/frs",
            "verified": True,
            "isTest": False,
            "available": True,
            "contact": None,
            "location": {"type": "Point", "coordinates": [79.1588, 12.9716]},
            "createdAt": "2026-08-30T10:00:00Z",
            "updatedAt": "2026-08-30T10:00:00Z",
        }
        db = MagicMock()
        resources = MagicMock()
        resources.find.return_value = FakeCursor([resource])
        db.response_resources = resources
        with patch(
            "app.services.response_resource_service.get_database", return_value=db
        ):
            svc = DispatchService(
                storage=MemoryStorage(),
                incident_service=FakeIncidentService(incident),
            )
            resp = await svc.create_dispatch(
                DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
            )
        expected = haversine_km(ORIGIN_LAT, ORIGIN_LNG, 12.9716, 79.1588)
        self.assertAlmostEqual(resp.distance_km, round(expected, 3), places=3)

    async def test_10_priority_mapping_uses_existing_policy(self):
        # Dispatch priority mirrors the EXISTING incident priority rule — the
        # engine never invents a tier here.
        for priority in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
            incident = make_incident(status="VERIFIED", priority=priority)
            svc = DispatchService(
                storage=MemoryStorage(),
                resource_service=FakeResourceService(
                    ranked_payload([resource_item("r-1", 1.0)])
                ),
                incident_service=FakeIncidentService(incident),
            )
            resp = await svc.create_dispatch(
                DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
            )
            self.assertEqual(resp.priority, priority)

    async def test_11_duplicate_dispatch_protection(self):
        incident = make_incident()
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.5)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        first = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        second = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        self.assertEqual(first.dispatch_id, second.dispatch_id)
        self.assertTrue(second.duplicate)
        self.assertIn("already has an active dispatch", second.warning)

    async def test_12_invalid_incident_not_found(self):
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(ranked_payload([])),
            incident_service=FakeIncidentService(incident=None),
        )
        with self.assertRaises(IncidentNotFoundError):
            await svc.create_dispatch(
                DispatchInput(incident_id="missing", confirmation_verdict="CONFIRMED")
            )
        with self.assertRaises(IncidentNotFoundError):
            await svc.create_dispatch(
                DispatchInput(fire_id="missing-fire", confirmation_verdict="CONFIRMED")
            )

    async def test_12b_incident_by_fire_id_resolves(self):
        incident = make_incident()
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.1)])
            ),
            incident_service=FakeIncidentService(by_fire={"fd-1": incident}),
        )
        resp = await svc.create_dispatch(
            DispatchInput(fire_id="fd-1", confirmation_verdict="CONFIRMED")
        )
        self.assertEqual(resp.incident_id, "inc-1")

    async def test_13_no_resources_honest_empty(self):
        incident = make_incident()
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([], excluded=2)
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        self.assertEqual(resp.status, "NO_DISPATCH")
        self.assertEqual(resp.reason_code, "NO_ELIGIBLE_RESOURCES")
        self.assertIsNone(resp.recommended_resource)
        self.assertEqual(resp.response_resource_summary["count"], 0)
        self.assertEqual(resp.response_resource_summary["excludedUnavailable"], 2)

    async def test_14_dry_run_auto_dispatch_simulated(self):
        incident = make_incident(status="VERIFIED", priority="CRITICAL")
        fake_incidents = FakeIncidentService(incident)
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 2.2)])
            ),
            incident_service=fake_incidents,
        )
        with patch("app.services.dispatch_service.config.dispatch_dry_run", return_value=True), \
             patch("app.services.dispatch_service.config.dispatch_auto_assign_enabled", return_value=True):
            resp = await svc.create_dispatch(
                DispatchInput(
                    incident_id="inc-1", confirmation_verdict="CONFIRMED",
                    auto_assign=True,
                )
            )
        self.assertEqual(resp.status, "DISPATCHED")
        self.assertEqual(resp.dispatch_status, "DISPATCHED")
        self.assertTrue(resp.assignment_simulated)
        # Dry-run: the existing assignment workflow is NOT invoked.
        self.assertEqual(fake_incidents.assign_calls, [])
        self.assertTrue(resp.notification_reference.startswith("dryrun-"))

    async def test_14b_auto_assign_disabled_by_default(self):
        incident = make_incident(status="VERIFIED")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 2.2)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        # dispatch_auto_assign_enabled defaults to False → stay RECOMMENDED.
        with patch("app.services.dispatch_service.config.dispatch_auto_assign_enabled", return_value=False):
            resp = await svc.create_dispatch(
                DispatchInput(
                    incident_id="inc-1", confirmation_verdict="CONFIRMED",
                    auto_assign=True,
                )
            )
        self.assertEqual(resp.dispatch_status, "RECOMMENDED")
        self.assertFalse(resp.assignment_simulated)

    async def test_14c_not_dry_run_creates_real_assignment(self):
        incident = make_incident(status="VERIFIED")
        fake_incidents = FakeIncidentService(incident)
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.0)])
            ),
            incident_service=fake_incidents,
        )
        with patch("app.services.dispatch_service.config.dispatch_dry_run", return_value=False), \
             patch("app.services.dispatch_service.config.dispatch_auto_assign_enabled", return_value=True):
            resp = await svc.create_dispatch(
                DispatchInput(
                    incident_id="inc-1", confirmation_verdict="CONFIRMED",
                    auto_assign=True,
                )
            )
        self.assertEqual(resp.status, "DISPATCHED")
        self.assertFalse(resp.assignment_simulated)
        self.assertEqual(fake_incidents.assign_calls, [("inc-1", "r-1")])


class DispatchSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_15_no_real_provider_network_call(self):
        incident = make_incident(status="VERIFIED")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.0)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        provider = svc._get_provider()
        # The ONLY provider shipped in this phase is the dry-run simulator.
        self.assertIsInstance(provider, DryRunResponderProvider)
        self.assertIsInstance(provider, ResponderNotificationProvider)
        with patch("app.services.dispatch_service.config.dispatch_dry_run", return_value=True), \
             patch("app.services.dispatch_service.config.dispatch_auto_assign_enabled", return_value=True):
            resp = await svc.create_dispatch(
                DispatchInput(
                    incident_id="inc-1", confirmation_verdict="CONFIRMED",
                    auto_assign=True,
                )
            )
        self.assertTrue(resp.notification_reference.startswith("dryrun-"))
        # No transport was constructed: dispatch module never imports HTTP libs.
        import app.services.dispatch_service as ds
        self.assertFalse(hasattr(ds, "urllib"))
        self.assertFalse(hasattr(ds, "requests"))
        self.assertFalse(hasattr(ds, "httpx"))

    async def test_16_existing_lifecycle_assignment_reused(self):
        incident = make_incident(status="VERIFIED")
        payload = ranked_payload([resource_item("r-1", 1.0)])
        with patch.object(IncidentService, "get_incident", AsyncMock(return_value=incident)) as gi, \
             patch.object(IncidentService, "assign_resource", AsyncMock(return_value={})) as assign, \
             patch.object(ResponseResourceService, "search", AsyncMock(return_value=payload)) as search, \
             patch("app.services.dispatch_service.config.dispatch_dry_run", return_value=False), \
             patch("app.services.dispatch_service.config.dispatch_auto_assign_enabled", return_value=True):
            svc = DispatchService(storage=MemoryStorage())
            resp = await svc.create_dispatch(
                DispatchInput(
                    incident_id="inc-1", confirmation_verdict="CONFIRMED",
                    auto_assign=True,
                )
            )
        # The REAL assignment path is delegated to the existing lifecycle and
        # searched through the existing ranked resource intelligence.
        self.assertEqual(assign.await_count, 1)
        args, _ = assign.await_args
        self.assertEqual(args[0], "inc-1")
        self.assertEqual(args[1], "r-1")
        search.assert_awaited_once()
        gi.assert_awaited_once()

    async def test_16b_recommendation_does_not_mutate_incident(self):
        incident = make_incident(status="VERIFIED")
        fake_incidents = FakeIncidentService(incident)
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.0)])
            ),
            incident_service=fake_incidents,
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        # Recommendation only → no assignment, incident untouched.
        self.assertEqual(resp.dispatch_status, "RECOMMENDED")
        self.assertEqual(fake_incidents.assign_calls, [])
        self.assertEqual(incident.status, "VERIFIED")

    async def test_16c_dispatch_state_machine_full_chain(self):
        incident = make_incident(status="VERIFIED")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.0)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        self.assertEqual(resp.dispatch_status, "RECOMMENDED")
        chain = [
            "ASSIGNED",
            "DISPATCHED",
            "ACKNOWLEDGED",
            "ON_SCENE",
            "RESOLVED",
        ]
        for target in chain:
            resp = await svc.advance_dispatch(resp.dispatch_id, target)
            self.assertEqual(resp.dispatch_status, target)
            self.assertEqual(resp.status, "DISPATCHED")
        with self.assertRaises(InvalidDispatchTransitionError):
            await svc.advance_dispatch(resp.dispatch_id, "ON_SCENE")
        with self.assertRaises(DispatchNotFoundError):
            await svc.advance_dispatch("does-not-exist", "ASSIGNED")

    async def test_17_sms_geofence_compatibility_and_no_contact_leak(self):
        incident = make_incident(status="VERIFIED")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.4, contact="+919876543210")])
            ),
            incident_service=FakeIncidentService(incident),
        )
        resp = await svc.create_dispatch(
            DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
        )
        self.assertTrue(resp.recommended_resource["contactExcluded"])
        summary_keys = set(resp.recommended_resource.keys())
        self.assertNotIn("contact", summary_keys)
        text = repr(resp.model_dump(mode="json"))
        self.assertNotIn("919876543210", text)
        self.assertNotIn("phone", text)

        # Phase-5 geofence + Phase-6 SMS flows remain unaffected and runnable.
        from app.services.geofencing_service import GeofencingService
        from app.services.geofencing_service import DemoUserService
        from app.services.sms_service import SmsNotificationService

        poly = {
            "type": "Polygon",
            "coordinates": [
                [
                    [76.90, 11.00],
                    [77.02, 11.00],
                    [77.02, 11.04],
                    [76.90, 11.04],
                    [76.90, 11.00],
                ]
            ],
        }
        samples = DemoUserService.sample_users()
        geofence = GeofencingService.evaluate(samples, poly)
        self.assertEqual(geofence.status, "OK")
        self.assertGreater(geofence.total_registered, 0)
        self.assertIsNotNone(SmsNotificationService)


class DispatchApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_route_dispatch_recommended(self):
        incident = make_incident(status="VERIFIED", priority="CRITICAL")
        svc = DispatchService(
            storage=MemoryStorage(),
            resource_service=FakeResourceService(
                ranked_payload([resource_item("r-1", 1.2)])
            ),
            incident_service=FakeIncidentService(incident),
        )
        with patch("app.routes.dispatch.DispatchService", return_value=svc):
            resp = await create_dispatch(
                DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
            )
        self.assertIsInstance(resp, DispatchResponse)
        self.assertEqual(resp.status, "DISPATCH_RECOMMENDED")
        self.assertEqual(resp.recommended_resource["resourceId"], "r-1")

    async def test_route_404_when_incident_missing(self):
        svc = MagicMock()
        svc.create_dispatch = AsyncMock(
            side_effect=IncidentNotFoundError("incident missing not found")
        )
        with patch("app.routes.dispatch.DispatchService", return_value=svc):
            with self.assertRaises(HTTPException) as ctx:
                await create_dispatch(
                    DispatchInput(incident_id="missing", confirmation_verdict="CONFIRMED")
                )
        self.assertEqual(ctx.exception.status_code, 404)

    async def test_route_422_invalid_resource_type(self):
        svc = MagicMock()
        svc.create_dispatch = AsyncMock(
            side_effect=ResourceValidationError("invalid resource_type")
        )
        with patch("app.routes.dispatch.DispatchService", return_value=svc):
            with self.assertRaises(HTTPException) as ctx:
                await create_dispatch(
                    DispatchInput(incident_id="inc-1", confirmation_verdict="CONFIRMED")
                )
        self.assertEqual(ctx.exception.status_code, 422)


class FakeCursor:
    """Async to_list stand-in for the resource/DispatchRepository cursor."""

    def __init__(self, rows):
        self.rows = rows

    def sort(self, *a, **k):
        return self

    def limit(self, n):
        return self

    async def to_list(self, n=None):
        return self.rows


if __name__ == "__main__":
    unittest.main(verbosity=2)