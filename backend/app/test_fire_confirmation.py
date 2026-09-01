"""Phase 3 — multi-source fire confirmation tests.

Covers the required scenarios:
  1. CNN FIRE + nearby FIRMS hotspot        -> CONFIRMED
  2. CNN FIRE + no hotspot                  -> NEEDS_CONFIRMATION (IMAGE_DETECTED)
  3. FIRMS hotspot + no CNN                 -> NEEDS_CONFIRMATION (SATELLITE_DETECTED)
  4. HIGH BiLSTM + no current-fire evidence -> FUTURE_RISK (NOT confirmed)
  5. all three sources agreeing             -> CONFIRMED (ALL_SOURCES_AGREE)
  6. stale satellite observation            -> age accounted (never CONFIRMED)
  7. distant satellite hotspot              -> not spatially relevant
  8. unavailable CNN                        -> graceful per-source UNAVAILABLE
  9. unavailable BiLSTM                     -> confirmation still works
 10. unavailable FIRMS                      -> graceful per-source UNAVAILABLE
 11. conflicting evidence                   -> CONFLICTING_EVIDENCE (never CONFIRMED)
 12. existing incident workflow compatibility

Hermetic tests: deterministic synthetic evidence, no DB writes, no external
calls. Real-model (CNN/BiLSTM) input paths are exercised in skip-guarded tests
only when the checked-in artifacts exist.

Semantics honoured: BiLSTM HIGH alone is FUTURE_RISK, never a confirmed fire;
probabilities are never averaged (fusion is a rule table, not a blend).
"""
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import config
from app.models.fire_confirmation import FireConfirmationInput
from app.routes.confirmation import confirm_fire_endpoint
from app.services import confirmation_service as cs
from app.services.bilstm_service import AI_BILSTM_STATUS_OK
from app.services.image_verification_service import (
    AI_IMAGE_VERIFICATION_FIRE,
    AI_IMAGE_VERIFICATION_NO_FIRE,
    AI_IMAGE_VERIFICATION_UNAVAILABLE,
    AI_IMAGE_VERIFICATION_UNCERTAIN,
)

FIXTURES = Path(__file__).parent / "test_fixtures"
FIRE_IMG = FIXTURES / "fire_sample.jpg"

# Bejaia-region event point (Algeria dataset area).
EVENT_LAT, EVENT_LNG = 36.70, 5.085
# Near, mid, far hotspot offsets (degrees ~ km).
NEAR_DET = {"latitude": 36.71, "longitude": 5.09}
MID_DET = {"latitude": 36.95, "longitude": 5.08}
FAR_DET = {"latitude": 41.0, "longitude": 8.0}

NOW = datetime.now(timezone.utc)


def _det(
    lat: float,
    lng: float,
    detected_at: datetime,
    fire_id: str = "f1",
    satellite: str = "VIIRS_SNPP",
) -> dict:
    return {
        "fireId": fire_id,
        "latitude": lat,
        "longitude": lng,
        "detectedAt": detected_at.isoformat(),
        "satellite": satellite,
        "instrument": "VIIRS",
        "confidence": "nominal",
    }


def _cnn(status: str, confidence: float = 0.9, model: str = "fire_cnn_v1") -> dict:
    return {"status": status, "confidence": confidence, "model": model}


def _bil(status: str = AI_BILSTM_STATUS_OK, level: str = "HIGH", prob: float = 0.8) -> dict:
    return {
        "status": status,
        "probability": prob,
        "risk_level": level if status == AI_BILSTM_STATUS_OK else None,
        "model": "fire_bilstm_v1",
        "prediction_horizon": 1,
    }


def _input(**kw) -> FireConfirmationInput:
    kw.setdefault("latitude", EVENT_LAT)
    kw.setdefault("longitude", EVENT_LNG)
    kw.setdefault("event_time", NOW)
    return FireConfirmationInput(**kw)


