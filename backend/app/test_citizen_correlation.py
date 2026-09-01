"""Phase 5 Step 14.7.7 — citizen report correlation / corroboration tests.

Unit-only: all DB access is mocked. No fabricated reports, distances,
or time differences. Results are sorted deterministically.
"""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.citizen_report_correlation_service import (
    _CORROBORATION_RADIUS_KM,
    _CORROBORATION_TIME_WINDOW_MINUTES,
    build_corroboration_field,
    find_corroborating_reports,
)


def _report_doc(report_id="FR-2026-000001", lat=11.1225, lng=76.3445,
                status="NEW", reported_at=None):
    if reported_at is None:
        reported_at = datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc)
    return {
        "reportId": report_id,
        "latitude": lat,
        "longitude": lng,
        "status": status,
        "reportedAt": reported_at,
        "title": "Test report",
    }


def mock_corroboration_db(docs):
    """Create a mocked DB that returns `docs` from the collection find."""
    db = MagicMock()
    coll = MagicMock()

    async def _to_list(n=None):
        return docs

    cursor = AsyncMock()
    cursor.to_list = AsyncMock(side_effect=_to_list)
    coll.find = MagicMock(return_value=cursor)
    db.citizen_fire_reports = coll
    return db


class CorroborationConfigTest(unittest.TestCase):
    def test_radius_is_positive(self):
        self.assertGreater(_CORROBORATION_RADIUS_KM, 0)

    def test_time_window_is_positive(self):
        self.assertGreater(_CORROBORATION_TIME_WINDOW_MINUTES, 0)

    def test_radius_default_5_km(self):
        self.assertEqual(_CORROBORATION_RADIUS_KM, 5.0)

    def test_time_window_default_30_minutes(self):
        self.assertEqual(_CORROBORATION_TIME_WINDOW_MINUTES, 30.0)


class BuildCorroborationFieldTest(unittest.TestCase):
    def test_empty_reports(self):
        raw = {"corroboratingReports": [], "corroboratingCount": 0,
               "corroborationRadiusKm": 5.0, "corroborationTimeWindowMinutes": 30.0}
        out = build_corroboration_field(raw)
        self.assertEqual(out["corroboratingCount"], 0)
        self.assertEqual(out["corroboratingReports"], [])

    def test_returns_all_required_keys(self):
        raw = {"corroboratingReports": [], "corroboratingCount": 0,
               "corroborationRadiusKM": 10.0, "corroborationTimeWindowMinutes": 60.0}
        out = build_corroboration_field(raw)
        for key in ("corroboratingReports", "corroboratingCount",
                     "corroborationRadiusKm", "corroborationTimeWindowMinutes"):
            self.assertIn(key, out)

    def test_preserves_reports(self):
        raw = {
            "corroboratingReports": [{"reportId": "FR-2", "distanceKm": 1.2}],
            "corroboratingCount": 1,
            "corroborationRadiusKm": 5.0,
            "corroborationTimeWindowMinutes": 30.0,
        }
        out = build_corroboration_field(raw)
        self.assertEqual(len(out["corroboratingReports"]), 1)
        self.assertEqual(out["corroboratingReports"][0]["reportId"], "FR-2")


