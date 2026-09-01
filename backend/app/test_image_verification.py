"""Phase 5 Step 14.7.6 — AI image verification tests.

Every test is unit-only: no real image model is loaded, no image
classification is performed. The service returns UNAVAILABLE whenever
no model is configured, and never fabricates confidence or labels.
"""
import unittest
from unittest.mock import patch

from app.services.image_verification_service import (
    AI_IMAGE_VERIFICATION_UNAVAILABLE,
    AI_IMAGE_VERIFICATION_FIRE,
    AI_IMAGE_VERIFICATION_NO_FIRE,
    AI_IMAGE_VERIFICATION_UNCERTAIN,
    build_image_verification_result,
    get_image_verification_status,
)
from app import config


class ImageVerificationConstantsTest(unittest.TestCase):
    def test_unavailable_status_constant(self):
        self.assertEqual(AI_IMAGE_VERIFICATION_UNAVAILABLE, "UNAVAILABLE")

    def test_fire_status_constant(self):
        self.assertEqual(AI_IMAGE_VERIFICATION_FIRE, "FIRE")

    def test_no_fire_status_constant(self):
        self.assertEqual(AI_IMAGE_VERIFICATION_NO_FIRE, "NO_FIRE")

    def test_uncertain_status_constant(self):
        self.assertEqual(AI_IMAGE_VERIFICATION_UNCERTAIN, "UNCERTAIN")


class ImageVerificationResultTest(unittest.TestCase):
    def test_no_image_returns_unavailable(self):
        result = build_image_verification_result(None)
        self.assertEqual(result["status"], AI_IMAGE_VERIFICATION_UNAVAILABLE)
        self.assertIsNone(result["confidence"])
        self.assertIsNone(result["model"])
        self.assertIn("No image was provided", result["explanation"])

    def test_no_model_configured_returns_unavailable(self):
        with patch.object(config, "get_image_verification_model_name", return_value=None):
            result = build_image_verification_result("https://example.com/img.png")
        self.assertEqual(result["status"], AI_IMAGE_VERIFICATION_UNAVAILABLE)
        self.assertIsNone(result["confidence"])
        self.assertIsNone(result["model"])
        self.assertIn("classification model", result["explanation"].lower())

    def test_no_image_explanation_mentions_no_photo(self):
        result = build_image_verification_result(None)
        self.assertIn("image", result["explanation"].lower())
        self.assertIn("provided", result["explanation"].lower())

    def test_image_url_present_but_no_model(self):
        result = build_image_verification_result("/citizen/reports/FR-1/image")
        self.assertEqual(result["status"], AI_IMAGE_VERIFICATION_UNAVAILABLE)
        self.assertIsNone(result["confidence"])

    def test_model_configured_but_still_unavailable(self):
        with patch.object(config, "get_image_verification_model_name", return_value="forest-fire-classifier-v1"):
            result = build_image_verification_result("/citizen/reports/FR-1/image")
        self.assertEqual(result["status"], AI_IMAGE_VERIFICATION_UNAVAILABLE)
        self.assertEqual(result["model"], "forest-fire-classifier-v1")
        self.assertIsNone(result["confidence"])

    def test_never_returns_fire_or_no_fire_without_model(self):
        result = build_image_verification_result("/citizen/reports/FR-1/image")
        self.assertNotEqual(result["status"], AI_IMAGE_VERIFICATION_FIRE)
        self.assertNotEqual(result["status"], AI_IMAGE_VERIFICATION_NO_FIRE)
        self.assertNotEqual(result["status"], AI_IMAGE_VERIFICATION_UNCERTAIN)

    def test_result_structure_keys(self):
        result = build_image_verification_result(None)
        for key in ("status", "confidence", "model", "explanation"):
            self.assertIn(key, result)


class ImageVerificationStatusTest(unittest.TestCase):
    def test_status_unavailable_when_no_model(self):
        with patch.object(config, "get_image_verification_model_name", return_value=None):
            self.assertEqual(get_image_verification_status(), AI_IMAGE_VERIFICATION_UNAVAILABLE)

    def test_status_returns_constant_string(self):
        status = get_image_verification_status()
        self.assertIsInstance(status, str)
        self.assertIn(status, {AI_IMAGE_VERIFICATION_UNAVAILABLE, AI_IMAGE_VERIFICATION_FIRE, AI_IMAGE_VERIFICATION_NO_FIRE, AI_IMAGE_VERIFICATION_UNCERTAIN})

    def test_no_confidence_fabricated(self):
        result = build_image_verification_result(None)
        self.assertIsNone(result["confidence"])
        result2 = build_image_verification_result("https://x.img")
        self.assertIsNone(result2["confidence"])

    def test_explanation_is_honest_not_guaranteed(self):
        result = build_image_verification_result(None)
        self.assertNotIn("guaranteed", result["explanation"].lower())
        self.assertNotIn("safe", result["explanation"].lower())
        self.assertNotIn("no fire", result["explanation"].lower())

    def test_different_images_yield_same_unavailable_status(self):
        urls = ["/citizen/reports/FR-1/image", "/citizen/reports/FR-2/image", None]
        statuses = [build_image_verification_result(u)["status"] for u in urls]
        self.assertTrue(all(s == AI_IMAGE_VERIFICATION_UNAVAILABLE for s in statuses))

    def test_model_name_not_leaked_when_none(self):
        with patch.object(config, "get_image_verification_model_name", return_value=None):
            result = build_image_verification_result("/citizen/reports/FR-1/image")
        self.assertIsNone(result["model"])

    def test_explanation_mentions_classification_model(self):
        with patch.object(config, "get_image_verification_model_name", return_value=None):
            result = build_image_verification_result("/citizen/reports/FR-1/image")
        self.assertIn("classification model", result["explanation"].lower())


if __name__ == "__main__":
    unittest.main()