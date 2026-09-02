"""Targeted SMS alert API (Phase 6).

    POST /sms/notify

Sends a real SMS safety alert to registered, consenting demo students/residents
whose REGISTERED coordinates are inside a Phase-4 PREDICTED danger-zone
polygon. Recipients are always derived from the DemoUser registry + Phase-5
geofence result — this endpoint NEVER accepts arbitrary phone numbers.

Safety / privacy:
  * SMS is disabled by default (SMS_ENABLED); dry-run by default (SMS_DRY_RUN).
  * No raw phone numbers are logged or returned (audit rows store recipientId
    and a masked phone only).
  * Failures are never reported as success.
  * Load protection: per-request recipient cap (SMS_MAX_RECIPIENTS). A
    production deployment should also add edge-level rate limiting.

This endpoint does NOT trigger responder notifications, road closures, or any
other downstream action.
"""
from typing import Optional, List

from fastapi import APIRouter

from app.models.sms_notification import SmsNotifyInput, SmsNotifyResponse
from app.models.user import DemoUser
from app.services.geofencing_service import DemoUserService
from app.services.sms_service import SmsNotificationService

router = APIRouter(prefix="/sms", tags=["SMS Alerts"])


@router.post("/notify", response_model=SmsNotifyResponse)
async def sms_notify(input_: SmsNotifyInput):
    """Evaluate a geofence and alert consenting inside users (SMS or dry-run).

    `users` (optional) is the inline demo registry; when omitted the
    registered `demo_users` collection is used. `dangerZonePolygon` must be
    provided; identifier-only lookups resolve to UNAVAILABLE (Phase-4 polygons
    are not persisted).
    """
    users: Optional[List[DemoUser]] = input_.users
    if users is None:
        users = await DemoUserService.list_users()
    service = SmsNotificationService()
    return await service.notify(
        incident_id=input_.incident_id,
        fire_id=input_.fire_id,
        users=users,
        danger_zone_polygon=input_.danger_zone_polygon,
        alert_type=input_.alert_type,
    )