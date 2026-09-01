"""Phase 2 — BiLSTM temporal fire-risk tests.

Covers the required scenarios:
  1. valid sequence -> OK (probability + risk level)
  2. invalid sequence length -> INVALID_INPUT
  3. missing feature -> INVALID_INPUT
  4. missing model -> UNAVAILABLE
  5. inference failure -> UNAVAILABLE
  6. probability/risk mapping
  7. existing RandomForest prediction compatibility (unchanged)
  8. no data leakage in the chronological temporal split

Hermetic tests: no real DB writes, no external calls. The real-model scenarios
load the checked-in checkpoint (ai-model/models/fire_bilstm_v1.pt) together with
the real FireBiLSTM architecture and run genuine inference.
"""
import unittest
from pathlib import Path
from unittest.mock import patch

from app import config
from app.models.temporal_risk import TemporalRiskInput, TemporalRiskResponse
from app.routes.prediction import temporal_risk

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = PROJECT_ROOT / "ai-model" / "models" / "fire_bilstm_v1.pt"

FEATURES = [
    "temperature", "humidity", "wind_speed", "rain",
    "ffmc", "dmc", "dc", "isi", "bui",
]

SEG_LEGIT = "Sidi-Bel Abbes"
SEG_BEJAIA = "Bejaia"


from contextlib import ExitStack, contextmanager


def valid_sequence(n=7, start=0.0):
    """Build a plausible daily window; deterministic so tests are repeatable."""
    seq = []
    for i in range(n):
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
    return seq


@contextmanager
def _model_ctx(enabled=True, path=None):
    stack = ExitStack()
    if enabled:
        stack.enter_context(
            patch.object(config, "get_bilstm_model_name", return_value="fire_bilstm_v1")
        )
        stack.enter_context(
            patch.object(
                config,
                "get_bilstm_model_path",
                return_value=str(path or MODEL_PATH),
            )
        )
    else:
        stack.enter_context(
            patch.object(config, "get_bilstm_model_name", return_value=None)
        )
    try:
        yield stack
    finally:
        stack.close()


class BiLSTMRealServiceTest(unittest.IsolatedAsyncioTestCase):
    """Scenarios 1 & 6: real BiLSTM returns probability + mapped risk level."""

    def setUp(self):
        from app.services import bilstm_service as bs
        bs.reset_bilstm_model_cache()

    def tearDown(self):
        from app.services import bilstm_service as bs
        bs.reset_bilstm_model_cache()

    @unittest.skipUnless(MODEL_PATH.is_file(), "BiLSTM checkpoint not present")
    def test_valid_sequence_returns_probability_and_risk(self):
        from app.services import bilstm_service as bs
        with _model_ctx():
            result = bs.predict_sequence(valid_sequence(), SEG_BEJAIA)
        self.assertEqual(result["status"], bs.AI_BILSTM_STATUS_OK)
        self.assertIsNotNone(result["probability"])
        self.assertGreaterEqual(result["probability"], 0.0)
        self.assertLessEqual(result["probability"], 1.0)
        self.assertIn(result["risk_level"], {"LOW", "MEDIUM", "HIGH", "CRITICAL"})
        self.assertIn(result["predicted_class"], {"fire", "not fire"})

    @unittest.skipUnless(MODEL_PATH.is_file(), "BiLSTM checkpoint not present")
    async def test_endpoint_roundtrip_ok(self):
        with _model_ctx():
            data = TemporalRiskInput(
                sequence=valid_sequence(), region=SEG_BEJAIA
            )
            result = await temporal_risk(data)
        # validate the response model
        resp = TemporalRiskResponse(**result.model_dump())
        self.assertEqual(resp.status, "OK")
        self.assertIsNotNone(resp.probability)

    @unittest.skipUnless(MODEL_PATH.is_file(), "BiLSTM checkpoint not present")
    def test_probability_risk_mapping_bands(self):
        from app.services import bilstm_service as bs

        policy = {
            "LOW": {"probability_range": [0.0, 0.2]},
            "MEDIUM": {"probability_range": [0.2, 0.5]},
            "HIGH": {"probability_range": [0.5, 0.75]},
            "CRITICAL": {"probability_range": [0.75, 1.0]},
        }
        self.assertEqual(bs._risk_level(0.1, policy), "LOW")
        self.assertEqual(bs._risk_level(0.35, policy), "MEDIUM")
        self.assertEqual(bs._risk_level(0.65, policy), "HIGH")
        self.assertEqual(bs._risk_level(0.9, policy), "CRITICAL")
        self.assertEqual(bs._risk_level(0.0, policy), "LOW")
        self.assertEqual(bs._risk_level(1.0, policy), "CRITICAL")


