"""Phase 6 — targeted SMS alert tests.

All provider interactions are MOCKED or use the built-in DryRunSmsProvider.
No real SMS is ever sent during automated tests.

Covers the 15 required scenarios:
 1. consenting user inside zone -> SMS eligible
 2. consenting user outside     -> no SMS
 3. non-consenting user inside  -> no SMS
 4. invalid phone               -> rejected (SKIPPED, invalid_phone)
 5. SMS disabled                -> no provider call
 6. dry-run                     -> simulated delivery only
 7. real provider success       -> SENT
 8. provider failure            -> FAILED
 9. provider timeout            -> FAILED
10. duplicate incident/recipient-> no duplicate SMS
11. multiple eligible students
12. no eligible students
13. no raw phone leakage in API response/logging
14. Phase-5 geofence compatibility
15. existing tests remain unaffected (full-suite regression runs elsewhere)
"""
import asyncio
import unittest
from datetime import datetime, timezone
from typing import Dict, List, Optional
from unittest.mock import patch

from app.models.sms_notification import (
    ALERT_TYPE_FIRE,
    SMS_PROVIDER_NOT_CONFIGURED,
    SMS_PROVIDER_OK,
    SMS_STATUS_DUPLICATE,
    SMS_STATUS_DRY_RUN,
    SMS_STATUS_FAILED,
    SMS_STATUS_SENT,
    SMS_STATUS_SKIPPED,
    SmsNotification,
    SmsNotifyInput,
    SmsNotifyResponse,
)
from app.models.user import ROLE_RESIDENT, DemoUser
from app.routes.sms import sms_notify
from app.services.sms_service import (
    DryRunSmsProvider,
    ProviderRejected,
    ProviderTimeout,
    ProviderUnavailable,
    RealSmsProvider,
    SmsNotificationService,
    validate_phone,
)

NOW = datetime.now(timezone.utc)

# Simple rectangle polygon around (11.0168, 76.9558).
POLY = {
    "type": "Polygon",
    "coordinates": [
        [
            [76.90, 11.00],
            [77.02, 11.00],
            [77.02, 11.04],
            [76.90, 11.04],
            [76.90, 11.00],
        ]
    ],
}

INSIDE = (11.0168, 76.9558)
OUTSIDE = (11.5, 77.5)


def user(**kw) -> DemoUser:
    base = dict(
        id="u1", name="Test Student", phone="+919876543210",
        latitude=INSIDE[0], longitude=INSIDE[1], consent_sms=True,
        role=ROLE_RESIDENT, district="Nilgiris",
        created_at=NOW, updated_at=NOW,
    )
    base.update(kw)
    return DemoUser(**base)


class MemoryStorage:
    """In-memory stand-in for SmsNotificationRepository (hermetic tests)."""

    def __init__(self):
        self.records: List[SmsNotification] = []

    async def already_sent(self, incident_id, recipient_id, alert_type) -> bool:
        return any(
            r.incident_id == incident_id
            and r.recipient_id == recipient_id
            and r.alert_type == alert_type
            and r.status == SMS_STATUS_SENT
            for r in self.records
        )

    async def save(self, n: SmsNotification) -> SmsNotification:
        self.records.append(n)
        return n

    async def list_by_incident(self, incident_id):
        return [r for r in self.records if r.incident_id == incident_id]


class FakeProvider:
    """Controllable fake provider for real-delivery tests (never sends SMS)."""

    delivery_mode = "real"
    provider_id = "real"

    def __init__(self, behavior: str = "ok", provider_msg_id="msg-123"):
        self.behavior = behavior
        self.result = provider_msg_id
        self.calls: List[tuple] = []

    def deliver(self, phone, message, sender=None) -> str:
        self.calls.append((phone, message, sender))
        if self.behavior == "fail":
            raise ProviderUnavailable("provider down")
        if self.behavior == "timeout":
            raise ProviderTimeout("timed out")
        if self.behavior == "reject":
            raise ProviderRejected("HTTP 400")
        return self.result


