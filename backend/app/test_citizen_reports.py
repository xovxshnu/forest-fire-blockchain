"""Phase 5 Step 14.7.1 — citizen fire report foundation tests.

Unit tests only: DB access is mocked; image writes are stubbed or confined
to a temporary directory. No reports, images, or counters are ever written
to the production database, and no external calls are made.
"""
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pymongo.errors
from fastapi import HTTPException, UploadFile
from pydantic import ValidationError

from app.models.citizen_fire_report import (
    REPORT_STATUS_NEW,
    CitizenFireReport,
)
from app.services.citizen_report_service import (
    CitizenReportService,
    CitizenReportValidationError,
    sniff_image_format,
    validate_image_bytes,
)

VALID_TS = "2026-08-31T10:00:00Z"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n" + b"dummy-image-data"
JPEG_MAGIC = b"\xff\xd8\xff" + b"dummy-image-data"
WEBP_MAGIC = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"dummy"
GIF_MAGIC = b"GIF89a" + b"dummy"


def report_doc(report_id="FR-2026-000001", status=REPORT_STATUS_NEW):
    return {
        "reportId": report_id,
        "title": "Smoke near forest road",
        "description": "I can see grey smoke.",
        "latitude": 11.1225,
        "longitude": 76.3445,
        "imageUrl": f"/citizen/reports/{report_id}/image",
        "imageFilename": f"{report_id}.png",
        "imageContentType": "image/png",
        "imageSize": 42,
        "reportedAt": VALID_TS,
        "status": status,
        "createdAt": VALID_TS,
        "updatedAt": VALID_TS,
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


def make_upload(data, content_type="image/png", filename="photo.jpg"):
    return UploadFile(
        file=io.BytesIO(data),
        filename=filename,
        headers={"content-type": content_type},
    )


def mock_db(report_docs=None, find_one_returns=None, insert_side_effect=None):
    db = MagicMock()
    reports = MagicMock()
    reports.find.return_value = FakeCursor(report_docs if report_docs is not None else [])
    reports.find_one = AsyncMock(return_value=find_one_returns)
    reports.insert_one = AsyncMock(side_effect=insert_side_effect)
    db.citizen_fire_reports = reports
    counters = MagicMock()
    counters.find_one_and_update = AsyncMock(return_value={"seq": 1})
    db.counters = counters
    return db, reports, counters


class CitizenReportModelTests(unittest.TestCase):
    def test_valid_model(self):
        report = CitizenFireReport.model_validate(report_doc())
        self.assertEqual(report.report_id, "FR-2026-000001")
        self.assertEqual(report.status, REPORT_STATUS_NEW)

    def test_invalid_latitude(self):
        doc = report_doc()
        doc["latitude"] = 91.5
        with self.assertRaises(ValidationError):
            CitizenFireReport.model_validate(doc)

    def test_invalid_longitude(self):
        doc = report_doc()
        doc["longitude"] = -181.0
        with self.assertRaises(ValidationError):
            CitizenFireReport.model_validate(doc)

    def test_missing_title(self):
        doc = report_doc()
        del doc["title"]
        with self.assertRaises(ValidationError):
            CitizenFireReport.model_validate(doc)

    def test_title_length(self):
        doc = report_doc()
        doc["title"] = "x" * 201
        with self.assertRaises(ValidationError):
            CitizenFireReport.model_validate(doc)

    def test_description_length(self):
        doc = report_doc()
        doc["description"] = "y" * 1001
        with self.assertRaises(ValidationError):
            CitizenFireReport.model_validate(doc)

    def test_default_new_status(self):
        doc = report_doc()
        doc.pop("status", None)
        report = CitizenFireReport.model_validate(doc)
        self.assertEqual(report.status, REPORT_STATUS_NEW)

    def test_response_serialization_camelcase(self):
        report = CitizenFireReport.model_validate(report_doc())
        dumped = report.model_dump(by_alias=True, mode="json")
        self.assertEqual(dumped["reportId"], "FR-2026-000001")
        self.assertEqual(dumped["title"], "Smoke near forest road")
        self.assertEqual(dumped["latitude"], 11.1225)
        self.assertEqual(dumped["imageUrl"], "/citizen/reports/FR-2026-000001/image")
        self.assertIn("reportedAt", dumped)
        self.assertIn("createdAt", dumped)
        self.assertIn("updatedAt", dumped)
        self.assertEqual(dumped["status"], REPORT_STATUS_NEW)
        # The analysis stage (14.7.3) adds the incident link — None until an
        # incident is promoted from this report.
        self.assertIn("incidentId", dumped)
        self.assertIsNone(dumped["incidentId"])
        # future artifacts are NOT present in this stage
        for field in ("firmsCorrelation", "aiRisk", "duplicateReportCount"):
            self.assertNotIn(field, dumped)


class CitizenImageTests(unittest.TestCase):
    def test_sniff_png(self):
        self.assertEqual(sniff_image_format(PNG_MAGIC), "png")

    def test_sniff_jpeg(self):
        self.assertEqual(sniff_image_format(JPEG_MAGIC), "jpg")

    def test_sniff_webp(self):
        self.assertEqual(sniff_image_format(WEBP_MAGIC), "webp")

    def test_sniff_unknown(self):
        self.assertIsNone(sniff_image_format(GIF_MAGIC))
        self.assertIsNone(sniff_image_format(b""))

    def test_validate_accepted_types(self):
        self.assertEqual(validate_image_bytes(PNG_MAGIC, "image/png"), "png")
        self.assertEqual(validate_image_bytes(JPEG_MAGIC, "image/jpeg"), "jpg")
        self.assertEqual(validate_image_bytes(WEBP_MAGIC, "image/webp"), "webp")

    def test_invalid_image_type_declared(self):
        with self.assertRaises(CitizenReportValidationError) as ctx:
            validate_image_bytes(PNG_MAGIC, "image/gif")
        self.assertIn("Unsupported image type", str(ctx.exception))

    def test_invalid_image_content(self):
        # mislabeled payload: allowed declared type but unrecognised bytes
        with self.assertRaises(CitizenReportValidationError) as ctx:
            validate_image_bytes(GIF_MAGIC, "image/jpeg")
        self.assertIn("Unsupported image content", str(ctx.exception))

    def test_empty_image_rejected(self):
        with self.assertRaises(CitizenReportValidationError) as ctx:
            validate_image_bytes(b"", "image/png")
        self.assertIn("empty", str(ctx.exception))

    def test_oversized_image_rejected(self):
        with self.assertRaises(CitizenReportValidationError) as ctx:
            validate_image_bytes(PNG_MAGIC * 10, "image/png", max_bytes=20)
        self.assertIn("too large", str(ctx.exception))

    def test_safe_filename(self):
        self.assertTrue(CitizenReportService.assert_safe_filename("FR-2026-000001.png"))
        self.assertFalse(CitizenReportService.assert_safe_filename("../FR-2026-000001.png"))
        self.assertFalse(CitizenReportService.assert_safe_filename("FR-2026-000001.exe"))
        self.assertFalse(CitizenReportService.assert_safe_filename("a/b.png"))
        self.assertFalse(CitizenReportService.assert_safe_filename(""))


class CitizenReportServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_next_report_id(self):
        db, _, counters = mock_db()
        counters.find_one_and_update = AsyncMock(return_value={"seq": 7})
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            report_id = await CitizenReportService.next_report_id()
        self.assertEqual(report_id, f"FR-{datetime.now(timezone.utc).year}-000007")

    async def test_unique_report_ids_sequential(self):
        db, _, counters = mock_db()
        counters.find_one_and_update = AsyncMock(side_effect=[{"seq": 1}, {"seq": 2}])
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            first = await CitizenReportService.next_report_id()
            second = await CitizenReportService.next_report_id()
        self.assertNotEqual(first, second)
        self.assertTrue(first.endswith("-000001"))
        self.assertTrue(second.endswith("-000002"))

    async def test_report_creation(self):
        db, reports, _ = mock_db()
        with patch(
            "app.services.citizen_report_service.CitizenReportService.next_report_id",
            new_callable=AsyncMock,
            return_value="FR-2026-000001",
        ), patch(
            "app.services.citizen_report_service.CitizenReportService.write_image",
        ), patch(
            "app.services.citizen_report_service.get_database", return_value=db
        ):
            report = await CitizenReportService.create_report(
                title="  Smoke near forest  ",
                latitude=11.1225,
                longitude=76.3445,
                image_bytes=PNG_MAGIC,
                image_content_type="image/png",
            )
        self.assertEqual(report.report_id, "FR-2026-000001")
        self.assertEqual(report.title, "Smoke near forest")
        self.assertEqual(report.status, REPORT_STATUS_NEW)
        self.assertEqual(report.latitude, 11.1225)
        self.assertEqual(report.image_url, "/citizen/reports/FR-2026-000001/image")
        self.assertEqual(report.image_filename, "FR-2026-000001.png")
        self.assertEqual(report.image_content_type, "image/png")
        self.assertEqual(report.image_size, len(PNG_MAGIC))
        payload = reports.insert_one.call_args[0][0]
        self.assertEqual(payload["reportId"], "FR-2026-000001")
        self.assertEqual(payload["status"], REPORT_STATUS_NEW)

    async def test_missing_title_rejected(self):
        db, _, _ = mock_db()
        with patch(
            "app.services.citizen_report_service.CitizenReportService.next_report_id",
            new_callable=AsyncMock,
            return_value="FR-2026-000001",
        ), patch("app.services.citizen_report_service.get_database", return_value=db):
            with self.assertRaises(CitizenReportValidationError) as ctx:
                await CitizenReportService.create_report(
                    title="   ", latitude=11.0, longitude=76.0
                )
        self.assertIn("title", str(ctx.exception).lower())

    async def test_invalid_latitude_rejected(self):
        db, _, _ = mock_db()
        with patch(
            "app.services.citizen_report_service.CitizenReportService.next_report_id",
            new_callable=AsyncMock,
            return_value="FR-2026-000001",
        ), patch("app.services.citizen_report_service.get_database", return_value=db):
            with self.assertRaises(CitizenReportValidationError) as ctx:
                await CitizenReportService.create_report(
                    title="Smoke", latitude=95.0, longitude=76.0
                )
        self.assertIn("Invalid location", str(ctx.exception))

    async def test_invalid_longitude_rejected(self):
        db, _, _ = mock_db()
        with patch(
            "app.services.citizen_report_service.CitizenReportService.next_report_id",
            new_callable=AsyncMock,
            return_value="FR-2026-000001",
        ), patch("app.services.citizen_report_service.get_database", return_value=db):
            with self.assertRaises(CitizenReportValidationError) as ctx:
                await CitizenReportService.create_report(
                    title="Smoke", latitude=11.0, longitude=-200.0
                )
        self.assertIn("Invalid location", str(ctx.exception))

    async def test_report_retrieval(self):
        db, _, _ = mock_db(find_one_returns=report_doc("FR-2026-000007"))
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            report = await CitizenReportService.get_report("FR-2026-000007")
        self.assertIsNotNone(report)
        self.assertEqual(report.report_id, "FR-2026-000007")
        db.citizen_fire_reports.find_one.assert_called_once_with(
            {"reportId": "FR-2026-000007"}, {"_id": False}
        )

    async def test_missing_report_returns_none(self):
        db, _, _ = mock_db(find_one_returns=None)
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            report = await CitizenReportService.get_report("FR-2026-999999")
        self.assertIsNone(report)

    async def test_list_limit_valid(self):
        db, reports, _ = mock_db(report_docs=[report_doc()])
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            result = await CitizenReportService.list_reports(limit=5)
        self.assertEqual(len(result), 1)
        self.assertEqual(reports.find.call_args[0][0], {})
        self.assertEqual(reports.find.return_value.limited, 5)

    async def test_list_limit_validation(self):
        db, _, _ = mock_db()
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            for bad in (0, 101):
                with self.assertRaises(CitizenReportValidationError):
                    await CitizenReportService.list_reports(limit=bad)

    async def test_status_filter(self):
        db, reports, _ = mock_db(report_docs=[report_doc()])
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            result = await CitizenReportService.list_reports(status="new")
        self.assertEqual(len(result), 1)
        normalized_query = reports.find.call_args[0][0]
        self.assertEqual(normalized_query, {"status": "NEW"})

    async def test_invalid_status_filter_rejected(self):
        db, _, _ = mock_db()
        with patch("app.services.citizen_report_service.get_database", return_value=db):
            with self.assertRaises(CitizenReportValidationError):
                await CitizenReportService.list_reports(status="BOGUS")

    async def test_duplicate_report_id_guard(self):
        db, _, _ = mock_db(insert_side_effect=pymongo.errors.DuplicateKeyError("dup"))
        with patch(
            "app.services.citizen_report_service.CitizenReportService.next_report_id",
            new_callable=AsyncMock,
            return_value="FR-2026-000001",
        ), patch(
            "app.services.citizen_report_service.CitizenReportService.write_image",
        ), patch(
            "app.services.citizen_report_service.CitizenReportService.delete_image",
        ) as delete_image, patch(
            "app.services.citizen_report_service.get_database", return_value=db
        ):
            with self.assertRaises(pymongo.errors.DuplicateKeyError):
                await CitizenReportService.create_report(
                    title="Smoke",
                    latitude=11.0,
                    longitude=76.0,
                    image_bytes=PNG_MAGIC,
                    image_content_type="image/png",
                )
        delete_image.assert_called_once_with("FR-2026-000001.png")


class CitizenReportRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_list_empty(self):
        from app.routes.citizen_reports import list_citizen_reports

        with patch.object(
            CitizenReportService, "list_reports", new_callable=AsyncMock, return_value=[]
        ):
            self.assertEqual(await list_citizen_reports(), [])

    async def test_list_invalid_limit_422(self):
        from app.routes.citizen_reports import list_citizen_reports

        with patch.object(
            CitizenReportService,
            "list_reports",
            new_callable=AsyncMock,
            side_effect=CitizenReportValidationError("limit must be between 1 and 100"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await list_citizen_reports(limit=0)
            self.assertEqual(ctx.exception.status_code, 422)

    async def test_get_missing_404(self):
        from app.routes.citizen_reports import get_citizen_report

        with patch.object(
            CitizenReportService, "get_report", new_callable=AsyncMock, return_value=None
        ):
            with self.assertRaises(HTTPException) as ctx:
                await get_citizen_report("FR-2026-999999")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_create_returns_report_and_422_on_missing_title(self):
        from app.routes.citizen_reports import create_citizen_report

        report = CitizenFireReport.model_validate(report_doc())
        with patch.object(
            CitizenReportService, "create_report", new_callable=AsyncMock, return_value=report
        ):
            result = await create_citizen_report(
                title="Smoke near forest road",
                latitude=11.1225,
                longitude=76.3445,
                description="grey smoke",
                image=None,
            )
        self.assertEqual(result.report_id, "FR-2026-000001")
        self.assertEqual(result.status, REPORT_STATUS_NEW)
        self.assertEqual(result.title, "Smoke near forest road")

        with patch.object(
            CitizenReportService,
            "create_report",
            new_callable=AsyncMock,
            side_effect=CitizenReportValidationError("Report title is required."),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await create_citizen_report(
                    title="", latitude=11.1225, longitude=76.3445, image=None
                )
            self.assertEqual(ctx.exception.status_code, 422)

    async def test_create_invalid_coordinates_422(self):
        from app.routes.citizen_reports import create_citizen_report

        with patch.object(
            CitizenReportService,
            "create_report",
            new_callable=AsyncMock,
            side_effect=CitizenReportValidationError("Invalid location: latitude out of range: 95"),
        ):
            with self.assertRaises(HTTPException) as ctx:
                await create_citizen_report(
                    title="Smoke", latitude=95.0, longitude=76.0, image=None
                )
            self.assertEqual(ctx.exception.status_code, 422)

    async def test_create_oversized_image_422(self):
        from app.routes.citizen_reports import create_citizen_report

        too_large = PNG_MAGIC * 1000  # ~17 KB
        with patch(
            "app.config.get_citizen_report_image_max_bytes", return_value=1024
        ), patch.object(
            CitizenReportService, "create_report", new_callable=AsyncMock
        ):
            with self.assertRaises(HTTPException) as ctx:
                await create_citizen_report(
                    title="Smoke",
                    latitude=11.0,
                    longitude=76.0,
                    image=make_upload(too_large, "image/png"),
                )
            self.assertEqual(ctx.exception.status_code, 422)
            self.assertIn("too large", str(ctx.exception.detail))

    async def test_create_with_valid_image_passes_bytes(self):
        from app.routes.citizen_reports import create_citizen_report

        report = CitizenFireReport.model_validate(report_doc("FR-2026-000002"))
        created = AsyncMock(return_value=report)
        with patch.object(CitizenReportService, "create_report", created):
            result = await create_citizen_report(
                title="Smoke",
                latitude=11.0,
                longitude=76.0,
                description=None,
                image=make_upload(PNG_MAGIC, "image/png"),
            )
        self.assertEqual(result.report_id, "FR-2026-000002")
        kwargs = created.call_args[1]
        self.assertEqual(kwargs["image_bytes"], PNG_MAGIC)
        self.assertEqual(kwargs["image_content_type"], "image/png")

    async def test_image_route_404_when_report_missing(self):
        from app.routes.citizen_reports import get_citizen_report_image

        with patch.object(
            CitizenReportService, "get_report", new_callable=AsyncMock, return_value=None
        ):
            with self.assertRaises(HTTPException) as ctx:
                await get_citizen_report_image("FR-2026-999999")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_image_route_serves_real_stored_file(self):
        from app.routes.citizen_reports import get_citizen_report_image

        with tempfile.TemporaryDirectory() as tmp:
            filename = "FR-2026-000001.png"
            stored = os.path.join(tmp, filename)
            with open(stored, "wb") as handle:
                handle.write(PNG_MAGIC)
            report = CitizenFireReport.model_validate(report_doc())
            with patch.object(
                CitizenReportService, "get_report", new_callable=AsyncMock, return_value=report
            ), patch.object(
                CitizenReportService, "resolve_image_path", return_value=stored
            ):
                response = await get_citizen_report_image("FR-2026-000001")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.media_type, "image/png")
            self.assertTrue(response.path.endswith(".png"))

    def test_serializes_report_payload_camelcase(self):
        # API contract sample: the exact JSON the frontend will consume.
        payload = json.loads(
            CitizenFireReport.model_validate(report_doc()).model_dump_json(by_alias=True)
        )
        self.assertEqual(payload["reportId"], "FR-2026-000001")
        self.assertEqual(payload["status"], "NEW")
        self.assertTrue(payload["imageUrl"].startswith("/citizen/reports/"))
        self.assertNotIn("_id", payload)


if __name__ == "__main__":
    unittest.main()