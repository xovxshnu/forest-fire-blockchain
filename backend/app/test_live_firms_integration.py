"""Phase 10 — Live NASA FIRMS read integration tests.

Unit tests only. Every external interaction is mocked at the transport
boundary (`FIRMSService._fetch_and_normalize` or `_http_get_json`): there are
never real FIRMS requests, real MongoDB writes, or real API keys. The chosen
mocking point is `_fetch_and_normalize` because that is the network boundary —
everything above it (area building, freshness/spatial filtering, capping,
confirmation feeding) is exercised honestly.
"""
import asyncio
import os
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app import config
from main import app
from app.models.fire_confirmation import FireConfirmationInput
from app.models.fire_detection import FireDetection
from app.services.firms_service import (
    FIRMSConfigError,
    FIRMSService,
    FIRMSTransportError,
    FIRMSValidationError,
    FIRMS_SOURCE,
)

NOW = datetime.now(timezone.utc)


def make_detection(
    lat: float,
    lng: float,
    detected_at: datetime,
    source_id: str,
    satellite: str = "N",
    instrument: str = "VIIRS",
    confidence: str = "high",
) -> FireDetection:
    return FireDetection(
        fire_id=f"fire-{source_id}",
        latitude=lat,
        longitude=lng,
        detected_at=detected_at,
        created_at=detected_at,
        satellite=satellite,
        instrument=instrument,
        confidence=confidence,
        source=FIRMS_SOURCE,
        source_id=source_id,
    )


def run(coro):
    return asyncio.run(coro)