def run(coro):
    return asyncio.run(coro)


class SmsRecipientSelectionTest(unittest.TestCase):
    def test_01_consenting_inside_eligible(self):
        svc = SmsNotificationService(storage=MemoryStorage())
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.eligibility_status, "OK")
        self.assertEqual(r.eligible_recipients, 1)
        self.assertEqual(r.sent_count, 1)  # dry-run simulated send
        self.assertEqual(r.notifications[0].status, SMS_STATUS_DRY_RUN)

    def test_02_consenting_outside_no_sms(self):
        svc = SmsNotificationService(storage=MemoryStorage())
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1", users=[user(latitude=OUTSIDE[0], longitude=OUTSIDE[1])],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.eligible_recipients, 0)
        self.assertEqual(r.sent_count, 0)
        self.assertEqual(r.notifications, [])

    def test_03_non_consenting_inside_no_sms(self):
        svc = SmsNotificationService(storage=MemoryStorage())
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1",
                users=[user(consent_sms=False)],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.eligible_recipients, 0)
        self.assertEqual(r.notifications, [])

    def test_04_invalid_phone_rejected(self):
        svc = SmsNotificationService(storage=MemoryStorage())
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1",
                users=[user(phone="not-a-phone")],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.eligible_recipients, 0)
        self.assertEqual(r.sent_count, 0)
        self.assertEqual(r.skipped_count, 1)
        self.assertEqual(r.notifications[0].status, SMS_STATUS_SKIPPED)
        self.assertEqual(r.notifications[0].error_category, "invalid_phone")

    def test_04b_validate_phone(self):
        self.assertTrue(validate_phone("+919876543210"))
        self.assertFalse(validate_phone(""))
        self.assertFalse(validate_phone("not-a-phone"))
        self.assertFalse(validate_phone("1234"))


class SmsModeTest(unittest.TestCase):
    def test_05_sms_disabled_no_provider_call(self):
        storage = MemoryStorage()
        fake = FakeProvider()
        svc = SmsNotificationService(storage=storage, provider=fake)
        with patch("app.services.sms_service.config.sms_enabled", return_value=False), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.status, SMS_PROVIDER_NOT_CONFIGURED)
        self.assertEqual(r.sent_count, 0)
        self.assertEqual(r.enabled, False)
        self.assertEqual(fake.calls, [])  # provider never invoked

    def test_05b_real_fails_when_disabled(self):
        storage = MemoryStorage()
        fake = FakeProvider()
        svc = SmsNotificationService(storage=storage, provider=fake)
        with patch("app.services.sms_service.config.sms_enabled", return_value=False), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=False):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.status, SMS_PROVIDER_NOT_CONFIGURED)
        self.assertEqual(fake.calls, [])

    def test_06_dry_run_simulated_only(self):
        storage = MemoryStorage()
        fake = FakeProvider()
        svc = SmsNotificationService(storage=storage, provider=fake)
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.dry_run, True)
        self.assertEqual(r.sent_count, 1)
        self.assertEqual(r.notifications[0].status, SMS_STATUS_DRY_RUN)
        self.assertEqual(fake.calls, [])  # no real delivery even though fake was injected


