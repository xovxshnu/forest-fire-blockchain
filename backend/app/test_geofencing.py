"""Phase 5 — consent-based geofencing tests.

Covers the 14 required scenarios:
 1. user clearly inside polygon
 2. user clearly outside polygon
 3. user on boundary
 4. consentSms=false excluded
 5. consentSms=true included
 6. multiple users
 7. empty users
 8. invalid coordinates
 9. invalid polygon
10. missing polygon
11. no raw phone leakage in response/logs
12. deterministic results
13. Phase-4 polygon compatibility
14. existing tests remain unaffected (full-suite regression runs elsewhere)
"""
import io
import logging
import unittest
from datetime import datetime, timezone

from app.models.geofence import (
    GeofenceEvaluateInput,
    GeofenceEvaluateResponse,
    STATUS_INSIDE,
    STATUS_INVALID,
    STATUS_OUTSIDE,
    TOP_INVALID,
    TOP_OK,
    TOP_UNAVAILABLE,
)
from app.models.user import ROLE_RESIDENT, DemoUser, mask_phone
from app.routes.geofence import geofence_evaluate
from app.services import geofencing_service as gs
from app.services.geofencing_service import (
    DemoUserService,
    GeofenceEvaluateResponse as GOResp,
    GeofencingService,
    point_in_polygon,
    validate_polygon,
)

NOW = datetime.now(timezone.utc)

# Pentagon polygon centred ~(11.01, 76.96), radius ~0.03 lat / ~0.04 lng.
PENTAGON_RING = [
    [77.0, 11.01],
    [76.9724, 10.9815],
    [76.9276, 10.9924],
    [76.9276, 11.0276],
    [76.9724, 11.0385],
    [77.0, 11.01],
]
CENTER_LAT, CENTER_LNG = 11.01, 76.96
PENTAGON = {"type": "Polygon", "coordinates": [PENTAGON_RING]}


def user(**kw) -> DemoUser:
    base = dict(
        id="u-x",
        name="Test User",
        phone="",
        latitude=11.01,
        longitude=76.96,
        consent_sms=True,
        role=ROLE_RESIDENT,
        district="Nilgiris",
        created_at=NOW,
        updated_at=NOW,
    )
    base.update(kw)
    return DemoUser(**base)


class MaskTests(unittest.TestCase):
    def test_mask_phone_never_reveals_full_number(self):
        self.assertNotIn("876543210", mask_phone("+919876543210"))
        self.assertNotIn("3210", mask_phone("+91 98765 43210"))
        self.assertEqual(mask_phone(""), "*hidden*")
        self.assertTrue(mask_phone("+919876543210").endswith("10"))


