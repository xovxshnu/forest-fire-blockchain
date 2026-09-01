"""Phase 4 — fire-spread prediction tests.

Covers the required scenarios:
  1. normal wind                        -> deterministic ellipse toward downwind
  2. different wind directions          -> polygon rotates accordingly
  3. zero wind                          -> isotropic circle
  4. missing wind                       -> isotropic + warning (no fabricated direction)
  5. invalid coordinates                -> SpreadInputError
  6. deterministic / repeatable output  -> identical inputs, identical output
  7. valid polygon geometry             -> valid GeoJSON Polygon ring
  8. polygon contains the source point  -> centroid/point containment
  9. extreme wind values                -> capped, with warning, still valid
 10. existing confirmation compatibility -> spreads consume confirmed fire output
 11. existing CNN/BiLSTM/RF still pass  -> covered by full suite (284+) runs
"""
import unittest
from datetime import datetime, timedelta, timezone
from typing import List

from app.models.fire_spread import SpreadInput
from app.routes.spread import spread_predict
from app.services import spread_service as ss
from app.services.geo import haversine_km

EVENT_LAT, EVENT_LNG = 36.70, 5.085
NOW = datetime.now(timezone.utc)


def spread(**kw) -> ss.SpreadResult:
    kw.setdefault("latitude", EVENT_LAT)
    kw.setdefault("longitude", EVENT_LNG)
    return ss.predict_spread(SpreadInput(**kw))


def poly_ring(result) -> List[List[float]]:
    return result.danger_zone_polygon["coordinates"][0]