class SmsDeliveryTest(unittest.TestCase):
    def test_07_real_provider_success(self):
        storage = MemoryStorage()
        fake = FakeProvider("ok", "real-msg-1")
        svc = SmsNotificationService(storage=storage, provider=fake)
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=False):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.dry_run, False)
        self.assertEqual(r.status, SMS_PROVIDER_OK)
        self.assertEqual(r.sent_count, 1)
        self.assertEqual(r.failed_count, 0)
        self.assertEqual(r.notifications[0].status, SMS_STATUS_SENT)
        self.assertEqual(r.notifications[0].provider_message_id, "real-msg-1")
        self.assertEqual(len(fake.calls), 1)
        # Provider interactions never include secrets or raw-full digits beyond the
        # phone being delivered (which is the legitimate recipient reference).
        phone, message, sender = fake.calls[0]
        self.assertNotIn("API_KEY", message)
        self.assertNotIn("apikey", message)
        self.assertNotIn("secret", message)

    def test_08_provider_failure_reported_failed(self):
        storage = MemoryStorage()
        fake = FakeProvider("fail")
        svc = SmsNotificationService(storage=storage, provider=fake)
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=False):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.sent_count, 0)
        self.assertEqual(r.failed_count, 1)
        self.assertEqual(r.notifications[0].status, SMS_STATUS_FAILED)
        self.assertEqual(r.notifications[0].error_category, "provider_unavailable")

    def test_09_provider_timeout_reported_failed(self):
        storage = MemoryStorage()
        fake = FakeProvider("timeout")
        svc = SmsNotificationService(storage=storage, provider=fake)
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=False):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.failed_count, 1)
        self.assertEqual(r.notifications[0].status, SMS_STATUS_FAILED)
        self.assertEqual(r.notifications[0].error_category, "timeout")

    def test_10_duplicate_incident_recipient_not_resent(self):
        storage = MemoryStorage()
        # Manual-inject a previously SENT audit record for this recipient.
        sent = SmsNotification(
            id="n-1",
            incident_id="INC-1",
            recipient_id="u1",
            recipient_display="Test Student",
            provider="real",
            alert_type=ALERT_TYPE_FIRE,
            message="DEMO FOREST FIRE ALERT (INC-1): ...",
            status=SMS_STATUS_SENT,
            phone_masked=user().masked_phone(),
            created_at=NOW,
            sent_at=NOW,
            provider_message_id="old-1",
        )
        run(storage.save(sent))
        fake = FakeProvider("ok")
        svc = SmsNotificationService(storage=storage, provider=fake)
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=False):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.duplicate_count, 1)
        self.assertEqual(r.sent_count, 0)
        self.assertEqual(r.notifications[0].status, SMS_STATUS_DUPLICATE)
        self.assertEqual(fake.calls, [])  # no second SMS


class SmsAggregateTest(unittest.TestCase):
    def test_11_multiple_eligible_students(self):
        users = [
            user(id=f"u{i}", latitude=INSIDE[0], longitude=INSIDE[1],
                 phone=f"+9198765432{i}1") for i in range(3)
        ]
        svc = SmsNotificationService(storage=MemoryStorage())
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1", users=users, danger_zone_polygon=POLY,
                alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.eligible_recipients, 3)
        self.assertEqual(r.sent_count, 3)
        self.assertEqual(set(pn.recipient_id for pn in r.notifications),
                         {u.id for u in users})

    def test_12_no_eligible_students(self):
        svc = SmsNotificationService(storage=MemoryStorage())
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1", users=[user(latitude=OUTSIDE[0], longitude=OUTSIDE[1])],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertEqual(r.eligible_recipients, 0)
        self.assertEqual(r.sent_count, 0)
        self.assertEqual(r.notifications, [])

    def test_13_no_raw_phone_leak(self):
        storage = MemoryStorage()
        svc = SmsNotificationService(storage=storage)
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1", users=[user(phone="+919876543210")],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        # API response has no raw number anywhere.
        text = repr(r.model_dump(mode="json"))
        self.assertNotIn("876543210", text)
        self.assertNotIn("9876543210", text)
        # Persisted audit rows carry only the masked phone.
        for rec in storage.records:
            self.assertNotIn("9876543210", repr(rec.model_dump(mode="json")))
            self.assertEqual(rec.phone_masked, "+**********10")

    def test_13b_mask_exposed_in_out(self):
        svc = SmsNotificationService(storage=MemoryStorage())
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()],
                danger_zone_polygon=POLY, alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertIn("****", r.notifications[0].phone_masked)
        self.assertNotIn("9876543210", r.notifications[0].phone_masked)
        self.assertEqual(r.notifications[0].phone_masked, "+**********10")

    def test_14_phase5_geofence_compatibility(self):
        # The exact Phase-5 sample flow: build the recipients via the geofence
        # then feed its polygon/users into the SMS service.
        from app.models.user import DemoUser
        from app.services.geofencing_service import DemoUserService
        from app.services.geofencing_service import GeofencingService

        samples = DemoUserService.sample_users()
        inside_ids = {
            g.id for g in GeofencingService.evaluate(samples, POLY).users
            if g.status == "INSIDE"
        }
        inside = [u for u in samples if u.id in inside_ids and u.consent_sms]
        svc = SmsNotificationService(storage=MemoryStorage())
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-DEMO", users=inside, danger_zone_polygon=POLY,
                alert_type=ALERT_TYPE_FIRE,
            ))
        # Filtered inside-set is passed; evaluate() re-checks inside status.
        self.assertEqual(r.status, SMS_PROVIDER_OK)
        self.assertEqual(r.eligibility_status, "OK")

    def test_14b_missing_polygon_is_unavailable(self):
        svc = SmsNotificationService(storage=MemoryStorage())
        with patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            r = run(svc.notify(
                incident_id="INC-1", users=[user()], danger_zone_polygon=None,
                alert_type=ALERT_TYPE_FIRE,
            ))
        self.assertNotEqual(r.status, SMS_PROVIDER_OK)
        self.assertTrue(r.warning)


