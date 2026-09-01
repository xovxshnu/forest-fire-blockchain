import unittest
import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, patch, MagicMock

# Import the logic we want to test
from app.routes.prediction import log_to_blockchain_and_ethereum
from app.models.alert import Alert

class TestAlertLinking(unittest.TestCase):
    def setUp(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

    def tearDown(self):
        self.loop.close()

    def test_high_risk_alert_creation(self):
        async def run_test():
            # Mock dependencies
            result = {"risk_level": "HIGH", "fire_probability": 0.85}
            zone_id = "test-zone"
            
            with patch('app.routes.prediction.BlockchainService.append_block', new_callable=AsyncMock) as mock_append:
                mock_append.return_value = MagicMock(id="block-123")
                mock_db = MagicMock()
                mock_alerts_collection = AsyncMock()
                mock_db.alerts = mock_alerts_collection
                
                with patch('app.routes.prediction.get_database', return_value=mock_db):
                    with patch('app.routes.prediction.ZoneService.get_zone_by_id', new_callable=AsyncMock) as mock_zone:
                        mock_zone.return_value = MagicMock(name="Test Zone")
                        mock_zone.return_value.name = "Test Zone"
                        
                        # Mock Ethereum and Blockchain service
                        with patch('app.routes.prediction.EthereumService') as mock_eth:
                            mock_eth.return_value.record_fire_event.return_value = {"transaction_status": "CONFIRMED"}
                            with patch('app.routes.prediction.BlockchainService.update_block_ethereum_data', new_callable=AsyncMock) as mock_update:
                                # Run target function
                                await log_to_blockchain_and_ethereum(result, zone_id)
                                
                                # Assertions
                                mock_alerts_collection.insert_one.assert_called_once()
                                inserted_alert = mock_alerts_collection.insert_one.call_args[0][0]
                                self.assertEqual(inserted_alert['blockchain_record_id'], "block-123")
                                self.assertEqual(inserted_alert['tier'], "critical_prevention_alert")
                    inserted_alert = mock_alerts_collection.insert_one.call_args[0][0]
                    self.assertEqual(inserted_alert['blockchain_record_id'], "block-123")
                    self.assertEqual(inserted_alert['tier'], "critical_prevention_alert")

        self.loop.run_until_complete(run_test())

if __name__ == '__main__':
    unittest.main()
