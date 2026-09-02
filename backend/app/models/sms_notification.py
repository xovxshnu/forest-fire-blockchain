"""SMS notification / audit model (Phase 6 — targeted SMS safety alerts).

A record per attempted SMS to a single recipient. Used both to report results
and to deduplicate: no two alerts are ever sent for the same
(incidentId, recipientId, alertType) tuple.

Privacy:
  * `recipientId` is the DemoUser id — never a raw phone number.
  * Raw phone numbers are NOT stored in this audit model and are never logged
    by the SMS service. The provider reference uses only the masked phone
    (e.g. +91********10) for operator visibility.
  * No provider secrets (API keys, auth tokens, sender secrets) are ever
    stored or logged.
"""
from datetime import datetime
from typing import Optional

from pydantic import Field

from app.models.base import CamelModel

# Alert statuses.
SMS_STATUS_PENDING = "PENDING"
SMS_STATUS_SENT = "SENT"
SMS_STATUS_FAILED = "FAILED"
SMS_STATUS_SKIPPED = "SKIPPED"
SMS_STATUS_DUPLICATE = "DUPLICATE"
SMS_STATUS_DISABLED = "DISABLED"
SMS_STATUS_DRY_RUN = "DRY_RUN"

# Delivery states.
DELIVERY_REAL = "real"
DELIVERY_DRY_RUN = "dry_run"

# Provider availability / status vocabulary.
SMS_PROVIDER_OK = "OK"
SMS_PROVIDER_NOT_CONFIGURED = "NOT_CONFIGURED"
SMS_PROVIDER_UNAVAILABLE = "UNAVAILABLE"
SMS_PROVIDER_TIMEOUT = "TIMEOUT"
SMS_PROVIDER_REJECTED = "REJECTED"

# Default demo alert message template. Clearly marked as a DEMONSTRATION alert
# and explicitly NOT an official government emergency warning.
DEFAULT_ALERT_TEMPLATE = (
    "DEMO FOREST FIRE ALERT: A fire has been detected near your registered area. "
    "You may be inside the predicted danger zone. Move away from the affected "
    "forest area and follow local authority instructions. This is a demonstration "
    "alert and is NOT an official government emergency warning."
)

ALERT_TYPE_FIRE = "fire_danger_zone"


class SmsNotificationCreate(CamelModel):
    """Internal creation payload — the service never accepts a public phone."""

    incident_id: str
    fire_id: Optional[str] = None
    recipient_id: str
    recipient_display: str = ""
    provider: str
    alert_type: str = Field(default=ALERT_TYPE_FIRE)
    message: str
    status: str = SMS_STATUS_PENDING
    created_at: datetime


class SmsNotification(CamelModel):
    """Persisted audit row for one SMS attempt (no raw phone, no secrets)."""

    id: str
    incident_id: str
    fire_id: Optional[str] = None
    recipient_id: str
    recipient_display: str = ""
    provider: str
    alert_type: str
    message: str
    status: str
    error_category: Optional[str] = None
    provider_message_id: Optional[str] = None
    phone_masked: str = ""
    created_at: datetime
    sent_at: Optional[datetime] = None


class SmsNotificationOut(CamelModel):
    """API-visible projection — strictly no raw phone numbers."""

    id: str
    recipient_id: str
    recipient_display: str = ""
    provider: str
    status: str
    alert_type: str = ALERT_TYPE_FIRE
    phone_masked: str = ""
    error_category: Optional[str] = None
    provider_message_id: Optional[str] = None


class SmsNotifyInput(CamelModel):
    """POST /sms/notify body.

    References an incident/fire plus the danger-zone polygon OR an existing
    geofence evaluation. The PUBLIC endpoint never accepts raw phone numbers —
    recipients are always derived from the DemoUser registry + Phase-5
    geofence result.
    """

    incident_id: Optional[str] = None
    fire_id: Optional[str] = None
    danger_zone_polygon: Optional[dict] = None
    # Optional inline registry; when omitted the registered demo_users
    # collection is loaded.
    users: Optional[list] = None
    alert_type: str = Field(default=ALERT_TYPE_FIRE)


class SmsNotifyResponse(CamelModel):
    """Result of a targeted alerting pass (no raw phone numbers)."""

    status: str  # provider-level: OK / NOT_CONFIGURED / UNAVAILABLE
    incident_id: Optional[str] = None
    fire_id: Optional[str] = None
    enabled: bool = False
    dry_run: bool = True
    provider: str = "dryrun"
    eligibility_status: Optional[str] = None  # mirrors a geofence status
    warning: Optional[str] = None
    total_evaluated: int = 0
    eligible_recipients: int = 0
    sent_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    duplicate_count: int = 0
    disabled_count: int = 0
    notifications: list = []  # list[SmsNotificationOut]