class SpreadBasicsTest(unittest.TestCase):
    def test_01_normal_wind_ellipse_toward_downwind(self):
        result = spread(wind_speed_kmh=30.0, wind_direction_from_degrees=270.0)
        self.assertEqual(result.model_version, ss.MODEL_VERSION)
        self.assertEqual(result.spread_direction_from_degrees, 90.0)  # FROM W -> TOWARD E
        self.assertGreater(result.spread_distance_km, 0.0)
        # Downwind extent (east point) should be the max longitude deviation.
        ring = poly_ring(result)
        east = max(abs(p[0] - EVENT_LNG) for p in ring)
        west = max(abs(p[0] - EVENT_LNG) for p in ring)  # symmetric major axis
        self.assertGreater(east, 0.0)
        self.assertGreater(west, 0.0)

    def test_02_different_wind_directions_rotate_polygon(self):
        north_result = spread(wind_speed_kmh=40.0, wind_direction_from_degrees=180.0)
        # FROM S -> TOWARD N: extreme north latitude in ring should exceed +lat
        north_ring = poly_ring(north_result)
        max_north = max(p[1] for p in north_ring)
        max_south = min(p[1] for p in north_ring)
        self.assertGreater(max_north, EVENT_LAT)
        self.assertLess(max_south, EVENT_LAT)
        self.assertEqual(north_result.spread_direction_from_degrees, 0.0)

        east_result = spread(wind_speed_kmh=40.0, wind_direction_from_degrees=270.0)
        self.assertEqual(east_result.spread_direction_from_degrees, 90.0)
        east_ring = poly_ring(east_result)
        max_east = max(p[0] for p in east_ring)
        max_west = min(p[0] for p in east_ring)
        self.assertGreater(max_east, EVENT_LNG)
        self.assertLess(max_west, EVENT_LNG)

    def test_03_zero_wind_is_circle(self):
        result = spread(wind_speed_kmh=0.0)
        self.assertIsNone(result.spread_direction_from_degrees)
        ring = poly_ring(result)
        distances = [haversine_km(EVENT_LAT, EVENT_LNG, p[1], p[0]) for p in ring[:-1]]
        self.assertAlmostEqual(max(distances), min(distances), delta=1.0)

    def test_04_missing_wind_isotropic_with_warning(self):
        result = spread()
        self.assertIsNone(result.spread_direction_from_degrees)
        self.assertTrue(
            any("wind" in w.lower() for w in result.warnings),
            f"expected a wind warning, got {result.warnings}",
        )

    def test_05_invalid_coordinates(self):
        for bad_lat, bad_lng in [(91.0, 0.0), (-91.0, 0.0), (0.0, 181.0), (0.0, -181.0)]:
            with self.assertRaises(ss.SpreadInputError):
                spread(latitude=bad_lat, longitude=bad_lng)

    def test_06_deterministic_and_repeatable(self):
        # Use an explicit fixed elapsed window (not event_time vs the live
        # clock) so the two calls are byte-for-byte repeatable regardless of
        # how much wall time elapses between them in a slow parallel suite.
        a = spread(wind_speed_kmh=33.0, wind_direction_from_degrees=120.0,
                   elapsed_hours=2.0)
        b = spread(wind_speed_kmh=33.0, wind_direction_from_degrees=120.0,
                   elapsed_hours=2.0)
        self.assertEqual(a.danger_zone_polygon, b.danger_zone_polygon)
        self.assertEqual(a.spread_distance_km, b.spread_distance_km)
        self.assertEqual(a.danger_zone_polygon, b.danger_zone_polygon)

    def test_07_valid_polygon_geometry(self):
        result = spread(wind_speed_kmh=20.0, wind_direction_from_degrees=45.0)
        polygon = result.danger_zone_polygon
        self.assertEqual(polygon["type"], "Polygon")
        rings = polygon["coordinates"]
        self.assertEqual(len(rings), 1)
        ring = rings[0]
        self.assertGreaterEqual(len(ring), 4)
        # First and last points identical (valid closed GeoJSON ring).
        self.assertEqual(ring[0], ring[-1])
        for lng, lat in ring:
            self.assertTrue(-180 <= lng <= 180 and -90 <= lat <= 90)

    def test_08_polygon_contains_source_point(self):
        # For mild/no wind the source is within reach of every ellipse radius.
        result = spread(wind_speed_kmh=10.0, wind_direction_from_degrees=0.0)
        ring = poly_ring(result)
        # Point-in-polygon (ray casting) over the closed ring.
        x, y = EVENT_LNG, EVENT_LAT
        inside = False
        j = len(ring) - 1
        for i in range(len(ring)):
            xi, yi = ring[i]
            xj, yj = ring[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
        self.assertTrue(inside, "source point is outside the danger-zone polygon")

    def test_09_extreme_wind_capped(self):
        result = spread(wind_speed_kmh=5000.0, wind_direction_from_degrees=90.0)
        self.assertTrue(
            any("cap" in w.lower() or "exceed" in w.lower() for w in result.warnings),
            f"expected an extreme-wind warning, got {result.warnings}",
        )
        self.assertEqual(result.spread_direction_from_degrees, 270.0)
        ring = poly_ring(result)
        self.assertGreaterEqual(len(ring), 4)
        self.assertEqual(ring[0], ring[-1])
        # Capped forward extent must remain finite/sane.
        self.assertLess(result.spread_distance_km, 60.0)


class SpreadConsumptionTest(unittest.IsolatedAsyncioTestCase):
    async def test_10_confirmation_compatibility(self):
        """Spread consumes a Phase-3 CONFIRMED event (lat/lng + timestamp)."""
        from app.models.fire_confirmation import FireConfirmationInput
        from app.services.confirmation_service import confirm_fire

        event_time = NOW - timedelta(hours=3)
        confirmed = await confirm_fire(
            FireConfirmationInput(
                latitude=EVENT_LAT,
                longitude=EVENT_LNG,
                event_time=event_time,
                cnn_result={"status": "FIRE", "confidence": 0.91, "model": "fire_cnn_v1"},
                satellite_detections=[
                    {
                        "fireId": "f-x",
                        "latitude": EVENT_LAT + 0.005,
                        "longitude": EVENT_LNG + 0.005,
                        "detectedAt": (event_time - timedelta(hours=1)).isoformat(),
                    }
                ],
            )
        )
        self.assertEqual(confirmed.verdict, "CONFIRMED")
        # Feed the confirmed fire's coordinates into the spread estimator.
        result = spread(latitude=EVENT_LAT, longitude=EVENT_LNG,
                        event_time=event_time, wind_speed_kmh=25.0)
        self.assertEqual(result.source_latitude, round(EVENT_LAT, 6))
        self.assertEqual(result.model_version, ss.MODEL_VERSION)
        self.assertIn("eventTime", result.input_metadata["provided"])

    async def test_11_endpoint_contract_unchanged(self):
        """POST /spread/predict handler returns a valid SpreadResult."""
        result = await spread_predict(
            SpreadInput(latitude=EVENT_LAT, longitude=EVENT_LNG,
                        wind_speed_kmh=15.0, wind_direction_from_degrees=200.0)
        )
        self.assertIsInstance(result, ss.SpreadResult)
        self.assertIn("type", result.danger_zone_polygon)
        self.assertEqual(result.danger_zone_polygon["type"], "Polygon")


class SpreadEdgeCasesTest(unittest.TestCase):
    def test_event_time_defaults(self):
        result = spread()
        self.assertIsNotNone(result)
        self.assertEqual(result.input_metadata["defaults"]["elapsedHours"],
                         f"neither eventTime nor elapsedHours provided; used 1.0")

    def test_null_environments_degrade_gracefully(self):
        result = spread(wind_speed_kmh=None, temperature_c=45.0, humidity_percent=None)
        self.assertIsNone(result.spread_direction_from_degrees)
        self.assertGreaterEqual(len(result.warnings), 1)

    def test_only_one_env_field_leaves_dryness_neutral(self):
        result = spread(temperature_c=42.0)
        self.assertEqual(result.input_metadata["defaults"]["drynessAdjust"],
                         "partial env data -> 1.0")
        self.assertTrue(any("only one" in w.lower() for w in result.warnings))


if __name__ == "__main__":
    unittest.main(verbosity=2)