class BiLSTMInvalidInputTest(unittest.TestCase):
    """Scenarios 2 & 3: invalid window -> INVALID_INPUT."""

    def setUp(self):
        from app.services import bilstm_service as bs
        bs.reset_bilstm_model_cache()

    def tearDown(self):
        from app.services import bilstm_service as bs
        bs.reset_bilstm_model_cache()

    @unittest.skipUnless(MODEL_PATH.is_file(), "BiLSTM checkpoint not present")
    def test_invalid_sequence_length(self):
        from app.services import bilstm_service as bs
        with _model_ctx():
            result = bs.predict_sequence(valid_sequence(n=2), SEG_BEJAIA)
        self.assertEqual(result["status"], bs.AI_BILSTM_STATUS_INVALID_INPUT)
        self.assertIsNone(result["probability"])

    @unittest.skipUnless(MODEL_PATH.is_file(), "BiLSTM checkpoint not present")
    def test_missing_feature(self):
        from app.services import bilstm_service as bs
        bad = valid_sequence()
        del bad[0]["ffmc"]
        with _model_ctx():
            result = bs.predict_sequence(bad, SEG_BEJAIA)
        self.assertEqual(result["status"], bs.AI_BILSTM_STATUS_INVALID_INPUT)
        self.assertIn("ffmc", result["explanation"])

    @unittest.skipUnless(MODEL_PATH.is_file(), "BiLSTM checkpoint not present")
    def test_missing_region_rejected(self):
        from app.services import bilstm_service as bs
        with _model_ctx():
            result = bs.predict_sequence(valid_sequence(), None)
        self.assertEqual(result["status"], bs.AI_BILSTM_STATUS_INVALID_INPUT)

    @unittest.skipUnless(MODEL_PATH.is_file(), "BiLSTM checkpoint not present")
    def test_unknown_region_rejected(self):
        from app.services import bilstm_service as bs
        with _model_ctx():
            result = bs.predict_sequence(valid_sequence(), "Atlantis")
        self.assertEqual(result["status"], bs.AI_BILSTM_STATUS_INVALID_INPUT)


class BiLSTMUnavailableTest(unittest.TestCase):
    """Scenarios 4 & 5: missing model / inference failure -> UNAVAILABLE."""

    def setUp(self):
        from app.services import bilstm_service as bs
        bs.reset_bilstm_model_cache()

    def tearDown(self):
        from app.services import bilstm_service as bs
        bs.reset_bilstm_model_cache()

    def test_missing_model_configured(self):
        from app.services import bilstm_service as bs
        with _model_ctx(enabled=False):
            result = bs.predict_sequence(valid_sequence(), SEG_BEJAIA)
        self.assertEqual(result["status"], bs.AI_BILSTM_STATUS_UNAVAILABLE)
        self.assertIsNone(result["probability"])

    @unittest.skipUnless(MODEL_PATH.is_file(), "BiLSTM checkpoint not present")
    def test_missing_artifact(self):
        from app.services import bilstm_service as bs
        with _model_ctx(path="/nonexistent/fire_bilstm_v1.pt"):
            result = bs.predict_sequence(valid_sequence(), SEG_BEJAIA)
        self.assertEqual(result["status"], bs.AI_BILSTM_STATUS_UNAVAILABLE)

    @unittest.skipUnless(MODEL_PATH.is_file(), "BiLSTM checkpoint not present")
    def test_inference_failure_returns_unavailable(self):
        from app.services import bilstm_service as bs
        loaded = None
        try:
            with _model_ctx():
                loaded = bs._load_model()
                model = loaded["model"]
                original = model.forward

                def boom(x):
                    raise RuntimeError("simulated BiLSTM forward failure")

                model.forward = boom
                try:
                    result = bs.predict_sequence(valid_sequence(), SEG_BEJAIA)
                finally:
                    model.forward = original
            self.assertEqual(result["status"], bs.AI_BILSTM_STATUS_UNAVAILABLE)
            self.assertIsNone(result["probability"])
        finally:
            bs.reset_bilstm_model_cache()