class FIRMSConfigTests(unittest.TestCase):
    def test_firms_enabled_defaults_to_on(self):
        with patch.dict(os.environ, {"FIRMS_ENABLED": ""}, clear=False):
            self.assertTrue(config.get_firms_enabled())

    def test_firms_enabled_off_kill_switch(self):
        with patch.dict(os.environ, {"FIRMS_ENABLED": "false"}, clear=False):
            self.assertFalse(config.get_firms_enabled())
            self.assertFalse(config.firms_effective_enabled())

    def test_firms_effective_enabled_requires_key_and_flag(self):
        with patch.dict(
            os.environ, {"FIRMS_ENABLED": "true", "FIRMS_API_KEY": ""}, clear=False
        ):
            self.assertFalse(config.firms_effective_enabled())
        with patch.dict(
            os.environ,
            {"FIRMS_ENABLED": "true", "FIRMS_API_KEY": "dummy-key"},
            clear=False,
        ):
            self.assertTrue(config.firms_effective_enabled())

    def test_firms_config_getters_validate_ranges(self):
        with patch.dict(
            os.environ,
            {"FIRMS_TIMEOUT_SECONDS": "12.5", "FIRMS_MAX_RESULTS": "40", "FIRMS_MAX_AGE_HOURS": "36"},
            clear=False,
        ):
            self.assertEqual(config.get_firms_timeout_seconds(), 12.5)
            self.assertEqual(config.get_firms_max_results(), 40)
            self.assertEqual(config.get_firms_max_age_hours(), 36)
        with patch.dict(
            os.environ,
            {"FIRMS_TIMEOUT_SECONDS": "bogus", "FIRMS_MAX_RESULTS": "-5", "FIRMS_MAX_AGE_HOURS": "0"},
            clear=False,
        ):
            self.assertEqual(config.get_firms_timeout_seconds(), 30.0)
            self.assertEqual(config.get_firms_max_results(), 100)
            self.assertEqual(config.get_firms_max_age_hours(), 48.0)

    def test_config_status_is_extended_and_never_leaks_key(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": "secret-key"}, clear=False):
            status = FIRMSService.config_status()
        self.assertIn("enabled", status)
        self.assertIn("timeout_seconds", status)
        self.assertIn("max_results", status)
        self.assertIn("max_age_hours", status)
        self.assertIn("default_area", status)
        self.assertNotIn("secret-key", json_dumps(status))


def json_dumps(obj):
    import json

    return json.dumps(obj)


class FIRMSLiveFetchTests(unittest.TestCase):
    def setUp(self):
        self.valid = [
            make_detection(11.5, 78.5, NOW - timedelta(hours=1), "a1"),
            make_detection(11.6, 78.6, NOW - timedelta(hours=2), "a2"),
        ]
        self.env = patch.dict(
            os.environ,
            {"FIRMS_ENABLED": "true", "FIRMS_API_KEY": "dummy-key"},
            clear=False,
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_live_fetch_returns_ok_observations(self):
        with patch.object(
            FIRMSService, "_fetch_and_normalize", new=AsyncMock(return_value=([], self.valid, []))
        ):
            live = run(
                FIRMSService.fetch_live_observations(
                    west=76.0, south=8.0, east=80.5, north=13.5
                )
            )
        self.assertEqual(live["status"], "ok")
        self.assertEqual(live["count"], 2)
        self.assertEqual(live["staleOmitted"], 0)
        self.assertEqual(live["spatiallyFilteredOut"], 0)
        self.assertEqual(live["product"], "VIIRS_SNPP_NRT")
        self.assertIn("notice", live)

    def test_live_fetch_observation_metadata_for_product_and_age(self):
        with patch.object(
            FIRMSService, "_fetch_and_normalize", new=AsyncMock(return_value=([], self.valid, []))
        ):
            live = run(FIRMSService.fetch_live_observations(lat=11.5, lng=78.5, radius_km=50.0))
        obs = live["observations"][0]
        self.assertEqual(obs["product"], "VIIRS_SNPP_NRT")
        self.assertIn("detectionAgeHours", obs)
        self.assertNotEqual(obs["detectedAt"], live["retrievedAt"])

    def test_live_fetch_point_mode_filters_by_havesine_radius(self):
        near = make_detection(11.5, 78.5, NOW - timedelta(hours=1), "near")
        far = make_detection(30.0, 101.0, NOW - timedelta(hours=1), "far")
        with patch.object(
            FIRMSService, "_fetch_and_normalize", new=AsyncMock(return_value=([], [near, far], []))
        ):
            live = run(FIRMSService.fetch_live_observations(lat=11.5, lng=78.5, radius_km=50.0))
        self.assertEqual(live["count"], 1)
        self.assertEqual(live["spatiallyFilteredOut"], 1)
        self.assertEqual(live["observations"][0]["sourceId"], "near")

    def test_live_fetch_omits_stale_observations(self):
        stale = make_detection(11.5, 78.5, NOW - timedelta(hours=200), "stale")
        with patch.object(
            FIRMSService, "_fetch_and_normalize", new=AsyncMock(return_value=([], [stale], []))
        ):
            live = run(
                FIRMSService.fetch_live_observations(
                    west=76.0, south=8.0, east=80.5, north=13.5, max_age_hours=48.0
                )
            )
        self.assertEqual(live["count"], 0)
        self.assertEqual(live["staleOmitted"], 1)

    def test_live_fetch_caps_results_at_max_results(self):
        many = [
            make_detection(11.5, 78.5, NOW - timedelta(hours=1), f"cap{i}")
            for i in range(10)
        ]
        with patch.object(
            FIRMSService, "_fetch_and_normalize", new=AsyncMock(return_value=([], many, []))
        ):
            live = run(
                FIRMSService.fetch_live_observations(
                    west=76.0, south=8.0, east=80.5, north=13.5, max_results=3
                )
            )
        self.assertEqual(len(live["observations"]), 3)

    def test_live_fetch_tamil_nadu_default_bbox_query(self):
        with patch.object(
            FIRMSService, "_fetch_and_normalize", new=AsyncMock(return_value=([], self.valid, []))
        ) as mock_fetch:
            live = run(FIRMSService.fetch_live_observations())
        area = mock_fetch.await_args.kwargs["area"]
        west, south, east, north = (float(p) for p in area.split(","))
        self.assertAlmostEqual(west, 76.0)
        self.assertAlmostEqual(south, 8.0)
        self.assertAlmostEqual(east, 80.5)
        self.assertAlmostEqual(north, 13.5)
        self.assertEqual(live["query"]["source"], "VIIRS_SNPP_NRT")

    def test_live_fetch_inverted_bbox_is_rejected(self):
        with self.assertRaises(FIRMSValidationError):
            run(
                FIRMSService.fetch_live_observations(
                    west=80.5, south=8.0, east=76.0, north=13.5
                )
            )

    def test_live_fetch_invalid_source_is_rejected(self):
        with self.assertRaises(FIRMSValidationError):
            run(FIRMSService.fetch_live_observations(source="NOT_A_SOURCE"))

    def test_live_fetch_invalid_day_range_is_rejected(self):
        with self.assertRaises(FIRMSValidationError):
            run(FIRMSService.fetch_live_observations(day_range=0))
        with self.assertRaises(FIRMSValidationError):
            run(FIRMSService.fetch_live_observations(day_range=6))

    def test_live_fetch_point_mode_requires_radius(self):
        with self.assertRaises(FIRMSValidationError):
            run(FIRMSService.fetch_live_observations(lat=11.5, lng=78.5))

    def test_live_fetch_disabled_raises_config_error(self):
        with patch.dict(os.environ, {"FIRMS_ENABLED": "false"}, clear=False):
            with self.assertRaises(FIRMSConfigError) as ctx:
                run(FIRMSService.fetch_live_observations())
        self.assertIn("FIRMS_ENABLED is off", str(ctx.exception))

    def test_live_fetch_missing_key_raises_config_error_no_network(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": ""}, clear=False):
            with patch.object(
                FIRMSService, "_http_get_json", new=AsyncMock()
            ) as http:
                with self.assertRaises(FIRMSConfigError) as ctx:
                    run(FIRMSService.fetch_live_observations())
            self.assertIn("no API key", str(ctx.exception))
            self.assertNotIn("dummy-key", str(ctx.exception))
            http.assert_not_awaited()

    def test_live_fetch_transport_error_scrubs_key(self):
        secret_url = "https://firms.modaps.eosdis.nasa.gov/api/area/json/SECRET/area/x/y/1"
        with patch.object(
            FIRMSService,
            "build_request_url",
            return_value=f"{config.get_firms_base_url()}/json/SECRET/VIIRS_SNPP_NRT/76.0,8.0,80.5,13.5/1",
        ):
            with patch(
                "app.services.firms_service.urllib.request.urlopen",
                side_effect=urllib.error.URLError(secret_url),
            ):
                with self.assertRaises(FIRMSTransportError) as ctx:
                    FIRMSService._http_get_json(secret_url)
        self.assertIn("[REDACTED]", str(ctx.exception))
        self.assertNotIn("SECRET", str(ctx.exception))

    def test_live_fetch_transport_error_propagates_scrubbed(self):
        with patch.object(
            FIRMSService,
            "_fetch_and_normalize",
            new=AsyncMock(side_effect=FIRMSTransportError("FIRMS request failed: [REDACTED]")),
        ):
            with self.assertRaises(FIRMSTransportError) as ctx:
                run(FIRMSService.fetch_live_observations())
        self.assertIn("REDACTED", str(ctx.exception))

    def test_live_fetch_unknown_area_default_is_rejected(self):
        with patch.dict(
            os.environ,
            {"FIRMS_DEFAULT_AREA": "not-a-bbox"},
            clear=False,
        ):
            with self.assertRaises(FIRMSValidationError):
                run(FIRMSService.fetch_live_observations())


class FIRMSRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.key = {"FIRMS_ENABLED": "true", "FIRMS_API_KEY": "dummy-key"}

    def test_active_fires_missing_key_returns_honest_unavailable(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": ""}, clear=False):
            with patch.object(
                FIRMSService, "_fetch_and_normalize", new=AsyncMock()
            ) as http:
                resp = self.client.get("/firms/active-fires")
            http.assert_not_awaited()
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "unavailable")
        self.assertIn("no API key", body["reason"])

    def test_active_fires_disabled_returns_honest_unavailable(self):
        with patch.dict(os.environ, {"FIRMS_ENABLED": "false"}, clear=False):
            resp = self.client.get("/firms/active-fires")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "unavailable")

    def test_active_fires_invalid_source_is_422(self):
        with patch.dict(os.environ, self.key, clear=False):
            resp = self.client.get("/firms/active-fires", params={"source": "NOPE"})
        self.assertEqual(resp.status_code, 422)

    def test_active_fires_missing_lng_for_point_is_422(self):
        with patch.dict(os.environ, self.key, clear=False):
            resp = self.client.get("/firms/active-fires", params={"lat": "11.5"})
        self.assertEqual(resp.status_code, 422)

    def test_active_fires_ok_with_fresh_observations(self):
        valid = [make_detection(11.5, 78.5, NOW - timedelta(hours=1), "r1")]
        with patch.dict(os.environ, self.key, clear=False):
            with patch.object(
                FIRMSService,
                "_fetch_and_normalize",
                new=AsyncMock(return_value=([], valid, [])),
            ):
                resp = self.client.get("/firms/active-fires")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["count"], 1)

    def test_active_fires_transport_error_is_unavailable_not_500(self):
        with patch.dict(os.environ, self.key, clear=False):
            with patch.object(
                FIRMSService,
                "_fetch_and_normalize",
                new=AsyncMock(side_effect=FIRMSTransportError("FIRMS request failed: [REDACTED]")),
            ):
                resp = self.client.get("/firms/active-fires")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "unavailable")
        self.assertIn("REDACTED", body["reason"])
        self.assertNotIn("dummy-key", resp.text)

    def test_capability_never_leaks_key(self):
        with patch.dict(os.environ, self.key, clear=False):
            resp = self.client.get("/firms/capability")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertNotIn("dummy-key", json_dumps(body))
        self.assertIn("default_area", body)


class FIRMSConfirmationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.key = patch.dict(
            os.environ,
            {"FIRMS_ENABLED": "true", "FIRMS_API_KEY": "dummy-key"},
            clear=False,
        )
        self.key.start()

    def tearDown(self):
        self.key.stop()

    def _input(self, **kwargs):
        base = dict(
            latitude=11.5,
            longitude=78.5,
            event_time=NOW - timedelta(hours=1),
            cnn_result={"status": "FIRE", "confidence": 0.9},
            bilstm_result={"status": "UNAVAILABLE"},
        )
        base.update(kwargs)
        return FireConfirmationInput(**base)

    def test_confirmation_with_live_firms_and_cnn_confirms_fire(self):
        from app.services.confirmation_service import confirm_fire

        valid = [make_detection(11.5, 78.5, NOW - timedelta(hours=1), "c1")]
        with patch.object(
            FIRMSService, "_fetch_and_normalize", new=AsyncMock(return_value=([], valid, []))
        ):
            result = run(confirm_fire(self._input(use_live_firms=True)))
        self.assertEqual(result.verdict, "CONFIRMED")
        self.assertEqual(result.reason_code, "MULTI_SOURCE_CURRENT_EVIDENCE")
        self.assertIsNotNone(result.satellite)
        self.assertTrue(result.satellite.live)
        self.assertEqual(result.satellite.product, "VIIRS_SNPP_NRT")
        self.assertIsNotNone(result.satellite.retrieved_at)
        self.assertEqual(result.satellite.status, "FRESH_NEAR")

    def test_confirmation_live_firms_failure_degrades_to_unavailable(self):
        from app.services.confirmation_service import confirm_fire

        with patch.object(
            FIRMSService,
            "_fetch_and_normalize",
            new=AsyncMock(side_effect=FIRMSTransportError("upstream broken")),
        ):
            result = run(confirm_fire(self._input(use_live_firms=True)))
        self.assertIsNotNone(result.satellite)
        self.assertEqual(result.satellite.status, "UNAVAILABLE")
        # FIRMS never determines the verdict; image alone yields NEEDS_CONFIRMATION.
        self.assertEqual(result.verdict, "NEEDS_CONFIRMATION")
        self.assertIn("upstream broken", result.satellite.explanation)

    def test_confirmation_without_live_flag_keeps_legacy_none_block(self):
        from app.services.confirmation_service import confirm_fire

        with patch.object(
            FIRMSService, "_fetch_and_normalize", new=AsyncMock()
        ) as http:
            result = run(confirm_fire(self._input(use_live_firms=False)))
            http.assert_not_awaited()
        self.assertIsNone(result.satellite)

    def test_confirmation_live_firms_empty_returns_none_state(self):
        from app.services.confirmation_service import confirm_fire

        with patch.object(
            FIRMSService, "_fetch_and_normalize", new=AsyncMock(return_value=([], [], []))
        ):
            result = run(confirm_fire(self._input(use_live_firms=True)))
        self.assertIsNotNone(result.satellite)
        self.assertEqual(result.satellite.status, "NONE")
        self.assertTrue(result.satellite.live)


if __name__ == "__main__":
    unittest.main()