"""Targeted SMS safety alerts (Phase 6).

Sends real SMS to consenting demo students/residents whose registered
coordinates are INSIDE a Phase-4 PREDICTED danger-zone polygon.

Safety / privacy invariants (enforced here, not just documented):
  * SMS is DISABLED by default (sms_enabled()==False). No SMS is ever sent
    unless SMS_ENABLED=true.
  * Even when enabled, SMS runs in DRY-RUN unless SMS_DRY_RUN=false; dry-run
    logs the intent and records DRY_RUN, never delivering.
  * Only explicitly registered demo users with consent_sms=True, inside the
    polygon (via Phase-5 geofencing), with a validated phone, and not already
    notified for the same (incidentId, recipientId, alertType) are targeted.
  * Recipients are ALWAYS derived from the DemoUser registry + geofence
    result — the public endpoint never accepts raw phone numbers.
  * Raw phone numbers are never logged and never returned; the audit model and
    API projection carry only recipientId + phone_masked.
  * Provider credentials come only from environment variables and are never
    logged or stored.
  * Failures are reported honestly (FAILED / provider NOT_CONFIGURED /
    UNAVAILABLE) — a failed SMS is never reported as successful.

Provider abstraction: the service uses a thin SmsProvider interface so the
application is not coupled to a single vendor. DryRunSmsProvider is the
built-in default; RealSmsProvider talks to a configurable provider over HTTP
and is only constructed when explicitly configured.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from app import config
from app.models.sms_notification import (
    ALERT_TYPE_FIRE,
    DELIVERY_DRY_RUN,
    DELIVERY_REAL,
    DEFAULT_ALERT_TEMPLATE,
    SMS_PROVIDER_NOT_CONFIGURED,
    SMS_PROVIDER_OK,
    SMS_PROVIDER_REJECTED,
    SMS_PROVIDER_TIMEOUT,
    SMS_PROVIDER_UNAVAILABLE,
    SMS_STATUS_DISABLED,
    SMS_STATUS_DRY_RUN,
    SMS_STATUS_DUPLICATE,
    SMS_STATUS_FAILED,
    SMS_STATUS_PENDING,
    SMS_STATUS_SENT,
    SMS_STATUS_SKIPPED,
    SmsNotification,
    SmsNotificationCreate,
    SmsNotificationOut,
    SmsNotifyInput,
    SmsNotifyResponse,
)
from app.models.user import DemoUser
from app.services.geofencing_service import (
    GeofencingService,
    STATUS_INSIDE,
    TOP_OK,
    TOP_UNAVAILABLE,
)
from app.services.geo import validate_coordinates

# Provider identifiers.
PROVIDER_DRYRUN = "dryrun"
PROVIDER_REAL = "real"

# Message template.
ALERT_TEMPLATE = DEFAULT_ALERT_TEMPLATE

# Valid phone: optional +, 6-15 digits (E.164-ish range). Kept intentionally
# permissive for demo but strict enough to reject junk.
PHONE_RE = re.compile(r"^\+\d{6,15}$")


class SmsError(Exception):
    """Base error for SMS failures."""


class ProviderNotConfigured(SmsError):
    """Raised when a real provider is requested but not configured."""


class ProviderUnavailable(SmsError):
    """Raised when the provider cannot be reached (network/HTTP error)."""


class ProviderTimeout(ProviderUnavailable):
    """Raised when the provider times out."""


class ProviderRejected(SmsError):
    """Raised when the provider rejects the message."""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def validate_phone(phone: str) -> bool:
    """Return True only for a plausibly valid international phone number."""
    if not phone or not isinstance(phone, str):
        return False
    return PHONE_RE.match(phone.strip()) is not None


def format_message(*, alert_type: str, incident_id: Optional[str]) -> str:
    """Return the demo alert message for a given alert type.

    Always demo-labelled; never claims to be an official government warning.
    """
    msg = ALERT_TEMPLATE
    if incident_id:
        msg = msg.replace(
            "DEMO FOREST FIRE ALERT:", f"DEMO FOREST FIRE ALERT ({incident_id}):"
        )
    return msg


# ---------------------------------------------------------------------------
# Provider abstraction.
# ---------------------------------------------------------------------------


class SmsProvider:
    """Interface for an SMS delivery provider.

    `deliver(recipient, message, sender)` MUST:
      * return the provider message id on success,
      * raise ProviderNotConfigured / ProviderUnavailable / ProviderTimeout /
        ProviderRejected on failure (never return a false success).
    Provider secrets are only available to the concrete provider via config;
    they are never logged or returned.

    Dry-run behavior depends on the provider's delivery mode:
      * DryRunSmsProvider always simulates (DELIVERY_DRY_RUN).
      * RealSmsProvider sends for real (DELIVERY_REAL).
    The service coordinates enabled/dry-run at a higher level; a provider is
    only invoked when delivery is actually permitted.
    """

    provider_id: str = "abstract"
    delivery_mode: str = DELIVERY_REAL

    def deliver(self, recipient_phone: str, message: str, sender: Optional[str]) -> str:
        raise NotImplementedError


class DryRunSmsProvider(SmsProvider):
    """Built-in provider that simulates delivery without any network call.

    Produces a synthetic provider message id and does NOT contact any vendor.
    """

    provider_id = PROVIDER_DRYRUN
    delivery_mode = DELIVERY_DRY_RUN

    def __init__(self, *, sleep_secs: float = 0.0):
        self.sleep_secs = sleep_secs

    def deliver(self, recipient_phone: str, message: str, sender: Optional[str]) -> str:
        if self.sleep_secs:
            time.sleep(self.sleep_secs)
        # Simulated: never touches a phone network. Return a synthetic id.
        return f"dryrun-{uuid.uuid4().hex[:12]}"


class RealSmsProvider(SmsProvider):
    """HTTP-backed provider for a configurable vendor.

    The real provider is ONLY permitted to send when the caller has verified
    that SMS is enabled and not in dry-run. It reads API key / sender / base
    URL exclusively from environment configuration and never logs them.
    """

    provider_id = PROVIDER_REAL
    delivery_mode = DELIVERY_REAL

    def __init__(self, *, api_key: str, sender: Optional[str] = None,
                 base_url: Optional[str] = None,
                 send_over_http=None, timeout_secs: float = 10.0,
                 provider_name: str = PROVIDER_REAL):
        if not api_key:
            raise ProviderNotConfigured("SMS_PROVIDER_API_KEY not configured")
        self.api_key = api_key
        self.sender = sender
        self.base_url = base_url or "https://api.sms-provider.example/v1/sms"
        self.provider_name = provider_name
        self.timeout_secs = timeout_secs
        # Injectable transport for hermetic tests (never hits a real API).
        self._send_over_http = send_over_http or self._default_http

    @staticmethod
    def _default_http(payload: bytes, url: str, api_key: str, timeout: float) -> Tuple[int, str]:
        """Send via urllib; returns (status_code, text). Raises on I/O error."""
        request = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as exc:
            raise ProviderUnavailable(str(exc)) from exc

    def deliver(self, recipient_phone: str, message: str, sender: Optional[str]) -> str:
        body = json.dumps(
            {
                "to": recipient_phone,
                "from": sender or self.sender,
                "text": message,
            }
        ).encode("utf-8")
        try:
            status, text = self._send_over_http(
                body, self.base_url, self.api_key, self.timeout_secs
            )
        except ProviderTimeout:
            raise
        except ProviderUnavailable:
            raise
        except Exception:
            raise ProviderUnavailable("provider request failed unexpectedly") from None

        if 200 <= status < 300:
            provider_id = None
            try:
                parsed = json.loads(text)
                provider_id = parsed.get("id") or parsed.get("messageId")
            except (ValueError, AttributeError, TypeError):
                pass
            return provider_id or f"provider-{uuid.uuid4().hex[:12]}"
        if status in (408, 504):
            raise ProviderTimeout(f"provider timeout (HTTP {status})")
        raise ProviderRejected(f"provider rejected message (HTTP {status}): {text[:200]}")


def _build_provider() -> SmsProvider:
    """Build the configured provider, falling back to the built-in dry-run."""
    provider_name = config.sms_provider()
    if config.sms_enabled() and not config.sms_dry_run() and provider_name == PROVIDER_REAL:
        api_key = config.sms_api_key()
        if not api_key:
            return DryRunSmsProvider()
        return RealSmsProvider(api_key=api_key, sender=config.sms_sender(),
                               base_url=config.sms_base_url())
    return DryRunSmsProvider()


# ---------------------------------------------------------------------------
# Deduplication / persistence.
# ---------------------------------------------------------------------------


class SmsNotificationRepository:
    """MongoDB-backed audit store + deduplication guard (separate collection).

    Raw phone numbers are never serialized here; provider secrets never.
    """

    COLLECTION = "sms_notifications"

    @staticmethod
    def _now() -> datetime:
        return now_utc()

    @classmethod
    def to_doc(cls, n: SmsNotification) -> dict:
        return n.model_dump(mode="json", by_alias=True)

    @classmethod
    async def _coll(cls):
        from app.db import get_database

        return get_database()[cls.COLLECTION]

    @classmethod
    async def already_sent(cls, incident_id: str, recipient_id: str,
                           alert_type: str) -> bool:
        """True when the SAME alert was previously DELIVERED to this recipient.

        Only real deliveries (status=SENT) block a re-send. Dry-run records
        never block: a simulated run must not prevent the operator from later
        enabling and really delivering.
        """
        coll = await cls._coll()
        return (
            await coll.count_documents(
                {
                    "incidentId": incident_id,
                    "recipientId": recipient_id,
                    "alertType": alert_type,
                    "status": SMS_STATUS_SENT,
                }
            )
        ) > 0

    @classmethod
    async def save(cls, n: SmsNotification) -> SmsNotification:
        coll = await cls._coll()
        await coll.replace_one({"id": n.id}, cls.to_doc(n), upsert=True)
        return n

    @classmethod
    async def list_by_incident(cls, incident_id: str) -> List[SmsNotification]:
        coll = await cls._coll()
        docs = [d async for d in coll.find({"incidentId": incident_id})]
        return sorted(
            (SmsNotification.model_validate(d) for d in docs), key=lambda n: n.created_at
        )


# ---------------------------------------------------------------------------
# Orchestrator.
# ---------------------------------------------------------------------------


class SmsNotificationService:
    """Targets consenting demo users inside a predicted polygon with one SMS."""

    def __init__(self, *, storage=None, provider: Optional[SmsProvider] = None):
        self._storage = storage or SmsNotificationRepository
        self._provider = provider

    def _get_provider(self) -> SmsProvider:
        return self._provider if self._provider is not None else _build_provider()

    async def notify(
        self,
        *,
        incident_id: Optional[str],
        fire_id: Optional[str] = None,
        users: List[DemoUser],
        danger_zone_polygon: Optional[dict] = None,
        alert_type: str = ALERT_TYPE_FIRE,
    ) -> SmsNotifyResponse:
        enabled = config.sms_enabled()
        dry_run = config.sms_dry_run()
        provider = self._get_provider()
        max_recipients = config.sms_max_recipients()

        # Reuse Phase-5 geofencing to determine who is INSIDE (no duplication).
        geofence = GeofencingService.evaluate(
            users=users,
            danger_zone_polygon=danger_zone_polygon,
            incident_id=incident_id,
            fire_id=fire_id,
        )
        if geofence.status == TOP_UNAVAILABLE:
            return SmsNotifyResponse(
                status=SMS_PROVIDER_UNAVAILABLE,
                incident_id=incident_id,
                fire_id=fire_id,
                enabled=enabled,
                dry_run=dry_run,
                provider=provider.provider_id,
                eligibility_status=TOP_UNAVAILABLE,
                warning=geofence.warnings[0] if geofence.warnings else "unavailable",
            )
        if geofence.status != TOP_OK:
            return SmsNotifyResponse(
                status=SMS_PROVIDER_UNAVAILABLE,
                incident_id=incident_id,
                fire_id=fire_id,
                enabled=enabled,
                dry_run=dry_run,
                provider=provider.provider_id,
                eligibility_status=geofence.status,
                warning="cannot derive eligible recipients without a valid danger polygon",
            )

        # Inside consenting user ids from the geofence.
        inside_ids = {
            u.id for u in geofence.users if u.status == STATUS_INSIDE
        }
        # Map id -> registry user for phone lookups.
        by_id = {u.id: u for u in users}

        # Phone-invalid users (inside + consenting) are recorded as rejected
        # but are NOT part of the SMS-eligible set.
        invalid_phone_ids = sorted(
            uid for uid in inside_ids
            if uid in by_id and not validate_phone(by_id[uid].phone)
        )
        eligible_ids = sorted(
            uid for uid in inside_ids
            if uid in by_id and validate_phone(by_id[uid].phone)
        )
        # Rate-limit: bound how many recipients we process in one pass.
        recipients = eligible_ids[:max_recipients]

        message = format_message(alert_type=alert_type, incident_id=incident_id)

        response = SmsNotifyResponse(
            status=SMS_PROVIDER_OK,
            incident_id=incident_id,
            fire_id=fire_id,
            enabled=enabled,
            dry_run=dry_run,
            provider=provider.provider_id,
            eligibility_status=TOP_OK,
            total_evaluated=geofence.total_registered,
            eligible_recipients=len(recipients),
            notifications=[],
        )

        if not enabled:
            response.status = SMS_PROVIDER_NOT_CONFIGURED
            response.warning = "SMS is disabled (SMS_ENABLED != true); no SMS sent"
            response.disabled_count = len(recipients)
            return response

        # When delivery is real, forbid a dry-run provider (defense in depth).
        if not dry_run and provider.delivery_mode == DELIVERY_DRY_RUN:
            response.status = SMS_PROVIDER_NOT_CONFIGURED
            response.warning = (
                "SMS enabled but DNS configured to dry-run; no real SMS sent"
            )
            return response

        # Provider must be a real one when actually delivering.
        if not dry_run and provider.delivery_mode != DELIVERY_REAL:
            response.status = SMS_PROVIDER_NOT_CONFIGURED
            response.warning = "real provider not configured"
            return response

        if not dry_run:
            # Confirm the provider is the real HTTP provider with a credential.
            if isinstance(provider, DryRunSmsProvider):
                response.status = SMS_PROVIDER_NOT_CONFIGURED
                response.warning = "SMS_PROVIDER_API_KEY not configured (real delivery)"
                return response

        # Unknown alert type -> fail the whole pass honestly.
        if alert_type != ALERT_TYPE_FIRE:
            response.status = SMS_PROVIDER_UNAVAILABLE
            response.warning = f"unsupported alertType '{alert_type}'"
            return response

        sent = skipped = failed = duplicates = 0
        notifications: List[SmsNotificationOut] = []

        # Rejections for inside+consenting users with an invalid phone number.
        # Recorded as SKIPPED with error_category=invalid_phone; never sent,
        # never part of the eligible set.
        for uid in invalid_phone_ids:
            user = by_id[uid]
            skipped += 1
            notifications.append(
                SmsNotificationOut(
                    id=uuid.uuid4().hex, recipient_id=uid,
                    recipient_display=user.name, provider=provider.provider_id,
                    status=SMS_STATUS_SKIPPED, alert_type=alert_type,
                    phone_masked=user.masked_phone(),
                    error_category="invalid_phone",
                )
            )

        for uid in recipients:
            user = by_id[uid]

            # Dedup guard (incident + recipient + alertType).
            if incident_id and await self._storage.already_sent(
                incident_id, uid, alert_type
            ):
                duplicates += 1
                notifications.append(
                    SmsNotificationOut(
                        id=uuid.uuid4().hex, recipient_id=uid,
                        recipient_display=user.name, provider=provider.provider_id,
                        status=SMS_STATUS_DUPLICATE, alert_type=alert_type,
                        phone_masked=user.masked_phone(),
                    )
                )
                continue

            created = now_utc()
            record = SmsNotification(
                id=uuid.uuid4().hex,
                incident_id=incident_id or "",
                fire_id=fire_id,
                recipient_id=uid,
                recipient_display=user.name,
                provider=provider.provider_id,
                alert_type=alert_type,
                message=message,
                status=SMS_STATUS_PENDING,
                phone_masked=user.masked_phone(),
                created_at=created,
            )

            # Dry-run: simulate only, never deliver.
            if dry_run:
                provider_msg = f"dryrun-{record.id[:8]}"
                await self._storage.save(
                    record.model_copy(
                        update={"status": SMS_STATUS_DRY_RUN, "sent_at": now_utc(),
                                "provider_message_id": provider_msg}
                    )
                )
                sent += 1  # dry-run counts as a simulated send
                notifications.append(
                    SmsNotificationOut(
                        id=record.id, recipient_id=uid, recipient_display=user.name,
                        provider=provider.provider_id, status=SMS_STATUS_DRY_RUN,
                        alert_type=alert_type, phone_masked=user.masked_phone(),
                        provider_message_id=provider_msg,
                    )
                )
                continue

            # Real delivery.
            provider_msg_id: Optional[str] = None
            try:
                provider_msg_id = provider.deliver(user.phone, message, sender=config.sms_sender())
                status = SMS_STATUS_SENT
                error_category = None
                sent += 1
            except ProviderTimeout:
                status, error_category = SMS_STATUS_FAILED, "timeout"
                failed += 1
            except ProviderRejected:
                status, error_category = SMS_STATUS_FAILED, "provider_rejected"
                failed += 1
            except (ProviderUnavailable, ProviderNotConfigured):
                status, error_category = SMS_STATUS_FAILED, "provider_unavailable"
                failed += 1
            except Exception:
                status, error_category = SMS_STATUS_FAILED, "unknown"
                failed += 1
                provider_msg_id = None

            final = record.model_copy(
                update={
                    "status": status,
                    "provider_message_id": provider_msg_id,
                    "error_category": error_category,
                    "sent_at": now_utc() if status == SMS_STATUS_SENT else None,
                }
            )
            await self._storage.save(final)
            notifications.append(
                SmsNotificationOut(
                    id=record.id, recipient_id=uid, recipient_display=user.name,
                    provider=provider.provider_id, status=status, alert_type=alert_type,
                    phone_masked=user.masked_phone(), error_category=error_category,
                    provider_message_id=provider_msg_id,
                )
            )

        response.sent_count = sent
        response.skipped_count = skipped
        response.failed_count = failed
        response.duplicate_count = duplicates
        response.notifications = notifications
        return response
