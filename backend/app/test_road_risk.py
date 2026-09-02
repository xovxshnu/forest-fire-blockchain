"""Phase 8 — road risk / temporary closure recommendation tests.

Covers the required scenarios:
  1. road inside the danger polygon     → ROAD_AT_RISK / CLOSURE_RECOMMENDED
  2. road crossing the polygon          → ROAD_AT_RISK / CLOSURE_RECOMMENDED
  3. road touching the polygon boundary → ROAD_AT_RISK / CLOSURE_RECOMMENDED
  4. road fully outside                 → NO_CURRENT_ROAD_RISK / NO_RECOMMENDATION
  5. road within safety buffer          → MONITOR / MONITOR
  6. road beyond safety buffer          → NO_CURRENT_ROAD_RISK / NO_RECOMMENDATION
  7. invalid danger polygon             → GeofencingError (route maps to 422)
  8. invalid road geometry              → per-road INVALID (honest partial)
  9. missing road data                  → NO_ROAD_DATA (never fabricated)
 10. multiple roads                     → every road classified
 11. determinism                        → identical requests, identical output
 12. emergency-access road at risk      → warning surfaced, never an override
 13. not an official closure order      → disclaimer everywhere it claims
 14. Phase-4 polygon compatibility      → predict_spread output consumed directly
 15. Phase 1-7 regression               → geofencing + dispatch smoke still pass

All geometry assertions are decision-support tolerances (short segments,
haversine/nearest-point estimates), matching the documented precision of the
service. No DB, no network, no external road data — hermetic by design.
"""
import unittest
from datetime import datetime, timezone

from fastapi import HTTPException

from app.models.fire_spread import SpreadInput
from app.models.road_risk import (
    RECOMMENDATION_CLOSURE,
    RECOMMENDATION_MONITOR,
    RISK_STATUS_AT_RISK,
    RISK_STATUS_MONITOR,
    RISK_STATUS_NO_RISK,
    ROAD_STATUS_EVALUATED,
    ROAD_STATUS_INVALID,
    TOP_STATUS_INVALID,
    TOP_STATUS_NO_ROAD_DATA,
    TOP_STATUS_OK,
    RoadInput,
    RoadRiskInput,
    RoadRiskResponse,
)
from app.routes.road_risk import evaluate_road_risk
from app.services.confirmation_service import VERDICT_CONFIRMED, VERDICT_FUTURE_RISK
from app.services.geofencing_service import GeofencingError, validate_polygon
from app.services.road_risk_service import DemoRoadDataProvider, RoadRiskService
from app.services.spread_service import predict_spread

# Danger polygon: a 0.10° x 0.10° square (≈11 km a side) around (11.05, 76.95).
POLY = {
    "type": "Polygon",
    "coordinates": [
        [
            [76.90, 11.00],
            [77.00, 11.00],
            [77.00, 11.10],
            [76.90, 11.10],
            [76.90, 11.00],
        ]
    ],
}

# 1 km ≈ 0.011° lng / 0.009° lat at ~11°N. Buffer default is 1.0 km.
BUFFER = 1.0


def line_road(road_id, nodes, **kwargs):
    return RoadInput(
        road_id=road_id,
        road_name=kwargs.pop("road_name", f"Road {road_id}"),
        geometry={"type": "LineString", "coordinates": nodes},
        **kwargs,
    )


def point_road(road_id, node, **kwargs):
    return RoadInput(
        road_id=road_id,
        road_name=kwargs.pop("road_name", f"Road {road_id}"),
        geometry={"type": "Point", "coordinates": node},
        **kwargs,
    )


def evaluate(roads=None, polygon=POLY, **kw):
    return RoadRiskService().evaluate(RoadRiskInput(danger_zone_polygon=polygon, roads=roads, **kw))


