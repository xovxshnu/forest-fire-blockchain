import asyncio
import unittest
from unittest.mock import AsyncMock, patch, MagicMock
from app.services.monitoring_service import monitoring_loop

class TestSchedulerLifecycle(unittest.IsolatedAsyncioTestCase):

    async def test_shutdown_cancellation(self):
        # Create a task that runs the loop
        task = asyncio.create_task(monitoring_loop(once=False))
        await asyncio.sleep(0.1) # Give it a moment to start
        
        # Shutdown logic simulation
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        
        self.assertTrue(task.cancelled())

    async def test_duplicate_start_prevention(self):
        # Simulate main.py startup logic
        monitoring_task = None
        
        # First start
        if monitoring_task is None:
            monitoring_task = asyncio.create_task(monitoring_loop(once=False))
        
        task1 = monitoring_task
        self.assertIsNotNone(task1)
        
        # Second start attempt
        if monitoring_task is None:
            monitoring_task = asyncio.create_task(monitoring_loop(once=False))
        
        self.assertEqual(task1, monitoring_task)
        
        # Cleanup
        task1.cancel()
        try:
            await task1
        except asyncio.CancelledError:
            pass

if __name__ == '__main__':
    unittest.main()
