"""Phase 1 upgrade — real CNN image fire verification tests.

Covers the required scenarios:
  1. valid fire image          -> FIRE
  2. valid non-fire image      -> NO_FIRE
  3. invalid image             -> UNAVAILABLE (decode failure)
  4. missing model             -> UNAVAILABLE (not configured / artifact absent)
  5. inference failure         -> UNAVAILABLE (model raises during forward)
  6. existing citizen-report workflow compatibility (create + verify)

The real-model scenarios load the checked-in checkpoint
(ai-model/models/fire_cnn_v1.pt) and run genuine inference over tiny fixture
images committed under app/test_fixtures/. Everything else is hermetic: no
real DB writes, no external calls.
"""
import os
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from app import config
from app.models.citizen_fire_report import REPORT_STATUS_NEW
from app.services import image_verification_service as ivs
from app.services.citizen_report_service import (
    CitizenReportService,
    CitizenReportValidationError,
)

FIXTURES = Path(__file__).parent / "test_fixtures"
FIRE_IMG = FIXTURES / "fire_sample.jpg"
NON_FIRE_IMG = FIXTURES / "nonfire_sample.jpg"

MODEL_NAME = "fire_cnn_v1"
TEST_MODEL_PATH = Path(__file__).resolve().parents[2] / "ai-model" / "models" / "fire_cnn_v1.pt"


def _model_path_ctx(path):
    return patch.object(
        config, "get_image_verification_model_path", return_value=str(path)
    )


class ImageVerificationRealInferenceTest(unittest.TestCase):
    """Scenarios 1 & 2: real CNN classifies real fire / non-fire images."""

    def setUp(self):
        ivs.reset_image_verification_model_cache()

    def tearDown(self):
        ivs.reset_image_verification_model_cache()

    @unittest.skipUnless(TEST_MODEL_PATH.is_file(), "CNN checkpoint not present")
    def test_valid_fire_image_returns_fire(self):
        bytes_ = FIRE_IMG.read_bytes()
        with patch.object(config, "get_image_verification_model_name", return_value=MODEL_NAME), _model_path_ctx(TEST_MODEL_PATH):
            result = ivs.classify_image_bytes(bytes_, "image/jpeg")
        self.assertEqual(result["status"], ivs.AI_IMAGE_VERIFICATION_FIRE)
        self.assertTrue(result["isFire"])
        self.assertIsNotNone(result["confidence"])
        self.assertEqual(result["model"], MODEL_NAME)

    @unittest.skipUnless(TEST_MODEL_PATH.is_file(), "CNN checkpoint not present")
    def test_valid_non_fire_image_returns_no_fire(self):
        bytes_ = NON_FIRE_IMG.read_bytes()
        with patch.object(config, "get_image_verification_model_name", return_value=MODEL_NAME), _model_path_ctx(TEST_MODEL_PATH):
            result = ivs.classify_image_bytes(bytes_, "image/jpeg")
        self.assertEqual(result["status"], ivs.AI_IMAGE_VERIFICATION_NO_FIRE)
        self.assertFalse(result["isFire"])
        self.assertIsNotNone(result["confidence"])

    @unittest.skipUnless(TEST_MODEL_PATH.is_file(), "CNN checkpoint not present")
    def test_fixture_images_exist(self):
        self.assertTrue(FIRE_IMG.is_file())
        self.assertTrue(NON_FIRE_IMG.is_file())


class ImageVerificationInvalidImageTest(unittest.TestCase):
    """Scenario 3: undecodable image bytes -> UNAVAILABLE."""

    def test_invalid_image_bytes_returns_unavailable(self):
        with patch.object(config, "get_image_verification_model_name", return_value=MODEL_NAME), _model_path_ctx(TEST_MODEL_PATH):
            result = ivs.classify_image_bytes(b"this is not an image", "image/png")
        self.assertEqual(result["status"], ivs.AI_IMAGE_VERIFICATION_UNAVAILABLE)
        self.assertIsNone(result["confidence"])
        self.assertIsNone(result["isFire"])

    def test_empty_image_bytes_returns_unavailable(self):
        result = ivs.classify_image_bytes(b"")
        self.assertEqual(result["status"], ivs.AI_IMAGE_VERIFICATION_UNAVAILABLE)