class RoadRiskBasicTests(unittest.TestCase):
    """Synchronous geometry/policy scenarios (hermetic, no DB)."""

    def test_01_road_inside_polygon_at_risk_closure(self):
        resp = evaluate([line_road("r-inside", [[76.94, 11.04], [76.96, 11.05]])])
        self.assertEqual(resp.status, TOP_STATUS_OK)
        result = resp.results[0]
        self.assertEqual(result.road_status, ROAD_STATUS_EVALUATED)
        self.assertEqual(result.risk_status, RISK_STATUS_AT_RISK)
        self.assertEqual(result.closure_recommendation, RECOMMENDATION_CLOSURE)
        self.assertTrue(result.intersects_danger_zone)
        self.assertEqual(result.distance_to_danger_zone_km, 0.0)
        self.assertIn("decision-support", result.reason.lower())

    def test_02_road_crossing_polygon_at_risk_closure(self):
        resp = evaluate([line_road("r-cross", [[76.88, 11.05], [77.02, 11.05]])])
        result = resp.results[0]
        self.assertEqual(result.risk_status, RISK_STATUS_AT_RISK)
        self.assertEqual(result.closure_recommendation, RECOMMENDATION_CLOSURE)
        self.assertTrue(result.intersects_danger_zone)
        self.assertEqual(result.distance_to_danger_zone_km, 0.0)

    def test_03_road_touching_boundary_at_risk(self):
        resp = evaluate([line_road("r-touch", [[76.90, 11.05], [76.90, 11.06]])])
        result = resp.results[0]
        self.assertEqual(result.risk_status, RISK_STATUS_AT_RISK)
        self.assertEqual(result.closure_recommendation, RECOMMENDATION_CLOSURE)
        self.assertTrue(result.intersects_danger_zone)

    def test_04_road_fully_outside_no_risk(self):
        resp = evaluate([line_road("r-far", [[77.30, 11.40], [77.32, 11.42]])])
        result = resp.results[0]
        self.assertEqual(result.risk_status, RISK_STATUS_NO_RISK)
        self.assertEqual(result.closure_recommendation, "NO_RECOMMENDATION")
        self.assertFalse(result.intersects_danger_zone)
        self.assertGreater(result.distance_to_danger_zone_km, 25.0)

    def test_05_road_within_buffer_monitor(self):
        # 0.006° north of the top edge (11.10) ≈ 0.66 km < buffer (1.0 km).
        resp = evaluate([line_road("r-buffer", [[76.94, 11.106], [76.97, 11.106]])])
        result = resp.results[0]
        self.assertEqual(result.risk_status, RISK_STATUS_MONITOR)
        self.assertEqual(result.closure_recommendation, RECOMMENDATION_MONITOR)
        self.assertFalse(result.intersects_danger_zone)
        self.assertGreater(result.distance_to_danger_zone_km, 0.0)
        self.assertLessEqual(result.distance_to_danger_zone_km, BUFFER)

    def test_06_road_beyond_buffer_no_risk(self):
        # 0.05° north of the top edge ≈ 5.5 km > buffer (1.0 km).
        resp = evaluate([line_road("r-beyond", [[76.94, 11.15], [76.97, 11.15]])])
        result = resp.results[0]
        self.assertEqual(result.risk_status, RISK_STATUS_NO_RISK)
        self.assertEqual(result.closure_recommendation, "NO_RECOMMENDATION")
        self.assertFalse(result.intersects_danger_zone)
        self.assertGreater(result.distance_to_danger_zone_km, BUFFER)

    def test_07_invalid_danger_polygon_rejected(self):
        bad = {"type": "Polygon", "coordinates": [[[76.90, 11.00], [77.00, 11.00]]]}
        with self.assertRaises(GeofencingError):
            evaluate([line_road("r", [[76.94, 11.04], [76.96, 11.05]])], polygon=bad)
        not_closed = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]}
        with self.assertRaises(GeofencingError):
            evaluate([line_road("r", [[0.5, 0.5], [0.6, 0.6]])], polygon=not_closed)

    def test_08_invalid_road_geometry_reported_per_road(self):
        broken = RoadInput(
            road_id="r-broken",
            geometry={"type": "LineString", "coordinates": [[76.94, 11.04]]},
        )
        good = line_road("r-good", [[76.94, 11.04], [76.96, 11.05]])
        resp = evaluate([broken, good])
        self.assertEqual(resp.status, TOP_STATUS_OK)
        self.assertEqual(resp.invalid_count, 1)
        broken_result = next(r for r in resp.results if r.road_id == "r-broken")
        self.assertEqual(broken_result.road_status, ROAD_STATUS_INVALID)
        self.assertIn("at least 2 positions", broken_result.reason)
        good_result = next(r for r in resp.results if r.road_id == "r-good")
        self.assertEqual(good_result.road_status, ROAD_STATUS_EVALUATED)
        self.assertEqual(good_result.risk_status, RISK_STATUS_AT_RISK)

        unsupported = RoadInput(
            road_id="r-pointless",
            geometry={"type": "Polygon", "coordinates": [[[0, 0]]]},
        )
        resp = evaluate([unsupported])
        self.assertEqual(resp.status, TOP_STATUS_INVALID)
        self.assertEqual(resp.results[0].road_status, ROAD_STATUS_INVALID)

    def test_09_missing_road_data_honest_no_road_data(self):
        resp = evaluate(roads=None)
        self.assertEqual(resp.status, TOP_STATUS_NO_ROAD_DATA)
        self.assertEqual(resp.total_evaluated, 0)
        self.assertEqual(resp.results, [])
        self.assertTrue(any("No road data" in w for w in resp.warnings))

        resp = evaluate(roads=None, road_data_reference="unknown-provider-x")
        self.assertEqual(resp.status, TOP_STATUS_NO_ROAD_DATA)

    def test_10_multiple_roads_all_classified(self):
        roads = [
            line_road("r1", [[76.94, 11.04], [76.96, 11.05]]),
            line_road("r2", [[76.88, 11.05], [77.02, 11.05]]),
            line_road("r3", [[76.94, 11.106], [76.97, 11.106]]),
            line_road("r4", [[77.30, 11.40], [77.32, 11.42]]),
            point_road("r5", [76.95, 11.05]),
        ]
        resp = evaluate(roads)
        self.assertEqual(resp.status, TOP_STATUS_OK)
        self.assertEqual(len(resp.results), 5)
        self.assertEqual(resp.total_evaluated, 5)
        statuses = {r.risk_status for r in resp.results}
        self.assertEqual(statuses, {RISK_STATUS_AT_RISK, RISK_STATUS_MONITOR, RISK_STATUS_NO_RISK})
        at_risk = [r for r in resp.results if r.risk_status == RISK_STATUS_AT_RISK]
        self.assertEqual(len(at_risk), 3)

    def test_11_determinism_identical_output(self):
        roads = [
            line_road("r1", [[76.94, 11.04], [76.96, 11.05]]),
            line_road("r2", [[76.94, 11.106], [76.97, 11.106]]),
            line_road("r3", [[77.30, 11.40], [77.32, 11.42]]),
        ]
        first = evaluate(roads, confirmation_verdict=VERDICT_CONFIRMED)
        second = evaluate(roads, confirmation_verdict=VERDICT_CONFIRMED)
        self.assertEqual(first.model_dump(), second.model_dump())

    def test_12_emergency_access_road_at_risk_warning(self):
        emergency = line_road(
            "r-em",
            [[76.94, 11.04], [76.96, 11.05]],
            emergency_access_related=True,
        )
        resp = evaluate([emergency])
        result = resp.results[0]
        self.assertEqual(result.risk_status, RISK_STATUS_AT_RISK)
        self.assertTrue(result.emergency_access_warning)
        self.assertTrue(any("emergency" in w.lower() for w in result.warnings))
        self.assertEqual(result.closure_recommendation, RECOMMENDATION_CLOSURE)

        safe = line_road(
            "r-safe",
            [[77.30, 11.40], [77.32, 11.42]],
            emergency_access_related=True,
        )
        safe_result = evaluate([safe]).results[0]
        self.assertFalse(safe_result.emergency_access_warning)

    def test_13_decision_support_not_official_closure(self):
        roads = [
            line_road("r1", [[76.94, 11.04], [76.96, 11.05]]),
            line_road("r2", [[76.94, 11.106], [76.97, 11.106]]),
            line_road("r3", [[77.30, 11.40], [77.32, 11.42]]),
        ]
        resp = evaluate(roads)
        self.assertIn("not an official closure order", resp.notice)
        for result in resp.results:
            self.assertNotIn("officially closed", result.reason.lower())
            self.assertNotIn("legally", result.reason.lower())
        self.assertEqual(resp.policy_version, "road-risk-policy-v1")

    def test_14_phase4_polygon_consumed_directly(self):
        spread = predict_spread(
            SpreadInput(
                latitude=11.0,
                longitude=77.0,
                elapsed_hours=2.0,
                wind_speed_kmh=0.0,
                vegetation="Dry",
            ),
            now=datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc),
        )
        ring = spread.danger_zone_polygon["coordinates"][0][:-1]
        lngs = [p[0] for p in ring]
        lats = [p[1] for p in ring]
        mid_lat = (min(lats) + max(lats)) / 2.0
        crossing = line_road("r-phase4", [[min(lngs), mid_lat], [max(lngs), mid_lat]])
        resp = evaluate([crossing], polygon=spread.danger_zone_polygon, fire_id="fd-4")
        self.assertEqual(resp.status, TOP_STATUS_OK)
        result = resp.results[0]
        self.assertEqual(result.risk_status, RISK_STATUS_AT_RISK)
        self.assertEqual(result.closure_recommendation, RECOMMENDATION_CLOSURE)
        self.assertEqual(resp.fire_id, "fd-4")

    def test_15_phase_1_to_7_regression_smoke(self):
        spread = predict_spread(
            SpreadInput(
                latitude=11.0,
                longitude=77.0,
                elapsed_hours=1.0,
                wind_speed_kmh=0.0,
            ),
            now=datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc),
        )
        validated = validate_polygon(spread.danger_zone_polygon)
        self.assertEqual(validated["type"], "Polygon")
        self.assertEqual(len(validated["coordinates"][0]), 33)
        ring = validated["coordinates"][0][:-1]
        self.assertTrue(all(len(p) == 2 for p in ring))

        verdict_roads = evaluate(
            [line_road("r1", [[76.94, 11.04], [76.96, 11.05]])],
            confirmation_verdict=VERDICT_FUTURE_RISK,
        )
        self.assertEqual(verdict_roads.status, TOP_STATUS_OK)
        self.assertTrue(any("predictive" in w.lower() for w in verdict_roads.warnings))
        self.assertEqual(verdict_roads.results[0].risk_status, RISK_STATUS_AT_RISK)