class ConfirmationHermeticTest(unittest.IsolatedAsyncioTestCase):
    async def test_01_cnn_fire_plus_nearby_hotspot_confirmed(self):
        result = await cs.confirm_fire(
            _input(
                cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE),
                satellite_detections=[
                    _det(NEAR_DET["latitude"], NEAR_DET["longitude"], NOW - timedelta(hours=2))
                ],
            )
        )
        self.assertEqual(result.verdict, cs.VERDICT_CONFIRMED)
        self.assertEqual(result.reason_code, "MULTI_SOURCE_CURRENT_EVIDENCE")
        self.assertTrue(result.current_fire_evidence)
        self.assertLessEqual(result.distance_to_nearest_hotspot_km, 5.0)

    async def test_02_cnn_fire_no_hotspot_needs_confirmation(self):
        result = await cs.confirm_fire(_input(cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE)))
        self.assertEqual(result.verdict, cs.VERDICT_NEEDS_CONFIRMATION)
        self.assertEqual(result.reason_code, "IMAGE_DETECTED")
        self.assertTrue(result.current_fire_evidence)

    async def test_03_hotspot_no_cnn_needs_confirmation(self):
        result = await cs.confirm_fire(
            _input(
                satellite_detections=[
                    _det(NEAR_DET["latitude"], NEAR_DET["longitude"], NOW - timedelta(hours=2))
                ]
            )
        )
        self.assertEqual(result.verdict, cs.VERDICT_NEEDS_CONFIRMATION)
        self.assertEqual(result.reason_code, "SATELLITE_DETECTED")

    async def test_04_high_bilstm_alone_is_future_risk_not_confirmed(self):
        result = await cs.confirm_fire(_input(bilstm_result=_bil(level="HIGH", prob=0.85)))
        self.assertEqual(result.verdict, cs.VERDICT_FUTURE_RISK)
        self.assertEqual(result.reason_code, "FUTURE_RISK_ONLY")
        self.assertFalse(result.current_fire_evidence)
        self.assertTrue(result.future_risk)
        self.assertIsNone(result.incident_status_suggestion)

    async def test_05_all_three_sources_agree(self):
        result = await cs.confirm_fire(
            _input(
                cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE),
                satellite_detections=[
                    _det(NEAR_DET["latitude"], NEAR_DET["longitude"], NOW - timedelta(hours=1))
                ],
                bilstm_result=_bil(level="CRITICAL", prob=0.9),
            )
        )
        self.assertEqual(result.verdict, cs.VERDICT_CONFIRMED)
        self.assertEqual(result.reason_code, "ALL_SOURCES_AGREE")
        self.assertTrue(result.current_fire_evidence)
        self.assertTrue(result.future_risk)

    async def test_06_stale_satellite_age_accounted_never_confirmed(self):
        stale = NOW - timedelta(hours=20)  # freshness window is 6h, max age 48h
        result = await cs.confirm_fire(
            _input(
                cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE),
                satellite_detections=[
                    _det(NEAR_DET["latitude"], NEAR_DET["longitude"], stale)
                ],
            )
        )
        self.assertEqual(result.satellite.status, cs.SATELLITE_STATE_STALE_NEAR)
        self.assertEqual(result.verdict, cs.VERDICT_PROBABLE)
        self.assertEqual(result.reason_code, "IMAGE_WITH_STALE_SATELLITE")
        self.assertNotEqual(result.verdict, cs.VERDICT_CONFIRMED)
        self.assertGreater(abs(result.satellite.relevant_hotspots[0].age_hours), 6.0)

    async def test_07_distant_hotspot_not_spatially_relevant(self):
        result = await cs.confirm_fire(
            _input(
                cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE),
                satellite_detections=[
                    _det(FAR_DET["latitude"], FAR_DET["longitude"], NOW - timedelta(hours=1))
                ],
            )
        )
        self.assertEqual(result.satellite.status, cs.SATELLITE_STATE_DISTANT_ONLY)
        self.assertEqual(result.verdict, cs.VERDICT_NEEDS_CONFIRMATION)
        self.assertEqual(result.reason_code, "IMAGE_DETECTED")
        self.assertGreater(result.distance_to_nearest_hotspot_km, 25.0)

    async def test_08_unavailable_cnn_satellite_only(self):
        result = await cs.confirm_fire(
            _input(
                cnn_result=_cnn(AI_IMAGE_VERIFICATION_UNAVAILABLE),
                satellite_detections=[
                    _det(NEAR_DET["latitude"], NEAR_DET["longitude"], NOW - timedelta(hours=2))
                ],
            )
        )
        self.assertEqual(result.verdict, cs.VERDICT_NEEDS_CONFIRMATION)
        self.assertEqual(result.reason_code, "SATELLITE_DETECTED")
        self.assertIsNone(result.cnn)

    async def test_09_unavailable_bilstm_does_not_block_confirmation(self):
        result = await cs.confirm_fire(
            _input(
                cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE),
                satellite_detections=[
                    _det(NEAR_DET["latitude"], NEAR_DET["longitude"], NOW - timedelta(hours=1))
                ],
                bilstm_result=_bil(status="UNAVAILABLE"),
            )
        )
        self.assertEqual(result.verdict, cs.VERDICT_CONFIRMED)
        self.assertFalse(result.future_risk)

    async def test_10_unavailable_firms_cnn_alone(self):
        result = await cs.confirm_fire(
            _input(cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE), bilstm_result=_bil(level="LOW"))
        )
        self.assertIsNone(result.satellite)
        self.assertEqual(result.verdict, cs.VERDICT_NEEDS_CONFIRMATION)
        self.assertEqual(result.reason_code, "IMAGE_DETECTED")

    async def test_11_conflicting_evidence_never_confirmed(self):
        result = await cs.confirm_fire(
            _input(
                cnn_result=_cnn(AI_IMAGE_VERIFICATION_NO_FIRE, confidence=0.93),
                satellite_detections=[
                    _det(NEAR_DET["latitude"], NEAR_DET["longitude"], NOW - timedelta(hours=2))
                ],
            )
        )
        self.assertEqual(result.reason_code, "CONFLICTING_EVIDENCE")
        self.assertEqual(result.verdict, cs.VERDICT_NEEDS_CONFIRMATION)
        self.assertNotEqual(result.verdict, cs.VERDICT_CONFIRMED)

    async def test_12_incident_workflow_compatibility(self):
        # Verdict -> lifecycle suggestion mapping only; no incident side-effect.
        self.assertEqual(
            cs.VERDICT_INCIDENT_STATUS[cs.VERDICT_CONFIRMED],
            cs.INCIDENT_STATUS_VERIFIED,
        )
        self.assertEqual(
            cs.VERDICT_INCIDENT_STATUS[cs.VERDICT_PROBABLE],
            cs.INCIDENT_STATUS_ASSESSING,
        )
        self.assertEqual(
            cs.VERDICT_INCIDENT_STATUS[cs.VERDICT_NEEDS_CONFIRMATION],
            cs.INCIDENT_STATUS_DETECTED,
        )
        self.assertIsNone(cs.VERDICT_INCIDENT_STATUS[cs.VERDICT_FUTURE_RISK])
        self.assertIsNone(cs.VERDICT_INCIDENT_STATUS[cs.VERDICT_NO_CURRENT_FIRE_EVIDENCE])


