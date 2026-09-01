"""Phase 5 Step 14.3 — fire detection → forest spatial correlation tests.

Unit tests only: zone reads and fire reads are mocked, no real FIRMS requests,
no real MongoDB inserts, no Ethereum transactions. Controlled coordinates are
used inside tests only — no fake production data.
"""
import asyncio
import json
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.models.fire_detection import FireDetection
from app.models.zone import Zone
from app.services.fire_correlation_service import (
    CorrelationValidationError,
    FireCorrelationService,
    RELATIONSHIP_NEAR,
    RELATIONSHIP_OUTSIDE,
    _haversine_km,
)
from app.services.fire_service import FireService

NAGA = "NASA FIRMS"

# Controlled fixture zones (camelCase docs, same shape as the zones collection).
ZONE_HIGH = {
    "id": "F-102", "name": "Chennai Forest Region X", "lat": 12.9716, "lng": 79.1588,
    "riskScore": 0.87, "level": "high", "monitoringEnabled": False,
    "state": "Tamil Nadu", "district": "Chennai", "forestId": "F-102",
}
ZONE_CRITICAL = {
    "id": "A-17", "name": "Nilgiri Buffer Zone A-17", "lat": 11.4102, "lng": 76.695,
    "riskScore": 0.89, "level": "critical", "monitoringEnabled": False,
    "state": "Tamil Nadu", "district": "The Nilgiris", "forestId": "A-17",
}
ZONE_MEDIUM = {
    "id": "B-04", "name": "Western Ghats Slope B-04", "lat": 10.8505, "lng": 76.2711,
    "riskScore": 0.34, "level": "moderate", "monitoringEnabled": True,
    "state": "Tamil Nadu", "district": "Coimbatore", "forestId": "B-04",
}
ZONE_LOW = {
    "id": "C-21", "name": "Coastal Reserve C-21", "lat": 13.0827, "lng": 80.2707,
    "riskScore": 0.12, "level": "low", "monitoringEnabled": False,
    "state": "Tamil Nadu", "district": "Chengalpattu", "forestId": "C-21",
}
ZONE_UNKNOWN = {
    "id": "mudumalai-tiger-reserve", "name": "Mudumalai Tiger Reserve",
    "lat": 11.6185, "lng": 76.557, "riskScore": None, "level": None,
    "monitoringEnabled": False, "state": "Tamil Nadu", "district": "The Nilgiris",
    "forestId": "mudumalai-tiger-reserve",
}
ALL_ZONES = [ZONE_HIGH, ZONE_CRITICAL, ZONE_MEDIUM, ZONE_LOW, ZONE_UNKNOWN]


def make_fire(lat: float, lng: float, fire_id: str = "fd-1") -> FireDetection:
    return FireDetection(
        fire_id=fire_id,
        latitude=lat,
        longitude=lng,
        detected_at=datetime(2026, 8, 30, 8, 45, tzinfo=timezone.utc),
        created_at=datetime(2026, 8, 30, 8, 46, tzinfo=timezone.utc),
        source=NAGA,
        source_id=f"src-{fire_id}",
        satellite="N",
        instrument="VIIRS",
        confidence="82",
        brightness=315.2,
    )


class HaversineTests(unittest.TestCase):
    def test_distance_km_one_degree_of_latitude(self):
        # 1° of latitude ≈ 111.19 km on the WGS84 great circle.
        self.assertAlmostEqual(_haversine_km(0.0, 0.0, 1.0, 0.0), 111.195, places=2)

    def test_distance_km_is_symmetric(self):
        a = _haversine_km(12.9716, 79.1588, 13.0827, 80.2707)
        b = _haversine_km(13.0827, 80.2707, 12.9716, 79.1588)
        self.assertAlmostEqual(a, b)

    def test_zero_distance_for_same_point(self):
        self.assertEqual(_haversine_km(12.0, 79.0, 12.0, 79.0), 0.0)