class SmsApiTest(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_dry_run_via_handler(self):
        with patch("app.routes.sms.SmsNotificationService",
                   return_value=SmsNotificationService(storage=MemoryStorage())), \
             patch("app.services.sms_service.config.sms_enabled", return_value=True), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            resp = await sms_notify(
                SmsNotifyInput(
                    incident_id="INC-1",
                    danger_zone_polygon=POLY,
                    users=[user()],
                    alert_type=ALERT_TYPE_FIRE,
                )
            )
        self.assertIsInstance(resp, SmsNotifyResponse)
        self.assertEqual(resp.eligible_recipients, 1)
        self.assertEqual(resp.sent_count, 1)

    async def test_endpoint_disabled_by_default(self):
        with patch("app.routes.sms.SmsNotificationService",
                   return_value=SmsNotificationService(storage=MemoryStorage())), \
             patch("app.services.sms_service.config.sms_enabled", return_value=False), \
             patch("app.services.sms_service.config.sms_dry_run", return_value=True):
            resp = await sms_notify(
                SmsNotifyInput(incident_id="INC-1", danger_zone_polygon=POLY, users=[user()])
            )
        self.assertEqual(resp.status, SMS_PROVIDER_NOT_CONFIGURED)


class RealProviderTest(unittest.TestCase):
    def test_real_provider_parses_provider_id(self):
        provider = RealSmsProvider(api_key="testkey", send_over_http=lambda *a: (200, '{"id":"p-9"}'))
        self.assertEqual(provider.deliver("+919876543210", "hi", "demo"), "p-9")

    def test_real_provider_timeout_maps(self):
        def timeout_fn(*a):
            raise ProviderTimeout("slow")
        provider = RealSmsProvider(api_key="testkey", send_over_http=timeout_fn)
        with self.assertRaises(ProviderTimeout):
            provider.deliver("+919876543210", "hi", None)

    def test_real_provider_rejection_maps(self):
        provider = RealSmsProvider(api_key="testkey", send_over_http=lambda *a: (400, "bad"))
        with self.assertRaises(ProviderRejected):
            provider.deliver("+919876543210", "hi", None)

    def test_real_provider_requires_key(self):
        with self.assertRaises(Exception):
            RealSmsProvider(api_key="", send_over_http=lambda *a: (200, ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)