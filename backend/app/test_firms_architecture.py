"""Phase 5 Step 14.1 — NASA FIRMS architecture foundation tests.

Unit tests only. No real FIRMS requests, no real MongoDB inserts, no real
Ethereum transactions. External FIRMS traffic and DB writes are always
mocked. The project's approach "mocked DB + direct handler calls" is reused.
"""
import asyncio
import json
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

from app import config
from app.config import DEFAULT_FIRMS_BASE_URL, get_firms_api_key, get_firms_base_url
from app.models.fire_detection import FireDetection
from app.services import firms_service
from app.services.firms_service import (
    DEFAULT_FIRMS_AREA,
    FIRMSConfigError,
    FIRMSTransportError,
    FIRMSValidationError,
    FIRMSService,
    FIRMS_SOURCE,
)
from app.services.fire_service import FireService

VALID_ROW = {
    "latitude": "12.9716",
    "longitude": "79.1588",
    "bright_ti4": "315.2",
    "acq_date": "2026-08-30",
    "acq_time": "0845",
    "satellite": "N",
    "instrument": "VIIRS",
    "confidence": "82",
    "version": "2.0NRT",
    "frp": "45.0",
    "daynight": "D",
}


class FIRMSConfigTests(unittest.TestCase):
    def test_firms_api_key_reads_from_environment(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": "abc123"}, clear=False):
            self.assertEqual(get_firms_api_key(), "abc123")
            self.assertTrue(config.firms_configured())

    def test_firms_api_key_missing_is_not_configured(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": "   "}, clear=False):
            self.assertIsNone(get_firms_api_key())
            self.assertFalse(config.firms_configured())

    def test_firms_base_url_defaults_to_official_nasa_endpoint(self):
        with patch.dict(os.environ, {"FIRMS_BASE_URL": ""}, clear=False):
            self.assertEqual(
                get_firms_base_url(),
                "https://firms.modaps.eosdis.nasa.gov/api/area",
            )
            self.assertEqual(get_firms_base_url(), DEFAULT_FIRMS_BASE_URL)

    def test_firms_base_url_overridable(self):
        with patch.dict(os.environ, {"FIRMS_BASE_URL": "https://example.test/api/"}, clear=False):
            self.assertEqual(get_firms_base_url(), "https://example.test/api")

    def test_config_status_never_exposes_api_key(self):
        secret = "SHOULD_NEVER_LEAK_987"
        with patch.dict(os.environ, {"FIRMS_API_KEY": secret}, clear=False):
            status = FIRMSService.config_status()
            status_text = json.dumps(status) + repr(status)
            self.assertNotIn(secret, status_text)
            self.assertTrue(status["configured"])
            self.assertNotIn("key", status)


class FireDetectionModelTests(unittest.TestCase):
    def test_camel_serialization(self):
        detection = FireDetection(
            fire_id="fd-1",
            latitude=12.9716,
            longitude=79.1588,
            detected_at=datetime(2026, 8, 30, 8, 45, tzinfo=timezone.utc),
            created_at=datetime(2026, 8, 30, 8, 50, tzinfo=timezone.utc),
            source="NASA FIRMS",
            source_id="abc123",
            satellite="VIIRS",
            instrument="SNPP",
        )
        payload = detection.model_dump(by_alias=True, mode="json")
        self.assertEqual(payload["fireId"], "fd-1")
        self.assertTrue(str(payload["detectedAt"]).startswith("2026-08-30T08:45:00"))
        self.assertEqual(payload["sourceId"], "abc123")
        self.assertEqual(payload["source"], "NASA FIRMS")
        self.assertIn("latitude", payload)
        self.assertIn("longitude", payload)
        self.assertIn("confidence", payload)
        self.assertIn("brightness", payload)
        self.assertIn("createdAt", payload)

    def test_camel_input_accepted(self):
        detection = FireDetection.model_validate(
            {
                "fireId": "fd-2",
                "latitude": 10.0,
                "longitude": 76.0,
                "detectedAt": "2026-08-30T08:45:00Z",
                "createdAt": "2026-08-30T08:50:00Z",
                "source": "NASA FIRMS",
                "sourceId": "abc",
            }
        )
        self.assertEqual(detection.fire_id, "fd-2")
        self.assertEqual(detection.source_id, "abc")

    def test_missing_required_fields_rejected(self):
        with self.assertRaises(ValidationError):
            FireDetection(latitude=12.0, longitude=79.0)


class FIRMSNormalizationTests(unittest.TestCase):
    def test_normalize_valid_row(self):
        detection = FIRMSService.normalize_detection(VALID_ROW)
        self.assertAlmostEqual(detection.latitude, 12.9716)
        self.assertAlmostEqual(detection.longitude, 79.1588)
        self.assertEqual(
            detection.detected_at,
            datetime(2026, 8, 30, 8, 45, tzinfo=timezone.utc),
        )
        self.assertEqual(detection.brightness, 315.2)
        self.assertEqual(detection.satellite, "N")
        self.assertEqual(detection.instrument, "VIIRS")
        self.assertEqual(detection.confidence, "82")
        self.assertEqual(detection.source, FIRMS_SOURCE)
        self.assertTrue(detection.source_id)
        self.assertEqual(detection.location, {"type": "Point", "coordinates": [79.1588, 12.9716]})

    def test_normalize_rejects_invalid_rows(self):
        missing_acq = dict(VALID_ROW)
        missing_acq.pop("acq_date")
        with self.assertRaises(FIRMSValidationError):
            FIRMSService.normalize_detection(missing_acq)

        bad_lat = dict(VALID_ROW, latitude="999")
        with self.assertRaises(FIRMSValidationError):
            FIRMSService.normalize_detection(bad_lat)

        bad_coords = dict(VALID_ROW, latitude="abc")
        with self.assertRaises(FIRMSValidationError):
            FIRMSService.normalize_detection(bad_coords)

        bad_time = dict(VALID_ROW, acq_time="notime")
        with self.assertRaises(FIRMSValidationError):
            FIRMSService.normalize_detection(bad_time)

    def test_source_id_deterministic_but_fire_id_unique(self):
        first = FIRMSService.normalize_detection(VALID_ROW)
        second = FIRMSService.normalize_detection(VALID_ROW)
        self.assertEqual(first.source_id, second.source_id)
        self.assertNotEqual(first.fire_id, second.fire_id)

    def test_deduplication_removes_repeats(self):
        detections = [
            FIRMSService.normalize_detection(VALID_ROW),
            FIRMSService.normalize_detection(VALID_ROW),
        ]
        unique = FIRMSService.deduplicate(detections)
        self.assertEqual(len(unique), 1)


class FIRMSRequestTests(unittest.TestCase):
    def test_fetch_without_key_raises_config_error(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": ""}, clear=False):
            with self.assertRaises(FIRMSConfigError):
                asyncio.run(FIRMSService.fetch_fire_detections())

    def test_build_request_url_shape(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": "mapkey", "FIRMS_BASE_URL": ""}, clear=False):
            url = FIRMSService.build_request_url(
                area="world", source="VIIRS_SNPP_NRT", day_range=2
            )
            self.assertEqual(
                url,
                f"{DEFAULT_FIRMS_BASE_URL}/json/mapkey/VIIRS_SNPP_NRT/world/2",
            )

    def test_build_request_url_rejects_invalid_parameters(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": "mapkey"}, clear=False):
            with self.assertRaises(FIRMSValidationError):
                FIRMSService.build_request_url(source="NOT_A_SOURCE")
            with self.assertRaises(FIRMSValidationError):
                FIRMSService.build_request_url(day_range=7)
            with self.assertRaises(FIRMSValidationError):
                FIRMSService.build_request_url(area="")

    def test_save_detections_inserts_only_new(self):
        detection = FIRMSService.normalize_detection(VALID_ROW)

        # Row already persisted (sourceId present) → nothing inserted.
        mock_db = MagicMock()
        existing_cursor = AsyncMock()
        existing_cursor.to_list.return_value = [{"sourceId": detection.source_id}]
        mock_db.fire_detections.find.return_value = existing_cursor
        mock_db.fire_detections.insert_many = AsyncMock()

        with patch("app.services.firms_service.get_database", return_value=mock_db):
            inserted = asyncio.run(FIRMSService.save_detections([detection]))

        self.assertEqual(inserted, 0)
        mock_db.fire_detections.insert_many.assert_not_awaited()

        # Fresh row → inserted once with camelCase payload keys.
        fresh_db = MagicMock()
        empty_cursor = AsyncMock()
        empty_cursor.to_list.return_value = []
        fresh_db.fire_detections.find.return_value = empty_cursor
        fresh_db.fire_detections.insert_many = AsyncMock(
            return_value=MagicMock(inserted_count=1)
        )

        with patch("app.services.firms_service.get_database", return_value=fresh_db):
            inserted = asyncio.run(FIRMSService.save_detections([detection]))

        self.assertEqual(inserted, 1)
        fresh_db.fire_detections.insert_many.assert_awaited_once()
        row = fresh_db.fire_detections.insert_many.call_args.args[0][0]
        self.assertEqual(row["sourceId"], detection.source_id)
        self.assertEqual(row["fireId"], detection.fire_id)


class FireRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_fires_returns_empty_list(self):
        with patch.object(
            FireService, "list_fire_detections", new_callable=AsyncMock, return_value=[]
        ):
            from app.routes.fires import get_fires

            result = await get_fires()
            self.assertEqual(result, [])

    async def test_get_fire_not_found_raises_404(self):
        from fastapi import HTTPException
        from app.routes.fires import get_fire

        with patch.object(
            FireService, "get_fire_by_id", new_callable=AsyncMock, return_value=None
        ):
            with self.assertRaises(HTTPException) as ctx:
                await get_fire("does-not-exist")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_get_fires_rejects_invalid_datetime(self):
        from fastapi import HTTPException
        from app.routes.fires import get_fires

        with patch.object(FireService, "list_fire_detections", new_callable=AsyncMock):
            with self.assertRaises(HTTPException) as ctx:
                await get_fires(start="not-a-date")
            self.assertEqual(ctx.exception.status_code, 422)

    async def test_nearby_passes_query_to_service(self):
        from app.routes.fires import get_nearby_fires

        with patch.object(
            FireService, "get_nearby_fires", new_callable=AsyncMock, return_value=[]
        ) as mock_nearby:
            result = await get_nearby_fires(lat=12.9, lng=79.1, radius_km=25, limit=50)
            self.assertEqual(result, [])
            mock_nearby.assert_awaited_once_with(12.9, 79.1, 25, 50)


class FIRMSIngestionPipelineTests(unittest.IsolatedAsyncioTestCase):
    """Phase 5 Step 14.2 — live ingestion pipeline. Every FIRMS HTTP request
    and DB write is mocked; no real key, traffic or transactions."""

    async def test_fetch_skips_malformed_rows_without_crashing(self):
        bad_lat = dict(VALID_ROW, latitude="999")
        bad_time = dict(VALID_ROW, acq_time="notime")
        rows = [VALID_ROW, bad_lat, bad_time]
        with patch.dict(os.environ, {"FIRMS_API_KEY": "mapkey"}, clear=False), patch.object(
            FIRMSService, "_http_get_json", return_value=rows
        ):
            detections = await FIRMSService.fetch_fire_detections()
        self.assertEqual(len(detections), 1)
        self.assertEqual(detections[0].source, FIRMS_SOURCE)

    async def test_fetch_empty_response_returns_empty(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": "mapkey"}, clear=False), patch.object(
            FIRMSService, "_http_get_json", return_value=[]
        ):
            self.assertEqual(await FIRMSService.fetch_fire_detections(), [])

    async def test_fetch_data_wrapped_empty_payload_returns_empty(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": "mapkey"}, clear=False), patch.object(
            FIRMSService, "_http_get_json", return_value={"data": []}
        ):
            self.assertEqual(await FIRMSService.fetch_fire_detections(), [])

    async def test_fetch_transport_failure_propagates(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": "mapkey"}, clear=False), patch.object(
            FIRMSService,
            "_http_get_json",
            side_effect=FIRMSTransportError("FIRMS request failed"),
        ):
            with self.assertRaises(FIRMSTransportError):
                await FIRMSService.fetch_fire_detections()

    async def test_ingest_summary_counts_with_mocked_fetch_and_save(self):
        bad_lat = dict(VALID_ROW, latitude="999")
        second = dict(VALID_ROW, longitude="79.1589")
        keyed_url = "https://firms.modaps.eosdis.nasa.gov/api/area/json/mapkey/VIIRS_SNPP_NRT/76.0,8.0,80.5,13.5/1"
        with patch.dict(os.environ, {"FIRMS_API_KEY": "mapkey"}, clear=False), patch.object(
            FIRMSService, "_http_get_json", return_value=[VALID_ROW, bad_lat, second]
        ) as get, patch.object(
            FIRMSService, "save_detections", new_callable=AsyncMock, return_value=2
        ) as save:
            summary = await FIRMSService.ingest(
                area=DEFAULT_FIRMS_AREA, source="VIIRS_SNPP_NRT", day_range=1
            )
        self.assertEqual(summary["received"], 3)
        self.assertEqual(summary["valid"], 2)
        self.assertEqual(summary["rejected"], 1)
        self.assertEqual(summary["new_records"], 2)
        self.assertEqual(summary["already_existing"], 0)
        self.assertEqual(summary["duplicates"], 0)
        text = json.dumps(summary)
        self.assertNotIn("mapkey", text)
        self.assertNotIn(keyed_url, text)
        self.assertNotIn(get.call_args.args[0], text)
        save.assert_awaited()

    async def test_ingest_reports_duplicates_on_reingestion(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": "mapkey"}, clear=False), patch.object(
            FIRMSService, "_http_get_json", return_value=[VALID_ROW]
        ) as get, patch.object(
            FIRMSService, "save_detections", new_callable=AsyncMock, return_value=0
        ) as save:
            summary = await FIRMSService.ingest(area=DEFAULT_FIRMS_AREA)
        self.assertEqual(summary["received"], 1)
        self.assertEqual(summary["valid"], 1)
        self.assertEqual(summary["rejected"], 0)
        self.assertEqual(summary["new_records"], 0)
        self.assertEqual(summary["already_existing"], 1)
        self.assertEqual(summary["duplicates"], 1)
        self.assertNotIn("mapkey", json.dumps(summary))
        self.assertNotIn(get.call_args.args[0], json.dumps(summary))
        save.assert_awaited()

    async def test_ingest_without_key_raises_config_error(self):
        with patch.dict(os.environ, {"FIRMS_API_KEY": ""}, clear=False):
            with self.assertRaises(FIRMSConfigError):
                await FIRMSService.ingest()

    async def test_transport_error_message_strips_keyed_url(self):
        from urllib.error import URLError

        secret = "TOP_SECRET_KEY_ZZZ99"
        with patch.dict(os.environ, {"FIRMS_API_KEY": secret}, clear=False):
            url = FIRMSService.build_request_url(area="world")
            self.assertIn(secret, url)
            with patch(
                "urllib.request.urlopen",
                side_effect=URLError(f"HTTP Error 401: {url}"),
            ):
                with self.assertRaises(FIRMSTransportError) as ctx:
                    FIRMSService._http_get_json(url)
        self.assertNotIn(secret, str(ctx.exception))
        self.assertNotIn(url, str(ctx.exception))

    async def test_batch_dedup_within_single_fetch(self):
        rows = [VALID_ROW, dict(VALID_ROW)]
        with patch.dict(os.environ, {"FIRMS_API_KEY": "mapkey"}, clear=False), patch.object(
            FIRMSService, "_http_get_json", return_value=rows
        ):
            detections = await FIRMSService.fetch_fire_detections()
        self.assertEqual(len(detections), 1)


class FIRMSIngestRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_ingest_endpoint_unconfigured_returns_503(self):
        from fastapi import HTTPException
        from app.routes.ingest import run_manual_ingest

        with patch.object(FIRMSService, "is_configured", return_value=False):
            with self.assertRaises(HTTPException) as ctx:
                await run_manual_ingest()
            self.assertEqual(ctx.exception.status_code, 503)
            self.assertEqual(ctx.exception.detail, "FIRMS_API_KEY is not configured")

    async def test_ingest_endpoint_rejects_invalid_source(self):
        from fastapi import HTTPException
        from app.routes.ingest import run_manual_ingest

        with patch.object(FIRMSService, "is_configured", return_value=True):
            with self.assertRaises(HTTPException) as ctx:
                await run_manual_ingest(source="NOT_A_SOURCE")
            self.assertEqual(ctx.exception.status_code, 422)

    async def test_ingest_endpoint_returns_summary_without_key(self):
        from app.routes.ingest import run_manual_ingest

        summary = {
            "status": "ok",
            "provider": "NASA FIRMS",
            "area": DEFAULT_FIRMS_AREA,
            "source": "VIIRS_SNPP_NRT",
            "day_range": 1,
            "received": 1,
            "valid": 1,
            "rejected": 0,
            "duplicates": 0,
            "new_records": 1,
            "already_existing": 0,
            "rejection_reasons": [],
            "ingested_at": "2026-08-30T00:00:00Z",
        }
        with patch.object(FIRMSService, "is_configured", return_value=True), patch.object(
            FIRMSService, "ingest", new_callable=AsyncMock, return_value=summary
        ):
            result = await run_manual_ingest(
                area=DEFAULT_FIRMS_AREA, source="VIIRS_SNPP_NRT", day_range=1
            )
        self.assertEqual(result, summary)
        self.assertNotIn("mapkey", json.dumps(result))

    async def test_ingest_endpoint_transport_failure_returns_502(self):
        from fastapi import HTTPException
        from app.routes.ingest import run_manual_ingest

        with patch.object(FIRMSService, "is_configured", return_value=True), patch.object(
            FIRMSService,
            "ingest",
            new_callable=AsyncMock,
            side_effect=FIRMSTransportError("FIRMS request failed: [REDACTED]"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await run_manual_ingest(
                    area=DEFAULT_FIRMS_AREA, source="VIIRS_SNPP_NRT", day_range=1
                )
            self.assertEqual(ctx.exception.status_code, 502)


if __name__ == "__main__":
    unittest.main()