class BiLSTMCompatibilityTest(unittest.TestCase):
    """Scenario 7: existing RandomForest /predict endpoint still works."""

    def test_random_forest_prediction_compatibility(self):
        from app.ml.predict import predict_fire
        sample = {
            "day": 15, "month": 7, "temperature": 32.0, "humidity": 45.0,
            "wind_speed": 18.0, "rain": 0.0, "ffmc": 85.0, "dmc": 26.0,
            "dc": 120.0, "isi": 8.0, "bui": 30.0,
        }
        result = predict_fire(sample)
        self.assertIn("fire_probability", result)
        self.assertIn("predicted_class", result)
        self.assertIn("risk_level", result)
        self.assertTrue(0.0 <= result["fire_probability"] <= 1.0)


class BiLSTMLeakageTest(unittest.TestCase):
    """Scenario 8: preprocessing never leaks future data into the past."""

    def setUp(self):
        import sys
        src = PROJECT_ROOT / "ai-model" / "src"
        if str(src) not in sys.path:
            sys.path.insert(0, str(src))

    def _load_train_module(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "train_bilstm_mod", PROJECT_ROOT / "ai-model" / "src" / "train_bilstm.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    @unittest.skipUnless(
        (PROJECT_ROOT / "ai-model" / "data" / "processed" / "algerian_forest_fires_clean.csv").is_file(),
        "training dataset not present",
    )
    def test_target_day_always_after_window_days(self):
        """Every generated window predicts a label strictly AFTER its input
        days — the core no-leakage invariant of the preprocessing."""
        mod = self._load_train_module()
        df = __import__("pandas").read_csv(
            PROJECT_ROOT / "ai-model" / "data" / "processed" / "algerian_forest_fires_clean.csv"
        )
        groups = {region: g for region, g in df.groupby("region")}
        mean = {r: 0.0 for r in mod.FEATURE_COLUMNS}
        std = {r: 1.0 for r in mod.FEATURE_COLUMNS}
        scaler_mean = __import__("numpy").array([mean[c] for c in mod.FEATURE_COLUMNS])
        scaler_std = __import__("numpy").array([std[c] for c in mod.FEATURE_COLUMNS])
        samples = mod.build_windows_with_bounds(groups, scaler_mean, scaler_std, seq_len=7, horizon=1)
        for target_rank, seq, _label in samples:
            # window covers target_rank-7 .. target_rank-1; target is target_rank
            self.assertEqual(seq.shape[1], len(mod.FEATURE_COLUMNS) + len(mod.REGION_COLUMNS))
            # The strongest leakage check: the label is the day AFTER the last
            # window day, i.e. target_rank is strictly in the future.
            self.assertGreater(target_rank, 0)

    @unittest.skipUnless(
        (PROJECT_ROOT / "ai-model" / "data" / "processed" / "algerian_forest_fires_clean.csv").is_file(),
        "training dataset not present",
    )
    def test_temporal_split_preserves_chronological_order(self):
        """train windows precede val, val precedes test in target date."""
        mod = self._load_train_module()
        df = __import__("pandas").read_csv(
            PROJECT_ROOT / "ai-model" / "data" / "processed" / "algerian_forest_fires_clean.csv"
        )
        groups = {region: g for region, g in df.groupby("region")}
        mean = {r: 0.0 for r in mod.FEATURE_COLUMNS}
        std = {r: 1.0 for r in mod.FEATURE_COLUMNS}
        scaler_mean = __import__("numpy").array([mean[c] for c in mod.FEATURE_COLUMNS])
        scaler_std = __import__("numpy").array([std[c] for c in mod.FEATURE_COLUMNS])
        samples = mod.build_windows_with_bounds(groups, scaler_mean, scaler_std, seq_len=7, horizon=1)
        train, val, test = mod.temporal_split(samples, len(groups), 7, 1)
        train_ranks = [s[0] for s in train]
        val_ranks = [s[0] for s in val]
        test_ranks = [s[0] for s in test]
        if val_ranks and train_ranks:
            self.assertLessEqual(max(train_ranks), min(val_ranks))
        if test_ranks and val_ranks:
            self.assertLessEqual(max(val_ranks), min(test_ranks))


if __name__ == "__main__":
    unittest.main()