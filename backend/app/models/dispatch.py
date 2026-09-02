"""Responder dispatch record (Phase 7 — responder notification / dispatch).

A dispatch is a recommendation (and only when explicitly permitted, an
assignment) of a verified response resource to a correlated fire incident.

The dispatch record carries its OWN lifecycle — RECOMMENDED → ASSIGNED →
DISPATCHED → ACKNOWLEDGED → ON_SCENE → RESOLVED — while the incident keeps its
existing lifecycle untouched: assignments are delegated to the existing
IncidentService.assign_resource, and incident status transitions are never
forced by this workflow.

Safety / honesty invariants:
  * A dispatch recommendation is never created for FUTURE_RISK-only,
    NO_CURRENT_FIRE_EVIDENCE, UNAVAILABLE, or unresolved/conflicting evidence.
  * Resources are always chosen from the existing ResponseResourceService
    search (verified, not test, not declared unavailable, within radius) — the
    caller can never dictate the responder identity.
  * The payload carries only public resource metadata. Private contact details
    are deliberately redacted (contactExcluded).
  * The default provider is always the built-in dry-run simulator; no phase-7
    code path can contact a real emergency dispatch channel.
"""
from datetime import datetime
from typing import Optional

from pydantic import Field

from app.models.base import CamelModel

# Dispatch-record lifecycle (own state machine; incident lifecycle untouched).
DISPATCH_STATUS_RECOMMENDED = "RECOMMENDED"
DISPATCH_STATUS_ASSIGNED = "ASSIGNED"
DISPATCH_STATUS_DISPATCHED = "DISPATCHED"
DISPATCH_STATUS_ACKNOWLEDGED = "ACKNOWLEDGED"
DISPATCH_STATUS_ON_SCENE = "ON_SCENE"
DISPATCH_STATUS_RESOLVED = "RESOLVED"
# Terminal (non-dispatch) outcomes — an explicit, auditable refusal.
DISPATCH_STATUS_NO_DISPATCH = "NO_DISPATCH"
DISPATCH_STATUS_CANCELLED = "CANCELLED"

# Statuses that represent a live dispatch (used by the duplicate guard).
DISPATCH_ACTIVE_STATUSES = {
    DISPATCH_STATUS_RECOMMENDED,
    DISPATCH_STATUS_ASSIGNED,
    DISPATCH_STATUS_DISPATCHED,
    DISPATCH_STATUS_ACKNOWLEDGED,
    DISPATCH_STATUS_ON_SCENE,
}

ALLOWED_DISPATCH_TRANSITIONS = {
    DISPATCH_STATUS_RECOMMENDED: {
        DISPATCH_STATUS_ASSIGNED,
        DISPATCH_STATUS_NO_DISPATCH,
        DISPATCH_STATUS_CANCELLED,
    },
    DISPATCH_STATUS_ASSIGNED: {
        DISPATCH_STATUS_DISPATCHED,
        DISPATCH_STATUS_CANCELLED,
    },
    DISPATCH_STATUS_DISPATCHED: {
        DISPATCH_STATUS_ACKNOWLEDGED,
        DISPATCH_STATUS_CANCELLED,
    },
    DISPATCH_STATUS_ACKNOWLEDGED: {
        DISPATCH_STATUS_ON_SCENE,
        DISPATCH_STATUS_CANCELLED,
    },
    DISPATCH_STATUS_ON_SCENE: {DISPATCH_STATUS_RESOLVED},
    DISPATCH_STATUS_RESOLVED: set(),
    DISPATCH_STATUS_NO_DISPATCH: set(),
    DISPATCH_STATUS_CANCELLED: set(),
}

# Top-level API status vocabulary (POST /response/dispatch response.status).
TOP_STATUS_RECOMMENDED = "DISPATCH_RECOMMENDED"
TOP_STATUS_DISPATCHED = "DISPATCHED"
TOP_STATUS_NO_DISPATCH = "NO_DISPATCH"


class DispatchInput(CamelModel):
    """POST /response/dispatch body.

    References an incident (by incidentId OR fireId). The responder is chosen
    by the engine from the verified response-resource registry — the caller
    can never specify a responder identity. `confirmationVerdict` is optional;
    when omitted the service derives an effective verdict from the incident's
    existing lifecycle status. `autoAssign` is the ONLY way to request an
    assignment, and it is never honoured without a CONFIRMED verdict and
    DISPATCH_AUTO_ASSIGN=true.
    """

    incident_id: Optional[str] = None
    fire_id: Optional[str] = None
    confirmation_verdict: Optional[str] = None
    conflict_detected: bool = False
    resource_type: Optional[str] = None
    auto_assign: bool = False


class DispatchRecord(CamelModel):
    """Persisted dispatch audit record (no secrets, no private contacts)."""

    dispatch_id: str
    incident_id: str
    fire_id: Optional[str] = None
    confirmation_verdict: Optional[str] = None
    reason_code: str
    explanation: str
    priority: str
    dispatch_status: str = DISPATCH_STATUS_RECOMMENDED

    resource_id: Optional[str] = None
    distance_km: Optional[float] = None
    recommended_resource: Optional[dict] = None
    ranked_resources: list = Field(default_factory=list)
    excluded_unavailable: int = 0

    auto_assign_requested: bool = False
    auto_assign_granted: bool = False
    assignment_simulated: bool = False
    human_review_required: bool = False
    notification_reference: Optional[str] = None
    warning: Optional[str] = None

    created_at: datetime
    updated_at: datetime
    cancelled_at: Optional[datetime] = None


class DispatchResponse(CamelModel):
    """API projection for a dispatch decision (no secrets, no private contacts)."""

    status: str  # DISPATCH_RECOMMENDED | DISPATCHED | NO_DISPATCH
    dispatch_id: str
    incident_id: str
    fire_id: Optional[str] = None
    confirmation_verdict: Optional[str] = None
    priority: str
    dispatch_status: str
    recommended_resource: Optional[dict] = None
    distance_km: Optional[float] = None
    reason: str
    reason_code: str
    response_resource_summary: dict = Field(default_factory=dict)
    assignment_simulated: bool = False
    human_review_required: bool = False
    auto_assign_requested: bool = False
    notification_reference: Optional[str] = None
    duplicate: bool = False
    warning: Optional[str] = None