class FireCorrelationServiceTests(unittest.IsolatedAsyncioTestCase):
    async def _correlate(self, fire, zones=None):
        with patch.object(
            FireCorrelationService,
            "_load_zones",
            new_callable=AsyncMock,
            return_value=ALL_ZONES if zones is None else zones,
        ):
            return await FireCorrelationService.correlate_fire(fire)

    async def test_fire_with_nearby_high_risk_forest_gives_high_correlation(self):
        fire = make_fire(12.99, 79.16)  # ~2.2 km from Chennai forest
        result = await self._correlate(fire)
        self.assertEqual(result["relationship"], RELATIONSHIP_NEAR)
        self.assertEqual(result["correlationLevel"], "HIGH")
        self.assertEqual(result["nearestForest"]["forestId"], "F-102")
        self.assertLess(result["distanceKm"], 25.0)

    async def test_nearest_forest_selection_picks_closest(self):
        fire = make_fire(12.99, 79.16)
        with patch.object(
            FireCorrelationService,
            "_load_zones",
            new_callable=AsyncMock,
            return_value=ALL_ZONES,
        ):
            nearest = await FireCorrelationService.find_nearest_forest(fire)
        self.assertEqual(nearest["forestName"], "Chennai Forest Region X")
        self.assertAlmostEqual(nearest["distanceKm"], 2.05, delta=0.1)
        self.assertEqual(nearest["riskLevel"], "high")
        self.assertEqual(nearest["fireId"], "fd-1")

    async def test_critical_forest_risk_correlation(self):
        fire = make_fire(11.5, 76.7)  # near Nilgiri critical zone
        result = await self._correlate(fire)
        self.assertEqual(result["correlationLevel"], "HIGH")
        self.assertEqual(result["nearestForest"]["riskLevel"], "critical")

    async def test_medium_forest_risk_correlation(self):
        fire = make_fire(10.87, 76.28)  # near moderate zone
        result = await self._correlate(fire)
        self.assertEqual(result["correlationLevel"], "MEDIUM")
        self.assertEqual(result["nearestForest"]["riskLevel"], "moderate")

    async def test_low_forest_risk_correlation(self):
        fire = make_fire(13.05, 80.25)  # near low zone
        result = await self._correlate(fire)
        self.assertEqual(result["correlationLevel"], "LOW")
        self.assertEqual(result["nearestForest"]["riskLevel"], "low")

    async def test_unknown_forest_risk_is_low_correlation_but_risk_kept_unknown(self):
        fire = make_fire(11.62, 76.56)  # near real forest with no riskScore/level
        result = await self._correlate(fire, [ZONE_UNKNOWN])
        self.assertEqual(result["correlationLevel"], "LOW")
        self.assertEqual(result["forestRisk"]["riskLevel"], "unknown")
        self.assertIsNone(result["forestRisk"]["riskScore"])

    async def test_medium_alias_normalized_to_moderate(self):
        z = dict(ZONE_LOW, level="medium", id="Z-9", name="Alias Zone", lat=11.0, lng=78.0)
        fire = make_fire(11.05, 78.05)
        result = await self._correlate(fire, [z])
        self.assertEqual(result["nearestForest"]["riskLevel"], "moderate")
        self.assertEqual(result["correlationLevel"], "MEDIUM")

    async def test_fire_outside_proximity_returns_outside(self):
        fire = make_fire(8.0, 95.0)  # ~1400 km away from every fixture zone
        result = await self._correlate(fire)
        self.assertEqual(result["relationship"], RELATIONSHIP_OUTSIDE)
        self.assertEqual(result["correlationLevel"], RELATIONSHIP_OUTSIDE)
        self.assertIsNone(result["nearestForest"])
        self.assertIsNone(result["forestRisk"])
        self.assertGreater(result["distanceKm"], 25.0)

    async def test_missing_forest_returns_outside_with_null_distance(self):
        fire = make_fire(12.5, 78.5)
        result = await self._correlate(fire, [])
        self.assertEqual(result["relationship"], RELATIONSHIP_OUTSIDE)
        self.assertIsNone(result["nearestForest"])
        self.assertIsNone(result["distanceKm"])

    async def test_invalid_fire_coordinates_raise(self):
        fire = FireDetection(
            fire_id="fd-bad", latitude=200.0, longitude=79.0,
            detected_at=datetime(2026, 8, 30, 8, 45, tzinfo=timezone.utc),
            created_at=datetime(2026, 8, 30, 8, 46, tzinfo=timezone.utc),
            source=NAGA,
        )
        with self.assertRaises(CorrelationValidationError):
            await self._correlate(fire)
        fire2 = FireDetection(
            fire_id="fd-bad2", latitude=12.0, longitude=400.0,
            detected_at=datetime(2026, 8, 30, 8, 45, tzinfo=timezone.utc),
            created_at=datetime(2026, 8, 30, 8, 46, tzinfo=timezone.utc),
            source=NAGA,
        )
        with self.assertRaises(CorrelationValidationError):
            await self._correlate(fire2)

    async def test_no_inside_forest_without_polygons(self):
        # Zone docs carry no boundary; the service must never claim INSIDE_FOREST.
        for fire in [
            make_fire(12.99, 79.16),
            make_fire(8.0, 95.0),
            make_fire(11.62, 76.56),
        ]:
            result = await self._correlate(fire)
            self.assertIn(
                result["relationship"], (RELATIONSHIP_NEAR, RELATIONSHIP_OUTSIDE)
            )
            self.assertNotEqual(result["relationship"], "INSIDE_FOREST")

    async def test_satellite_and_forest_provenance_kept_separate(self):
        fire = make_fire(12.99, 79.16)
        result = await self._correlate(fire)
        self.assertEqual(result["fire"]["source"], NAGA)
        self.assertEqual(result["fire"]["fireId"], fire.fire_id)
        self.assertEqual(result["forestRisk"]["name"], "Chennai Forest Region X")
        # satellite data and forest risk live in separate objects
        self.assertNotIn("riskScore", result["fire"])
        self.assertNotIn("brightness", result["forestRisk"])

    async def test_correlate_fires_bulk_respects_limit(self):
        fires = [make_fire(12.99, 79.16, f"fd-{i}") for i in range(3)]
        with patch.object(
            FireCorrelationService,
            "_load_zones",
            new_callable=AsyncMock,
            return_value=ALL_ZONES,
        ):
            all_corr = await FireCorrelationService.correlate_fires(fires, limit=50)
            limited = await FireCorrelationService.correlate_fires(fires, limit=2)
        self.assertEqual(len(all_corr), 3)
        self.assertEqual(len(limited), 2)
        self.assertEqual(all_corr[0]["fireId"], "fd-0")
        self.assertEqual(await FireCorrelationService.correlate_fires([], limit=50), [])

    async def test_correlation_serializes_and_exposes_no_secrets(self):
        fire = make_fire(12.99, 79.16)
        result = await self._correlate(fire)
        text = json.dumps(result)
        payload = json.loads(text)
        self.assertEqual(payload["relationship"], RELATIONSHIP_NEAR)
        self.assertEqual(payload["nearestForest"]["forestId"], "F-102")
        self.assertNotIn("firms_api_key", text.lower())
        self.assertNotIn("FIRMS_API_KEY", text)


class FireCorrelationRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_fire_correlation_returns_summary(self):
        from app.routes.fires import get_fire_correlation

        with patch.object(
            FireService, "get_fire_by_id", new_callable=AsyncMock,
            return_value=make_fire(12.99, 79.16),
        ), patch.object(
            FireCorrelationService,
            "_load_zones",
            new_callable=AsyncMock,
            return_value=[ZONE_HIGH],
        ):
            result = await get_fire_correlation("fd-1")
        self.assertEqual(result["correlationLevel"], "HIGH")
        self.assertEqual(result["nearestForest"]["forestName"], "Chennai Forest Region X")

    async def test_get_fire_correlation_missing_fire_returns_404(self):
        from app.routes.fires import get_fire_correlation

        with patch.object(
            FireService, "get_fire_by_id", new_callable=AsyncMock, return_value=None
        ):
            with self.assertRaises(HTTPException) as ctx:
                await get_fire_correlation("missing")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_get_fire_correlation_outside_proximity_is_valid_200_body(self):
        from app.routes.fires import get_fire_correlation

        with patch.object(
            FireService, "get_fire_by_id", new_callable=AsyncMock,
            return_value=make_fire(8.0, 95.0),
        ), patch.object(
            FireCorrelationService,
            "_load_zones",
            new_callable=AsyncMock,
            return_value=[ZONE_HIGH],
        ):
            result = await get_fire_correlation("fd-far")
        self.assertEqual(result["relationship"], RELATIONSHIP_OUTSIDE)
        self.assertIsNone(result["nearestForest"])

    async def test_get_fire_correlation_invalid_coords_returns_422(self):
        from app.routes.fires import get_fire_correlation

        bad = FireDetection(
            fire_id="fd-bad", latitude=500.0, longitude=79.0,
            detected_at=datetime(2026, 8, 30, 8, 45, tzinfo=timezone.utc),
            created_at=datetime(2026, 8, 30, 8, 46, tzinfo=timezone.utc),
            source=NAGA,
        )
        with patch.object(
            FireService, "get_fire_by_id", new_callable=AsyncMock, return_value=bad
        ), patch.object(
            FireCorrelationService, "_load_zones", new_callable=AsyncMock, return_value=[]
        ):
            with self.assertRaises(HTTPException) as ctx:
                await get_fire_correlation("fd-bad")
            self.assertEqual(ctx.exception.status_code, 422)

    async def test_get_fire_correlations_bulk(self):
        from app.routes.fires import get_fire_correlations

        with patch.object(
            FireService, "list_fire_detections", new_callable=AsyncMock,
            return_value=[make_fire(12.99, 79.16), make_fire(8.0, 95.0)],
        ), patch.object(
            FireCorrelationService,
            "_load_zones",
            new_callable=AsyncMock,
            return_value=[ZONE_HIGH],
        ):
            results = await get_fire_correlations(limit=50)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["relationship"], RELATIONSHIP_NEAR)
        self.assertEqual(results[1]["relationship"], RELATIONSHIP_OUTSIDE)

    async def test_zone_model_validates_fixture_docs(self):
        # Fixture docs used above must parse into the authoritative Zone model.
        for doc in ALL_ZONES:
            zone = Zone.model_validate(doc)
            self.assertTrue(zone.name)


if __name__ == "__main__":
    unittest.main()