class RoadRiskDemoProviderTests(unittest.TestCase):
    def test_demo_provider_roads_are_labelled_demo(self):
        roads = DemoRoadDataProvider().resolve()
        self.assertEqual(len(roads), 3)
        self.assertTrue(all(r["isDemo"] for r in roads))
        self.assertTrue(all("DEMONSTRATION DATA" in r["source"] for r in roads))

    def test_demo_reference_evaluated_and_labelled(self):
        resp = evaluate(roads=None, road_data_reference="demo")
        self.assertEqual(resp.status, TOP_STATUS_OK)
        self.assertEqual(len(resp.results), 3)
        self.assertTrue(all(r.is_demo for r in resp.results))
        self.assertTrue(any("DEMONSTRATION DATA" in w for w in resp.results[0].warnings))
        self.assertTrue(any("DEMONSTRATION DATA" in w for w in resp.warnings))
        demo01 = next(r for r in resp.results if r.road_id == "DEMO-ROAD-01")
        self.assertTrue(demo01.emergency_access_warning)

    def test_custom_buffer_km_respected(self):
        resp = evaluate(
            [line_road("r", [[76.94, 11.15], [76.97, 11.15]])],
            buffer_km=10.0,
        )
        result = resp.results[0]
        self.assertEqual(result.risk_status, RISK_STATUS_MONITOR)
        self.assertEqual(resp.buffer_km, 10.0)


class RoadRiskApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_route_evaluate_ok(self):
        resp = await evaluate_road_risk(
            RoadRiskInput(
                danger_zone_polygon=POLY,
                roads=[line_road("r1", [[76.94, 11.04], [76.96, 11.05]])],
                incident_id="inc-8",
            )
        )
        self.assertIsInstance(resp, RoadRiskResponse)
        self.assertEqual(resp.status, TOP_STATUS_OK)
        self.assertEqual(resp.incident_id, "inc-8")

    async def test_route_invalid_polygon_422(self):
        bad = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1]]]}
        with self.assertRaises(HTTPException) as ctx:
            await evaluate_road_risk(
                RoadRiskInput(danger_zone_polygon=bad, roads=[line_road("r", [[0.5, 0.5], [0.6, 0.6]])])
            )
        self.assertEqual(ctx.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()