"""Demo user registry model (Phase 5 — consent-based geofencing).

Hackathon registration model for demo students/residents whose fixed demo
coordinates may lie inside a Phase-4 predicted danger-zone polygon.

Privacy rules (enforced by the API surface, never by this model alone):
  * `phone` is the SMS reference for a LATER phase — it is stored so a future
    SMS step can use it, but raw phone numbers must NOT be serialized into any
    response and must NOT be logged. Always use `masked_phone()` for display.
  * Only `consent_sms == True` users may ever be eligible for SMS.
  * Location is a registered demo coordinate — NOT a live device location.
    No continuous tracking happens anywhere in this pipeline.
  * This is a SEPARATE model from CitizenFireReport, whose semantics are not
    modified.
"""
from datetime import datetime

from pydantic import Field

from app.models.base import CamelModel

ROLE_STUDENT = "student"
ROLE_RESIDENT = "resident"

MASK_TAIL_DIGITS = 2


def mask_phone(phone: str) -> str:
    """Return a display-safe phone mask (never the full number).

    Examples:
        "+919876543210" -> "+91********10"
        "+91 98765 43210" -> "+9********10"  (non-digits stripped for masking)
        ""               -> "*hidden*"
    """
    digits = [ch for ch in phone if ch.isdigit()]
    if not digits:
        return "*hidden*"
    tail = "".join(digits[-MASK_TAIL_DIGITS:])
    prefix = "+" if phone.lstrip().startswith("+") else ""
    stars = "*" * max(3, len(digits) - MASK_TAIL_DIGITS)
    return f"{prefix}{stars}{tail}"


class DemoUser(CamelModel):
    """Registered demo student/resident record.

    `phone` is intentionally part of this persistence-level model (needed by a
    future SMS phase) but is NEVER returned by the geofence API — responses use
    `GeofencedUser` / `DemoUserSafe`, neither of which carries a raw phone.
    """

    id: str
    name: str
    phone: str = Field(default="", min_length=0)
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    consent_sms: bool = False
    role: str = ROLE_RESIDENT
    district: str = ""
    created_at: datetime
    updated_at: datetime

    def masked_phone(self) -> str:
        """Display-safe phone reference — never the full number."""
        return mask_phone(self.phone)


class DemoUserSafe(CamelModel):
    """Demo/admin-view projection of a registered user — no raw phone number.

    Only a masked SMS reference is exposed for operator visibility.
    """

    id: str
    name: str
    district: str = ""
    role: str = ROLE_RESIDENT
    consent_sms: bool = False
    latitude: float
    longitude: float
    created_at: datetime
    updated_at: datetime
    phone_masked: str

    @classmethod
    def from_user(cls, user: DemoUser) -> "DemoUserSafe":
        return cls(
            id=user.id,
            name=user.name,
            district=user.district,
            role=user.role,
            consent_sms=user.consent_sms,
            latitude=user.latitude,
            longitude=user.longitude,
            created_at=user.created_at,
            updated_at=user.updated_at,
            phone_masked=user.masked_phone(),
        )