class ConfirmationEndpointTest(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_returns_valid_contract(self):
        result = await confirm_fire_endpoint(
            _input(
                cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE),
                satellite_detections=[
                    _det(NEAR_DET["latitude"], NEAR_DET["longitude"], NOW - timedelta(hours=2))
                ],
            )
        )
        self.assertEqual(result.verdict, cs.VERDICT_CONFIRMED)
        self.assertEqual(result.policy_version, cs.CONFIRMATION_POLICY_VERSION)
        self.assertTrue(result.current_fire_evidence)
        self.assertIn("eventTime", result.source_timestamps)


class ConfirmationRealModelInputsTest(unittest.IsolatedAsyncioTestCase):
    """Exercise the raw-input reuse paths against the real checked-in models."""

    def setUp(self):
        from app.services import image_verification_service as ivs
        from app.services import bilstm_service as bs
        ivs.reset_image_verification_model_cache()
        bs.reset_bilstm_model_cache()

    def tearDown(self):
        from app.services import image_verification_service as ivs
        from app.services import bilstm_service as bs
        ivs.reset_image_verification_model_cache()
        bs.reset_bilstm_model_cache()

    @unittest.skipUnless(FIRE_IMG.is_file(), "fire fixture image missing")
    async def test_real_cnn_bytes_input_path(self):
        import base64

        from unittest.mock import patch as _patch

        cnn_path = Path(__file__).resolve().parents[2] / "ai-model" / "models" / "fire_cnn_v1.pt"
        if not cnn_path.is_file():
            self.skipTest("CNN checkpoint not present")
        b64 = base64.b64encode(FIRE_IMG.read_bytes()).decode("ascii")
        with _patch.object(config, "get_image_verification_model_name", return_value="fire_cnn_v1"), \
             _patch.object(config, "get_image_verification_model_path", return_value=str(cnn_path)):
            from app.services import image_verification_service as ivs
            ivs.reset_image_verification_model_cache()
            result = await cs.confirm_fire(
                _input(image_bytes_base64=b64, image_content_type="image/jpeg")
            )
        self.assertIsNotNone(result.cnn)
        self.assertEqual(result.cnn["status"], AI_IMAGE_VERIFICATION_FIRE)

    @unittest.skipUnless(
        (Path(__file__).resolve().parents[2] / "ai-model" / "models" / "fire_bilstm_v1.pt").is_file(),
        "BiLSTM checkpoint not present",
    )
    async def test_real_bilstm_sequence_input_path(self):
        from unittest.mock import patch as _patch

        seq = []
        for i in range(7):
            seq.append({
                "temperature": 31.0 + i * 0.5,
                "humidity": 55.0 - i,
                "wind_speed": 14.0,
                "rain": 0.0,
                "ffmc": 70.0 + i,
                "dmc": 10.0 + i,
                "dc": 30.0 + i,
                "isi": 3.0,
                "bui": 12.0 + i,
            })
        with _patch.object(config, "get_bilstm_model_name", return_value="fire_bilstm_v1"), \
             _patch.object(
                 config,
                 "get_bilstm_model_path",
                 return_value=str(
                     Path(__file__).resolve().parents[2]
                     / "ai-model" / "models" / "fire_bilstm_v1.pt"
                 ),
             ):
            from app.services import bilstm_service as bs
            bs.reset_bilstm_model_cache()
            result = await cs.confirm_fire(
                _input(
                    temporal_sequence=seq,
                    region="Bejaia",
                    cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE),
                )
            )
        self.assertIsNotNone(result.bilstm)
        self.assertEqual(result.bilstm["status"], AI_BILSTM_STATUS_OK)
        self.assertTrue(result.future_risk)


class ConfirmationSemanticsTest(unittest.IsolatedAsyncioTestCase):
    async def test_no_probability_averaging_worth(self):
        # HIGH risk (0.85) + CNN FIRE must NOT collapse to a blended score;
        # it stays on the policy table (PROBABLE via IMAGE_WITH_ELEVATED_RISK).
        result = await cs.confirm_fire(
            _input(
                cnn_result=_cnn(AI_IMAGE_VERIFICATION_FIRE, confidence=0.3),
                bilstm_result=_bil(level="HIGH", prob=0.85),
            )
        )
        self.assertEqual(result.verdict, cs.VERDICT_PROBABLE)
        self.assertEqual(result.reason_code, "IMAGE_WITH_ELEVATED_RISK")
        self.assertEqual(result.cnn["confidence"], 0.3)
        self.assertNotIn("fusedProbability", result.model_dump())

    async def test_uncertain_cnn_degrades_honestly(self):
        result = await cs.confirm_fire(_input(cnn_result=_cnn(AI_IMAGE_VERIFICATION_UNCERTAIN)))
        self.assertEqual(result.verdict, cs.VERDICT_NO_CURRENT_FIRE_EVIDENCE)


if __name__ == "__main__":
    unittest.main(verbosity=2)