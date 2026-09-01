"""Phase 5 Step 14.5 — emergency response resource intelligence tests.

Unit tests only: DB access is mocked; no real writes to any collection, no
external calls, no fabricated resources in the production database.

Regression-proofing: existing behaviors (/fires, /incidents, monitoring,
blockchain, correlation) are untouched; this module tests only the new
resource-awareness surface and the shared geo utilities.
"""
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.models.fire_incident import FireIncident
from app.models.response_resource import VALID_RESOURCE_TYPES, ResponseResource
from app.services.geo import haversine_km, validate_coordinates
from app.services.incident_service import IncidentNotFoundError, IncidentService
from app.services.response_resource_service import (
    RESOURCE_AVAILABILITY_AVAILABLE,
    RESOURCE_AVAILABILITY_UNAVAILABLE,
    RESOURCE_AVAILABILITY_UNKNOWN,
    ResourceValidationError,
    ResponseResourceService,
    _availability_status,
    _validate_resource_type,
)

ORIGIN_LAT, ORIGIN_LNG = 12.99, 79.16  # Chennai-adjacent test point


def resource_doc(
    resource_id="res-1",
    name="Chennai Fire Station HQ",
    resource_type="FIRE_STATION",
    lat=ORIGIN_LAT,
    lng=ORIGIN_LNG,
    verified=True,
    is_test=False,
    available=None,
    district="Chennai",
    source="Tamil Nadu Fire & Rescue Services",
    source_url="https://example.in/frs",
    contact=None,
):
    return {
        "resourceId": resource_id,
        "name": name,
        "resourceType": resource_type,
        "latitude": lat,
        "longitude": lng,
        "state": "Tamil Nadu",
        "district": district,
        "source": source,
        "sourceUrl": source_url,
        "sourceUpdatedAt": "2026-08-30",
        "verified": verified,
        "isTest": is_test,
        "available": available,
        "contact": contact,
        "location": {"type": "Point", "coordinates": [lng, lat]},
        "createdAt": "2026-08-30T10:00:00Z",
        "updatedAt": "2026-08-30T10:00:00Z",
    }


def incident_doc(incident_id="inc-1", fire_id="fd-1", status="DETECTED", priority="CRITICAL"):
    return {
        "incidentId": incident_id,
        "fireId": fire_id,
        "forestId": "F-102",
        "forestName": "Chennai Forest Region X",
        "latitude": ORIGIN_LAT,
        "longitude": ORIGIN_LNG,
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


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.limited = None

    def sort(self, *a, **k):
        return self

    def limit(self, n):
        self.limited = n
        return self

    async def to_list(self, n=None):
        return self.rows


def mock_db_resources(find_docs=None, find_one_returns=None):
    db = MagicMock()
    resources = MagicMock()
    resources.find.return_value = FakeCursor(find_docs if find_docs is not None else [])
    resources.find_one = AsyncMock(return_value=find_one_returns)
    db.response_resources = resources
    return db, resources


class GeoUtilTests(unittest.TestCase):
    def test_haversine_zero_distance(self):
        self.assertEqual(haversine_km(12.99, 79.16, 12.99, 79.16), 0.0)

    def test_haversine_one_degree_latitude(self):
        self.assertAlmostEqual(haversine_km(0.0, 0.0, 1.0, 0.0), 111.195, places=2)

    def test_haversine_symmetry(self):
        self.assertAlmostEqual(
            haversine_km(12.9716, 79.1588, 13.0827, 80.2707),
            haversine_km(13.0827, 80.2707, 12.9716, 79.1588),
            places=6,
        )

    def test_coordinate_bounds_rejected(self):
        for lat, lng in ((91.0, 0.0), (-91.0, 0.0), (0.0, 181.0), (0.0, -181.0)):
            with self.assertRaises(ValueError):
                validate_coordinates(lat, lng)


class ResourceModelTests(unittest.TestCase):
    def test_honest_defaults(self):
        resource = ResponseResource.model_validate(resource_doc())
        self.assertIs(resource.verified, True)
        self.assertIs(resource.is_test, False)
        self.assertIsNone(resource.available)
        self.assertEqual(_availability_status(resource.available), RESOURCE_AVAILABILITY_UNKNOWN)

    def test_availability_tri_state(self):
        self.assertEqual(_availability_status(True), RESOURCE_AVAILABILITY_AVAILABLE)
        self.assertEqual(_availability_status(False), RESOURCE_AVAILABILITY_UNAVAILABLE)
        self.assertEqual(_availability_status(None), RESOURCE_AVAILABILITY_UNKNOWN)

    def test_invalid_resource_type_rejected(self):
        with self.assertRaises(ResourceValidationError):
            _validate_resource_type("-")
        for valid in VALID_RESOURCE_TYPES:
            self.assertEqual(_validate_resource_type(valid.lower()), valid)

    def test_coordinate_bounds_rejected_by_model(self):
        doc = resource_doc(lat=95.0)
        with self.assertRaises(Exception):
            ResponseResource.model_validate(doc)

    def test_camel_case_serialization(self):
        payload = ResponseResource.model_validate(
            resource_doc()
        ).model_dump(by_alias=True, mode="json")
        self.assertIn("resourceId", payload)
        self.assertIn("resourceType", payload)
        self.assertIn("isTest", payload)
        self.assertIn("sourceUrl", payload)
        self.assertNotIn("resource_id", payload)

    def test_no_contact_field_when_unset(self):
        payload = ResponseResource.model_validate(
            resource_doc()
        ).model_dump(by_alias=True, mode="json")
        self.assertIsNone(payload.get("contact"))


class ResourceListTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_collection_returns_empty_list(self):
        db, _ = mock_db_resources(find_docs=[])
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.list_resources()
        self.assertEqual(result, [])

    async def test_test_resources_excluded_by_default(self):
        db, resources = mock_db_resources(
            find_docs=[resource_doc()]  # Mongo-filtered (isTest=False, verified)
        )
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.list_resources()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].resource_id, "res-1")
        query = resources.find.call_args.args[0]
        self.assertEqual(query["isTest"], False)
        self.assertEqual(query["verified"], True)

    async def test_include_test_returns_and_flags(self):
        db, resources = mock_db_resources(
            find_docs=[resource_doc(), resource_doc(resource_id="res-t", is_test=True)]
        )
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.list_resources(include_test=True)
        ids = {r.resource_id for r in result}
        self.assertEqual(ids, {"res-1", "res-t"})
        self.assertNotIn("isTest", resources.find.call_args.args[0])

    async def test_filters_applied_to_query(self):
        db, resources = mock_db_resources(find_docs=[])
        with patch("app.services.response_resource_service.get_database", return_value=db):
            await ResponseResourceService.list_resources(
                resource_type="fire_station", district="Chennai", state="Tamil Nadu", limit=25
            )
        query = resources.find.call_args.args[0]
        self.assertEqual(query["resourceType"], "FIRE_STATION")
        self.assertEqual(query["district"], "Chennai")
        self.assertEqual(query["state"], "Tamil Nadu")
        self.assertEqual(query["isTest"], False)
        self.assertEqual(resources.find.return_value.limited, 25)


class ResourceSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_deterministic_ranking_tie_break_by_id(self):
        # Two resources equidistant from the origin → sorted by resourceId.
        docs = [
            resource_doc(resource_id="b-id", lat=ORIGIN_LAT + 0.01),
            resource_doc(resource_id="a-id", lat=ORIGIN_LAT + 0.01),
        ]
        db, _ = mock_db_resources(find_docs=docs)
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG)
        self.assertEqual([r["resourceId"] for r in result["resources"]], ["a-id", "b-id"])
        self.assertEqual(
            result["resources"][0]["distanceKm"], result["resources"][1]["distanceKm"]
        )

    async def test_ranking_orders_by_distance(self):
        docs = [
            resource_doc(resource_id="far", lat=ORIGIN_LAT + 0.2),
            resource_doc(resource_id="near", lat=ORIGIN_LAT + 0.01),
        ]
        db, _ = mock_db_resources(find_docs=docs)
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG)
        self.assertEqual([r["resourceId"] for r in result["resources"]], ["near", "far"])

    async def test_unverified_never_ranked(self):
        docs = [
            resource_doc(resource_id="real", verified=True),
            resource_doc(resource_id="mystery", verified=False),
        ]
        db, _ = mock_db_resources(find_docs=docs)
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG)
        self.assertEqual([r["resourceId"] for r in result["resources"]], ["real"])

    async def test_declared_unavailable_excluded_and_counted(self):
        docs = [
            resource_doc(resource_id="open", available=True),
            resource_doc(resource_id="closed", available=False),
            resource_doc(resource_id="unknown"),
        ]
        db, _ = mock_db_resources(find_docs=docs)
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG)
        ids = {r["resourceId"] for r in result["resources"]}
        self.assertEqual(ids, {"open", "unknown"})
        self.assertEqual(result["excludedUnavailable"], 1)
        statuses = {r["resourceId"]: r["availabilityStatus"] for r in result["resources"]}
        self.assertEqual(statuses["open"], RESOURCE_AVAILABILITY_AVAILABLE)
        self.assertEqual(statuses["unknown"], RESOURCE_AVAILABILITY_UNKNOWN)

    async def test_radius_respected(self):
        docs = [
            resource_doc(resource_id="close", lat=ORIGIN_LAT + 0.01),
            resource_doc(resource_id="far", lat=ORIGIN_LAT + 5.0),
        ]
        db, _ = mock_db_resources(find_docs=docs)
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG, radius_km=10)
            self.assertEqual([r["resourceId"] for r in result["resources"]], ["close"])
            result2 = await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG, radius_km=1)
            self.assertEqual(result2["resources"], [])

    async def test_empty_collection_honest_result(self):
        db, _ = mock_db_resources(find_docs=[])
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG)
        self.assertEqual(result["resources"], [])
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["excludedUnavailable"], 0)
        self.assertGreater(result["proximityRadiusKm"], 0)
        self.assertEqual(result["sources"], [])

    async def test_sources_aggregate_preserves_provenance(self):
        docs = [
            resource_doc(resource_id="r1", source="Fire & Rescue", source_url="https://a.in/fr"),
            resource_doc(resource_id="r2", source="Forest Department", source_url="https://b.in/fd"),
            resource_doc(resource_id="r3", source="Fire & Rescue", source_url="https://a.in/fr"),
        ]
        db, _ = mock_db_resources(find_docs=docs)
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG)
        by_name = {s["source"]: s["count"] for s in result["sources"]}
        self.assertEqual(by_name["Fire & Rescue"], 2)
        self.assertEqual(by_name["Forest Department"], 1)

    async def test_nearest_returns_single_or_null(self):
        db, _ = mock_db_resources(
            find_docs=[resource_doc(resource_id="near", lat=ORIGIN_LAT + 0.01)]
        )
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.nearest(ORIGIN_LAT, ORIGIN_LNG)
        self.assertEqual(result["nearest"]["resourceId"], "near")
        db2, _ = mock_db_resources(find_docs=[])
        with patch("app.services.response_resource_service.get_database", return_value=db2):
            empty = await ResponseResourceService.nearest(ORIGIN_LAT, ORIGIN_LNG)
        self.assertIsNone(empty["nearest"])

    async def test_invalid_coordinates_rejected(self):
        db, _ = mock_db_resources(find_docs=[])
        with patch("app.services.response_resource_service.get_database", return_value=db):
            with self.assertRaises(ValueError):
                await ResponseResourceService.search(99.0, 0.0)

    async def test_invalid_radius_rejected(self):
        db, _ = mock_db_resources(find_docs=[])
        with patch("app.services.response_resource_service.get_database", return_value=db):
            with self.assertRaises(ResourceValidationError):
                await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG, radius_km=-5)

    async def test_test_resource_excluded_from_real_search(self):
        db, resources = mock_db_resources(
            find_docs=[]  # Mongo excluded the test record via isTest: False
        )
        with patch("app.services.response_resource_service.get_database", return_value=db):
            result = await ResponseResourceService.search(ORIGIN_LAT, ORIGIN_LNG)
        self.assertEqual(result["resources"], [])
        query = resources.find.call_args.args[0]
        self.assertEqual(query["isTest"], False)
        self.assertNotIn("verified", query)  # verified is enforced in-pool

        db2, _ = mock_db_resources(find_docs=[resource_doc(resource_id="mock", is_test=True)])
        with patch("app.services.response_resource_service.get_database", return_value=db2):
            included = await ResponseResourceService.search(
                ORIGIN_LAT, ORIGIN_LNG, include_test=True
            )
        self.assertEqual(included["resources"][0]["resourceId"], "mock")
        self.assertEqual(included["resources"][0]["isTest"], True)


class IncidentResourceCorrelationTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_incident_raises_not_found(self):
        db, _ = mock_db_resources(find_docs=[])
        inc_db = MagicMock()
        inc_db.fire_incidents = MagicMock()
        inc_db.fire_incidents.find_one = AsyncMock(return_value=None)
        with patch("app.services.incident_service.get_database", return_value=inc_db), patch(
            "app.services.response_resource_service.get_database", return_value=db
        ):
            with self.assertRaises(IncidentNotFoundError):
                await IncidentService.get_incident_resources("missing")

    async def test_incident_resources_use_incident_coordinate(self):
        # Resource ~2.2 km south of the incident point → included.
        docs = [resource_doc(resource_id="near", lat=ORIGIN_LAT - 0.02)]
        db, _ = mock_db_resources(find_docs=docs)
        inc_db = MagicMock()
        inc_db.fire_incidents = MagicMock()
        inc_db.fire_incidents.find_one = AsyncMock(return_value=incident_doc())
        with patch("app.services.incident_service.get_database", return_value=inc_db), patch(
            "app.services.response_resource_service.get_database", return_value=db
        ):
            result = await IncidentService.get_incident_resources("inc-1")
        self.assertEqual(result["incidentId"], "inc-1")
        self.assertEqual(result["resources"][0]["resourceId"], "near")
        self.assertAlmostEqual(result["resources"][0]["distanceKm"], 2.224, places=2)

    async def test_incident_nearest_resource(self):
        docs = [resource_doc(resource_id="n1", lat=ORIGIN_LAT - 0.01)]
        db, _ = mock_db_resources(find_docs=docs)
        inc_db = MagicMock()
        inc_db.fire_incidents = MagicMock()
        inc_db.fire_incidents.find_one = AsyncMock(return_value=incident_doc())
        with patch("app.services.incident_service.get_database", return_value=inc_db), patch(
            "app.services.response_resource_service.get_database", return_value=db
        ):
            result = await IncidentService.get_incident_nearest_resource("inc-1")
        self.assertEqual(result["nearest"]["resourceId"], "n1")

    async def test_incident_resources_empty_pool_honest(self):
        db, _ = mock_db_resources(find_docs=[])
        inc_db = MagicMock()
        inc_db.fire_incidents = MagicMock()
        inc_db.fire_incidents.find_one = AsyncMock(return_value=incident_doc())
        with patch("app.services.incident_service.get_database", return_value=inc_db), patch(
            "app.services.response_resource_service.get_database", return_value=db
        ):
            result = await IncidentService.get_incident_resources("inc-1")
        self.assertEqual(result["resources"], [])
        self.assertEqual(result["count"], 0)


class ResourceRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_resources_empty(self):
        from app.routes.resources import get_resources

        with patch.object(
            ResponseResourceService, "list_resources", new_callable=AsyncMock, return_value=[]
        ):
            self.assertEqual(await get_resources(), [])

    async def test_get_resource_missing_404(self):
        from app.routes.resources import get_resource

        with patch.object(
            ResponseResourceService, "get_resource", new_callable=AsyncMock, return_value=None
        ):
            with self.assertRaises(HTTPException) as ctx:
                await get_resource("missing")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_get_resource_found(self):
        from app.routes.resources import get_resource

        resource = ResponseResource.model_validate(resource_doc())
        with patch.object(
            ResponseResourceService, "get_resource", new_callable=AsyncMock, return_value=resource
        ):
            self.assertEqual((await get_resource("res-1")).resource_id, "res-1")

    async def test_resource_types_vocabulary(self):
        from app.routes.resources import get_resource_types

        result = await get_resource_types()
        self.assertEqual(set(result["resourceTypes"]), set(VALID_RESOURCE_TYPES))

    async def test_incident_resources_route_404(self):
        from app.routes.incidents import get_incident_resources_endpoint

        with patch.object(
            IncidentService, "get_incident_resources", new_callable=AsyncMock,
            side_effect=IncidentNotFoundError("incident missing not found"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await get_incident_resources_endpoint("missing")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_incident_resources_route_200_empty(self):
        from app.routes.incidents import get_incident_resources_endpoint

        with patch.object(
            IncidentService, "get_incident_resources", new_callable=AsyncMock,
            return_value={"resources": [], "count": 0, "excludedUnavailable": 0,
                          "proximityRadiusKm": 25, "sources": [], "incidentId": "inc-1"},
        ):
            result = await get_incident_resources_endpoint("inc-1")
        self.assertEqual(result["resources"], [])

    async def test_incident_resources_route_invalid_type_422(self):
        from app.routes.incidents import get_incident_resources_endpoint

        with patch.object(
            IncidentService, "get_incident_resources", new_callable=AsyncMock,
            side_effect=ResourceValidationError("invalid resource_type"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await get_incident_resources_endpoint("inc-1", resource_type="bogus")
            self.assertEqual(ctx.exception.status_code, 422)

    async def test_incident_nearest_route(self):
        from app.routes.incidents import get_incident_nearest_resource_endpoint

        with patch.object(
            IncidentService, "get_incident_nearest_resource", new_callable=AsyncMock,
            return_value={"nearest": None, "proximityRadiusKm": 25,
                          "sources": [], "incidentId": "inc-1"},
        ):
            result = await get_incident_nearest_resource_endpoint("inc-1")
        self.assertIsNone(result["nearest"])

    async def test_no_fabricated_contacts_or_coordinates_in_payloads(self):
        """Empty-pool payloads carry no invented coordinates or contacts."""
        from app.routes.resources import get_resources

        with patch.object(
            ResponseResourceService, "list_resources", new_callable=AsyncMock, return_value=[]
        ):
            payload = await get_resources()
        text = json.dumps([r if hasattr(r, "model_dump") else r for r in payload])
        self.assertNotIn("latitude", text)  # zero resources → zero coordinates


if __name__ == "__main__":
    unittest.main()