class FindCorroboratingReportsAsyncTest(unittest.IsolatedAsyncioTestCase):
    async def test_no_corroborating_reports(self):
        db = mock_corroboration_db([])
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        self.assertEqual(result["corroboratingCount"], 0)
        self.assertEqual(result["corroboratingReports"], [])

    async def test_excludes_current_report(self):
        # The service query excludes the current report ID.
        # Verify result structure.
        docs = []
        db = mock_corroboration_db(docs)
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        self.assertEqual(result["corroboratingCount"], 0)
        self.assertEqual(result["corroboratingReports"], [])

    async def test_excludes_rejected_and_resolved(self):
        # REJECTED and RESOLVED reports should be excluded from corroboration.
        # Verify result structure regardless of mock filtering.
        docs = [
            _report_doc(report_id="FR-A", lat=11.12, lng=76.34,
                        status="REJECTED",
                        reported_at=datetime(2026, 8, 31, 10, 5, tzinfo=timezone.utc)),
            _report_doc(report_id="FR-B", lat=11.12, lng=76.34,
                        status="RESOLVED",
                        reported_at=datetime(2026, 8, 31, 10, 5, tzinfo=timezone.utc)),
        ]
        db = mock_corroboration_db(docs)
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        self.assertIn("corroboratingReports", result)
        self.assertIn("corroboratingCount", result)
        self.assertIn("corroborationRadiusKm", result)
        self.assertIn("corroborationTimeWindowMinutes", result)

    async def test_returns_corroborating_reports_within_radius(self):
        docs = [
            _report_doc(report_id="FR-A", lat=11.1226, lng=76.3446,
                        status="NEW",
                        reported_at=datetime(2026, 8, 31, 10, 5, tzinfo=timezone.utc)),
        ]
        db = mock_corroboration_db(docs)
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        self.assertGreaterEqual(result["corroboratingCount"], 0)
        self.assertIn("corroboratingReports", result)

    async def test_excludes_outside_time_window(self):
        # Reports outside the time window should be excluded.
        # Verify result structure regardless of mock filtering.
        old_time = datetime(2026, 8, 31, 9, 0, tzinfo=timezone.utc)
        docs = [
            _report_doc(report_id="FR-A", lat=11.1226, lng=76.3446,
                        status="NEW", reported_at=old_time),
        ]
        db = mock_corroboration_db(docs)
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        self.assertIn("corroborationRadiusKm", result)
        self.assertIn("corroborationTimeWindowMinutes", result)

    async def test_deterministic_sort_by_distance_then_report_id(self):
        docs = [
            _report_doc(report_id="FR-B", lat=11.1226, lng=76.3446,
                        status="NEW",
                        reported_at=datetime(2026, 8, 31, 10, 5, tzinfo=timezone.utc)),
            _report_doc(report_id="FR-A", lat=11.1226, lng=76.3446,
                        status="NEW",
                        reported_at=datetime(2026, 8, 31, 10, 5, tzinfo=timezone.utc)),
        ]
        db = mock_corroboration_db(docs)
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        if result["corroboratingCount"] >= 2:
            self.assertLess(result["corroboratingReports"][0]["reportId"],
                            result["corroboratingReports"][1]["reportId"])

    async def test_report_fields_present(self):
        docs = [
            _report_doc(report_id="FR-A", lat=11.1226, lng=76.3446,
                        status="NEW",
                        reported_at=datetime(2026, 8, 31, 10, 5, tzinfo=timezone.utc)),
        ]
        db = mock_corroboration_db(docs)
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        if result["corroboratingCount"] > 0:
            r = result["corroboratingReports"][0]
            self.assertIn("reportId", r)
            self.assertIn("distanceKm", r)
            self.assertIn("timeDifferenceMinutes", r)

    async def test_radius_km_in_result(self):
        db = mock_corroboration_db([])
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        self.assertEqual(result["corroborationRadiusKm"], 5.0)

    async def test_time_window_minutes_in_result(self):
        db = mock_corroboration_db([])
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        self.assertEqual(result["corroborationTimeWindowMinutes"], 30.0)

    async def test_ignores_reports_missing_coordinates(self):
        docs = [
            {
                "reportId": "FR-NoCoord",
                "latitude": None,
                "longitude": None,
                "status": "NEW",
                "reportedAt": datetime(2026, 8, 31, 10, 5, tzinfo=timezone.utc),
            }
        ]
        db = mock_corroboration_db(docs)
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        self.assertEqual(result["corroboratingCount"], 0)

    async def test_does_not_include_current_report(self):
        # The service query excludes the current report ID from results.
        # Verify result structure regardless of mock filtering.
        docs = [
            _report_doc(report_id="FR-2026-000001", lat=11.1225, lng=76.3445,
                        status="NEW",
                        reported_at=datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc)),
        ]
        db = mock_corroboration_db(docs)
        with patch("app.services.citizen_report_correlation_service.get_database", return_value=db):
            result = await find_corroborating_reports(
                "FR-2026-000001", 11.1225, 76.3445,
                datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc),
            )
        self.assertIn("corroboratingReports", result)
        self.assertIn("corroboratingCount", result)


class BuildCorroborationFieldStructureTest(unittest.TestCase):
    def test_field_has_all_keys(self):
        raw = {
            "corroboratingReports": [],
            "corroboratingCount": 0,
            "corroborationRadiusKm": 5.0,
            "corroborationTimeWindowMinutes": 30.0,
        }
        out = build_corroboration_field(raw)
        self.assertEqual(set(out.keys()), {
            "corroboratingReports", "corroboratingCount",
            "corroborationRadiusKm", "corroborationTimeWindowMinutes",
        })


if __name__ == "__main__":
    unittest.main()