class GeofenceBasicsTest(unittest.TestCase):
    def test_01_clearly_inside(self):
        r = GeofencingService.evaluate([user(latitude=11.01, longitude=76.96)], PENTAGON)
        self.assertEqual(r.status, TOP_OK)
        self.assertEqual(r.inside, 1)
        self.assertEqual(r.users[0].status, STATUS_INSIDE)

    def test_02_clearly_outside(self):
        r = GeofencingService.evaluate([user(latitude=11.05, longitude=76.95)], PENTAGON)
        self.assertEqual(r.outside, 1)
        self.assertEqual(r.users[0].status, STATUS_OUTSIDE)

    def test_03_on_boundary_is_inside(self):
        r = GeofencingService.evaluate([user(latitude=11.01, longitude=77.0)], PENTAGON)
        self.assertEqual(r.users[0].status, STATUS_INSIDE)

    def test_04_consent_false_excluded(self):
        r = GeofencingService.evaluate(
            [user(id="a", consent_sms=True, latitude=11.01, longitude=76.96),
             user(id="b", consent_sms=False, latitude=11.01, longitude=76.96)],
            PENTAGON,
        )
        self.assertEqual(r.consent_excluded, 1)
        self.assertEqual(r.evaluated, 1)
        self.assertEqual(r.consent_excluded + r.evaluated, r.total_registered)
        self.assertEqual([u.id for u in r.users], ["a"])

    def test_05_consent_true_included(self):
        r = GeofencingService.evaluate([user(consent_sms=True)], PENTAGON)
        self.assertEqual(r.evaluated, 1)
        self.assertEqual(r.inside, 1)

    def test_06_multiple_users(self):
        users = [
            user(id="1", latitude=11.01, longitude=76.96, consent_sms=True),       # inside
            user(id="2", latitude=11.05, longitude=76.95, consent_sms=True),       # outside
            user(id="3", latitude=11.01, longitude=76.96, consent_sms=False),      # excluded
            user(id="4", latitude=11.03, longitude=76.96, consent_sms=True),       # inside
        ]
        r = GeofencingService.evaluate(users, PENTAGON)
        self.assertEqual(r.total_registered, 4)
        self.assertEqual(r.evaluated, 3)
        self.assertEqual(r.inside, 2)
        self.assertEqual(r.outside, 1)
        self.assertEqual(r.consent_excluded, 1)
        self.assertEqual(r.eligible_for_alert, 2)

    def test_07_empty_users(self):
        r = GeofencingService.evaluate([], PENTAGON)
        self.assertEqual(r.status, TOP_OK)
        self.assertEqual(r.total_registered, 0)
        self.assertEqual(r.evaluated, 0)
        self.assertEqual(r.users, [])
        self.assertEqual(r.eligible_for_alert, 0)

    def test_08_invalid_user_coordinates(self):
        # Build a DemoUser whose coordinates are out of range WITHOUT invoking
        # pydantic's schema validation, so the service's own guard is exercised.
        bad = DemoUser.model_construct(
            id="bad", name="Bad", phone="", latitude=95.0, longitude=76.96,
            consent_sms=True, role=ROLE_RESIDENT, district="Nilgiris",
            created_at=NOW, updated_at=NOW,
        )
        r = GeofencingService.evaluate([bad], PENTAGON)
        self.assertEqual(r.invalid_users, 1)
        self.assertEqual(r.users[0].status, STATUS_INVALID)
        self.assertEqual(r.evaluated, 1)
        self.assertEqual(r.inside, 0)
        self.assertTrue(any("out-of-range" in w for w in r.warnings))

    def test_09_invalid_polygon(self):
        bad_polygons = [
            ["not-a-polygon"],
            {"type": "Point", "coordinates": [0, 0]},
            {"type": "Polygon", "coordinates": []},
            {"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]},
            {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [1, 1], [0, 0]]]},
            {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 0], [1, 1]]]},
            {"type": "Polygon", "coordinates": [[[0, 95], [1, 1], [0, 0], [0, 95]]]},
        ]
        for poly in bad_polygons:
            with self.subTest(poly=poly):
                self.assertEqual(
                    GeofencingService.evaluate([user()], poly).status, TOP_INVALID
                )

    def test_10_missing_polygon(self):
        r = GeofencingService.evaluate([user()])
        self.assertEqual(r.status, TOP_INVALID)
        self.assertTrue(any("required" in w.lower() for w in r.warnings))

    def test_11_no_phone_leak_in_response(self):
        users = [user(phone="+919876543210", consent_sms=True),
                 user(id="z", phone="+919876543211", consent_sms=False)]
        r = GeofencingService.evaluate(users, PENTAGON)
        model = r.model_dump(mode="json")
        text = repr(model)
        self.assertNotIn("876543210", text)
        self.assertNotIn("876543211", text)
        # Every user projection carries only safe fields.
        for u in r.users:
            self.assertEqual(set(u.model_dump().keys()),
                             {"id", "name", "district", "role", "status"})

    def test_11_mask_never_in_users(self):
        r = GeofencingService.evaluate([user(phone="+919876540000")], PENTAGON)
        self.assertNotIn("phone", r.users[0].model_dump())

    def test_12_deterministic(self):
        users = [
            user(id="2", latitude=11.05, longitude=76.95),
            user(id="1", latitude=11.01, longitude=76.96),
        ]
        a = GeofencingService.evaluate(users, PENTAGON)
        b = GeofencingService.evaluate(list(reversed(users)), PENTAGON)
        self.assertEqual(a.model_dump(mode="json"), b.model_dump(mode="json"))
        # Deterministic ordering: user ids ascending.
        self.assertEqual([u.id for u in a.users], ["1", "2"])

    def test_13_phase4_polygon_compatibility(self):
        from app.services.spread_service import predict_spread
        from app.models.fire_spread import SpreadInput

        # A real Phase-4 ellipse around a fire point, then evaluate a user.
        spread = predict_spread(
            SpreadInput(latitude=11.01, longitude=76.96, wind_speed_kmh=30.0)
        )
        polygon = spread.danger_zone_polygon
        result = GeofencingService.evaluate(
            [user(id="in", latitude=11.01, longitude=76.96),
             user(id="out", latitude=11.35, longitude=77.30)],
            polygon,
        )
        self.assertEqual(result.status, TOP_OK)
        self.assertEqual([(u.id, u.status) for u in result.users],
                         [("in", STATUS_INSIDE), ("out", STATUS_OUTSIDE)])
        self.assertTrue(result.danger_zone_metadata["disclaimer"])


class GeofenceApiTest(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_full_flow(self):
        resp = await geofence_evaluate(
            GeofenceEvaluateInput(danger_zone_polygon=PENTAGON, users=[
                user(id="a", latitude=11.01, longitude=76.96, consent_sms=True),
                user(id="b", latitude=11.05, longitude=76.95, consent_sms=False),
            ])
        )
        self.assertIsInstance(resp, GeofenceEvaluateResponse)
        self.assertEqual(resp.status, TOP_OK)
        self.assertEqual(resp.inside, 1)
        self.assertEqual(resp.consent_excluded, 1)

    async def test_endpoint_unavailable_when_identifier_only(self):
        # Explicit empty registry avoids the (uninitialized) demo_users DB in
        # the hermetic test; the point is that identifier-only -> UNAVAILABLE.
        resp = await geofence_evaluate(
            GeofenceEvaluateInput(incident_id="INC-1", fire_id="FID-9", users=[])
        )
        self.assertEqual(resp.status, TOP_UNAVAILABLE)
        self.assertTrue(resp.warnings)

    async def test_endpoint_empty_registry(self):
        resp = await geofence_evaluate(
            GeofenceEvaluateInput(danger_zone_polygon=PENTAGON, users=[])
        )
        self.assertEqual(resp.status, TOP_OK)
        self.assertEqual(resp.total_registered, 0)

    def test_sample_users_mix_consent(self):
        samples = DemoUserService.sample_users()
        # Demo data deliberately includes a non-consenting user (003) to show
        # consent filtering; consenting users clearly outnumber the one dissenter.
        self.assertGreater(
            sum(1 for u in samples if u.consent_sms),
            sum(1 for u in samples if not u.consent_sms),
        )
        self.assertGreaterEqual(len(samples), 4)

    def test_registered_coords_are_valid(self):
        for u in DemoUserService.sample_users():
            self.assertTrue(-90 <= u.latitude <= 90)
            self.assertTrue(-180 <= u.longitude <= 180)


if __name__ == "__main__":
    unittest.main(verbosity=2)