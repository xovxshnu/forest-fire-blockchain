"""Citizen Fire Report — a user-submitted suspected forest-fire report.

The citizen reporting pipeline (Phase 5 Step 14.7.1) only captures the
REPORT at this stage. No identity is collected, no phone number is generated,
and coordinates come exclusively from the citizen's browser GPS or a chosen
location.

Status vocabulary (controlled — only NEW is produced in this step):
    NEW             freshly received report
    UNDER_REVIEW    being assessed by operators        (later steps)
    CORRELATED      cross-checked with FIRMS            (later steps)
    INCIDENT_CREATED promoted into an operational incident (later steps)
    RESOLVED        closed out                          (later steps)
    REJECTED        dismissed as invalid                (later steps)

Future fields (FIRMS correlation, AI risk, dedup, incidentId) are intentionally
NOT added yet — they belong to later steps and would be unused.
"""
from datetime import datetime
from typing import Optional

from pydantic import Field

from app.models.base import CamelModel

REPORT_STATUS_NEW = "NEW"
REPORT_STATUS_UNDER_REVIEW = "UNDER_REVIEW"
REPORT_STATUS_CORRELATED = "CORRELATED"
REPORT_STATUS_INCIDENT_CREATED = "INCIDENT_CREATED"
REPORT_STATUS_RESOLVED = "RESOLVED"
REPORT_STATUS_REJECTED = "REJECTED"


class CitizenFireReport(CamelModel):
    # Server-generated human-readable ID, e.g. FR-2026-000001. Never a client
    # value and never fabricated before the record is persisted.
    report_id: str

    title: str = Field(min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=1000)

    # Browser-GPS coordinates — strictly validated ranges, never inferred.
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)

    # Safe image reference (public API route), never an absolute filesystem
    # path. Opt-in image metadata only.
    image_url: Optional[str] = None
    image_filename: Optional[str] = None
    image_content_type: Optional[str] = None
    image_size: Optional[int] = None

    # Server-assigned (never a client-supplied timestamp).
    reported_at: datetime
    created_at: datetime
    updated_at: datetime

    status: str = REPORT_STATUS_NEW

    # Link to the promoted FireIncident — assigned ONLY by the server-side
    # incident promotion flow (Step 14.7.3), never by client input.
    incident_id: Optional[str] = None