class ImageVerificationMissingModelTest(unittest.TestCase):
    """Scenario 4: no model configured / artifact missing -> UNAVAILABLE."""

    def setUp(self):
        ivs.reset_image_verification_model_cache()

    def tearDown(self):
        ivs.reset_image_verification_model_cache()

    def test_no_model_configured(self):
        with patch.object(config, "get_image_verification_model_name", return_value=None):
            result = ivs.classify_image_bytes(b"\xff\xd8\xff" + b"x" * 32, "image/jpeg")
        self.assertEqual(result["status"], ivs.AI_IMAGE_VERIFICATION_UNAVAILABLE)
        self.assertIsNone(result["confidence"])

    def test_model_path_missing_artifact(self):
        missing = "/nonexistent/fire_cnn_v1.pt"
        with patch.object(config, "get_image_verification_model_name", return_value=MODEL_NAME), _model_path_ctx(missing):
            result = ivs.classify_image_bytes(FIRE_IMG.read_bytes(), "image/jpeg")
        self.assertEqual(result["status"], ivs.AI_IMAGE_VERIFICATION_UNAVAILABLE)
        self.assertIsNone(result["confidence"])

    def test_build_result_without_model_stays_unavailable(self):
        with patch.object(config, "get_image_verification_model_name", return_value=None):
            result = ivs.build_image_verification_result("/citizen/reports/FR-1/image")
        self.assertEqual(result["status"], ivs.AI_IMAGE_VERIFICATION_UNAVAILABLE)


class ImageVerificationInferenceFailureTest(unittest.TestCase):
    """Scenario 5: the model raises during a forward pass -> UNAVAILABLE."""

    def test_inference_exception_returns_unavailable(self):
        ivs.reset_image_verification_model_cache()
        try:
            with patch.object(config, "get_image_verification_model_name", return_value=MODEL_NAME), _model_path_ctx(TEST_MODEL_PATH):
                loaded = ivs._load_model()
                self.assertIsNotNone(loaded)
                model = loaded["model"]
                original_forward = model.forward

                def boom(x):
                    raise RuntimeError("simulated forward failure")

                model.forward = boom
                try:
                    result = ivs.classify_image_bytes(FIRE_IMG.read_bytes(), "image/jpeg")
                finally:
                    model.forward = original_forward
            self.assertEqual(result["status"], ivs.AI_IMAGE_VERIFICATION_UNAVAILABLE)
            self.assertIsNone(result["confidence"])
        finally:
            ivs.reset_image_verification_model_cache()


class ImageVerificationWorkflowCompatibilityTest(unittest.IsolatedAsyncioTestCase):
    """Scenario 6: citizen-report creation + image wiring keeps working."""

    async def test_create_report_with_image_keeps_contract(self):
        db = AsyncMock()
        db.citizen_fire_reports.insert_one = AsyncMock()
        fake_counter = AsyncMock()
        fake_counter.find_one_and_update = AsyncMock(return_value={"seq": 7})
        db.counters = fake_counter

        with patch(
            "app.services.citizen_report_service.get_database", return_value=db
        ), patch(
            "app.services.citizen_report_service.CitizenReportService.write_image"
        ) as write, patch(
            "app.services.citizen_report_service.CitizenReportService.delete_image"
        ):
            report = await CitizenReportService.create_report(
                title="Smoke behind the ridge",
                latitude=11.2058,
                longitude=76.8074,
                image_bytes=FIRE_IMG.read_bytes(),
                image_content_type="image/jpeg",
            )
        write.assert_called_once()
        self.assertEqual(report.status, REPORT_STATUS_NEW)
        self.assertTrue(report.image_url.endswith("/image"))
        self.assertEqual(report.image_content_type, "image/jpeg")
        # The report image bytes are the exact same bytes the CNN classifies.
        with patch.object(config, "get_image_verification_model_name", return_value=MODEL_NAME), _model_path_ctx(TEST_MODEL_PATH):
            result = ivs.classify_image_bytes(FIRE_IMG.read_bytes(), "image/jpeg")
        self.assertEqual(result["status"], ivs.AI_IMAGE_VERIFICATION_FIRE)

    async def test_create_report_invalid_image_still_rejected(self):
        db = AsyncMock()
        db.citizen_fire_reports.insert_one = AsyncMock()
        fake_counter = AsyncMock()
        fake_counter.find_one_and_update = AsyncMock(return_value={"seq": 8})
        db.counters = fake_counter
        with patch(
            "app.services.citizen_report_service.get_database", return_value=db
        ):
            with self.assertRaises(CitizenReportValidationError):
                await CitizenReportService.create_report(
                    title="x",
                    latitude=11.0,
                    longitude=76.0,
                    image_bytes=b"not an image",
                    image_content_type="image/png",
                )


if __name__ == "__main__":
    unittest.main()
