"""Monitoring loop safety + MongoDB field-contract tests.

The zones collection is persisted in camelCase (monitoringEnabled,
riskScore, lastScannedAt, windSpeed), matching the CamelModel aliases.
These tests assert the loop discovers zones via that canonical field,
writes zone/history updates under the persisted contracts, prevents
duplicate blockchain events, and isolates per-zone failures.
"""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch, MagicMock
from app.services.monitoring_service import monitoring_loop

CANONICAL_DISCOVERY_QUERY = {"monitoringEnabled": True}


def _make_db(zones):
    """Return a mock DB whose zones.find() yields the given zone documents."""
    mock_db = MagicMock()
    mock_cursor = AsyncMock()
    mock_cursor.to_list.return_value = zones
    mock_db.zones.find.return_value = mock_cursor
    mock_db.zones.update_one = AsyncMock()
    mock_db.monitoring_history.insert_one = AsyncMock()
    return mock_db


class TestMonitoringSafety(unittest.IsolatedAsyncioTestCase):

    @patch("app.services.monitoring_service.log_to_blockchain_and_ethereum", new_callable=AsyncMock)
    @patch("app.services.monitoring_service.predict_fire")
    @patch("app.services.monitoring_service.get_database")
    async def test_duplicate_blockchain_prevention(self, mock_get_db, mock_predict, mock_log):
        """HIGH→HIGH must not log; HIGH→CRITICAL and LOW→HIGH must."""
        mock_db = _make_db([
            {"id": "ZONE1", "level": "high", "monitoringEnabled": True},
            {"id": "ZONE2", "level": "high", "monitoringEnabled": True},
            {"id": "ZONE3", "level": "low", "monitoringEnabled": True},
        ])
        mock_get_db.return_value = mock_db
        mock_predict.side_effect = [
            {"fire_probability": 0.8, "risk_level": "HIGH"},
            {"fire_probability": 0.95, "risk_level": "CRITICAL"},
            {"fire_probability": 0.8, "risk_level": "HIGH"},
        ]

        await monitoring_loop(once=True)

        self.assertEqual(mock_log.call_count, 2)
        self.assertTrue(any(call.args[1] == "ZONE2" for call in mock_log.call_args_list))
        self.assertTrue(any(call.args[1] == "ZONE3" for call in mock_log.call_args_list))

    @patch("app.services.monitoring_service.log_to_blockchain_and_ethereum", new_callable=AsyncMock)
    @patch("app.services.monitoring_service.predict_fire")
    @patch("app.services.monitoring_service.get_database")
    async def test_discovery_uses_canonical_monitoring_enabled_field(self, mock_get_db, mock_predict, mock_log):
        """The scheduler must query the persisted camelCase field so that
        monitored zones are discovered and disabled zones are never scanned."""
        mock_db = _make_db([
            {"id": "ZONE_A", "level": "low", "monitoringEnabled": True},
        ])
        mock_get_db.return_value = mock_db
        mock_predict.return_value = {"fire_probability": 0.3, "risk_level": "MEDIUM"}

        await monitoring_loop(once=True)

        mock_db.zones.find.assert_called_once_with(CANONICAL_DISCOVERY_QUERY, {"_id": False})

    @patch("app.services.monitoring_service.log_to_blockchain_and_ethereum", new_callable=AsyncMock)
    @patch("app.services.monitoring_service.predict_fire")
    @patch("app.services.monitoring_service.get_database")
    async def test_zone_updates_use_canonical_fields(self, mock_get_db, mock_predict, mock_log):
        """Zone riskScore/lastScannedAt are persisted in camelCase; the
        monitoring_history row uses the snake_case history contract."""
        mock_db = _make_db([
            {"id": "ZONE_B", "level": "low", "monitoringEnabled": True},
        ])
        mock_get_db.return_value = mock_db
        mock_predict.return_value = {"fire_probability": 0.6, "risk_level": "HIGH"}

        await monitoring_loop(once=True)

        update_call = mock_db.zones.update_one.call_args
        self.assertEqual(update_call.args[0], {"id": "ZONE_B"})
        zone_update = update_call.args[1]["$set"]
        self.assertIn("riskScore", zone_update)
        self.assertIn("lastScannedAt", zone_update)
        self.assertNotIn("risk_score", zone_update)
        self.assertNotIn("last_scanned_at", zone_update)
        self.assertEqual(zone_update["riskScore"], 0.6)
        self.assertEqual(zone_update["level"], "high")

        history = mock_db.monitoring_history.insert_one.call_args.args[0]
        self.assertEqual(history["zone_id"], "ZONE_B")
        self.assertEqual(history["risk_score"], 0.6)
        self.assertEqual(history["level"], "high")
        self.assertIn("scanned_at", history)

    @patch("app.services.monitoring_service.log_to_blockchain_and_ethereum", new_callable=AsyncMock)
    @patch("app.services.monitoring_service.predict_fire")
    @patch("app.services.monitoring_service.get_database")
    async def test_failing_zone_does_not_break_loop(self, mock_get_db, mock_predict, mock_log):
        """A failing sensor on one zone must not stop scanning the others."""
        mock_db = _make_db([
            {"id": "ZONE_X", "level": "low", "monitoringEnabled": True},
            {"id": "ZONE_Y", "level": "low", "monitoringEnabled": True},
        ])
        mock_get_db.return_value = mock_db
        mock_predict.side_effect = [
            RuntimeError("sensor timeout"),  # ZONE_X
            {"fire_probability": 0.8, "risk_level": "HIGH"},  # ZONE_Y
        ]

        await monitoring_loop(once=True)

        self.assertEqual(mock_log.call_count, 1)
        self.assertEqual(mock_log.call_args.args[1], "ZONE_Y")


if __name__ == '__main__':
    unittest.main()