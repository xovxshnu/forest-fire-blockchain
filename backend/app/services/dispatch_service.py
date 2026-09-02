"""Responder dispatch workflow (Phase 7).

Decides, for a correlated fire incident, whether a verified response resource
should be recommended / assigned, and carries the dispatch record through its
OWN lifecycle (RECOMMENDED → ASSIGNED → DISPATCHED → ACKNOWLEDGED → ON_SCENE →
RESOLVED) without disturbing the existing incident lifecycle.

Reuse (never duplicated):
    confirmation vocabulary      → app.services.confirmation_service verdicts
    incident lifecycle & priority→ app.services.incident_service
    resource selection & ranking → app.services.response_resource_service
    distance math                → geo.haversine_km (via the resource search)

Safety invariants:
  * No dispatch for FUTURE_RISK-only / NO_CURRENT_FIRE_EVIDENCE / UNAVAILABLE /
    unresolved or conflicting evidence.
  * PROBABLE always requires human review — never auto-assigned.
  * Real assignment records are created ONLY when DISPATCH_AUTO_ASSIGN=true
    AND the verdict is CONFIRMED AND the request explicitly sets autoAssign.
  * Default dry-run: assignment (when granted) is SIMULATED and
    notification_reference comes from the built-in DryRun provider — no
    real responder channel exists in this phase and none is ever contacted.
  * The caller can never dictate the responder: the resource is always the
    nearest eligible verified record from the response-resource registry.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from app import config
from app.models.dispatch import (
    ALLOWED_DISPATCH_TRANSITIONS,
    DISPATCH_ACTIVE_STATUSES,
    DISPATCH_STATUS_ACKNOWLEDGED,
    DISPATCH_STATUS_ASSIGNED,
    DISPATCH_STATUS_CANCELLED,
    DISPATCH_STATUS_DISPATCHED,
    DISPATCH_STATUS_NO_DISPATCH,
    DISPATCH_STATUS_RECOMMENDED,
    TOP_STATUS_DISPATCHED,
    TOP_STATUS_NO_DISPATCH,
    TOP_STATUS_RECOMMENDED,
    DispatchInput,
    DispatchRecord,
    DispatchResponse,
)
from app.models.fire_incident import FireIncident
from app.services.confirmation_service import (
    VERDICT_CONFIRMED,
    VERDICT_FUTURE_RISK,
    VERDICT_NEEDS_CONFIRMATION,
    VERDICT_NO_CURRENT_FIRE_EVIDENCE,
    VERDICT_PROBABLE,
    VERDICT_UNAVAILABLE,
)
from app.services.incident_service import (
    INCIDENT_STATUS_ACKNOWLEDGED,
    INCIDENT_STATUS_ASSESSING,
    INCIDENT_STATUS_DISMISSED,
    INCIDENT_STATUS_RESOLVED,
    INCIDENT_STATUS_RESPONDING,
    INCIDENT_STATUS_VERIFIED,
    IncidentNotFoundError,
    IncidentService,
)
from app.services.response_resource_service import ResponseResourceService

PROVIDER_DRYRUN = "dryrun"

# Confirmation verdicts that never authorise a dispatch recommendation.
BLOCKED_VERDICTS = {
    VERDICT_NEEDS_CONFIRMATION,
    VERDICT_FUTURE_RISK,
    VERDICT_NO_CURRENT_FIRE_EVIDENCE,
    VERDICT_UNAVAILABLE,
}

KNOWN_VERDICTS = BLOCKED_VERDICTS | {VERDICT_CONFIRMED, VERDICT_PROBABLE}

# Resource payload keys surfaced to the API (private contact excluded).
SUMMARY_KEYS = (
    "resourceId",
    "name",
    "resourceType",
    "distanceKm",
    "availabilityStatus",
    "state",
    "district",
    "source",
    "sourceUrl",
)


class DispatchNotFoundError(LookupError):
    """Raised when a dispatch record does not exist."""


class InvalidDispatchTransitionError(ValueError):
    """Raised for a forbidden dispatch-state transition."""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _top_status(status: str) -> str:
    """Map the granular record status to the compact API vocabulary."""
    if status == DISPATCH_STATUS_RECOMMENDED:
        return TOP_STATUS_RECOMMENDED
    if status in (DISPATCH_STATUS_NO_DISPATCH, DISPATCH_STATUS_CANCELLED):
        return TOP_STATUS_NO_DISPATCH
    # ASSIGNED / DISPATCHED / ACKNOWLEDGED / ON_SCENE / RESOLVED → active-ish.
    return TOP_STATUS_DISPATCHED


# ---------------------------------------------------------------------------
# Provider abstraction (Phase 7 — responder notification).
#
# The application is NOT coupled to any vendor: DryRunResponderProvider is the
# only provider implemented in this phase. A future real provider can be added
# behind the same interface, but no Phase-7 code path ever contacts a real
# emergency dispatch channel.
# ---------------------------------------------------------------------------


class ResponderNotificationProvider:
    """Interface for a responder-notification channel.

    `notify(...)` returns a provider-side reference on success. Phase 7 only
    ships DryRunResponderProvider — real providers are future work and must
    preserve the no-contact-by-default guarantee.
    """

    provider_id: str = "abstract"

    def notify(
        self,
        *,
        dispatch_id: str,
        incident_id: str,
        resource_id: str,
        priority: str,
    ) -> str:
        raise NotImplementedError


class DryRunResponderProvider(ResponderNotificationProvider):
    """Simulates the responder notification without any network interaction."""

    provider_id = PROVIDER_DRYRUN

    def notify(
        self,
        *,
        dispatch_id: str,
        incident_id: str,
        resource_id: str,
        priority: str,
    ) -> str:
        # Simulated: never touches a dispatch/telephony channel.
        return f"dryrun-{dispatch_id[:12]}"


def _build_provider() -> ResponderNotificationProvider:
    """The only responder provider in this phase is the built-in dry-run one."""
    return DryRunResponderProvider()


# ---------------------------------------------------------------------------
# Persistence (Mongo-backed audit store; MemoryStorage in hermetic tests).
# ---------------------------------------------------------------------------


class DispatchRepository:
    """MongoDB-backed audit store for dispatch records."""

    COLLECTION = "dispatches"

    @classmethod
    async def _coll(cls):
        from app.db import get_database

        return get_database()[cls.COLLECTION]

    @classmethod
    def to_doc(cls, record: DispatchRecord) -> dict:
        return record.model_dump(mode="json", by_alias=True)

    @classmethod
    async def save(cls, record: DispatchRecord) -> DispatchRecord:
        coll = await cls._coll()
        await coll.replace_one(
            {"dispatchId": record.dispatch_id}, cls.to_doc(record), upsert=True
        )
        return record

    @classmethod
    async def get(cls, dispatch_id: str) -> Optional[DispatchRecord]:
        doc = await (await cls._coll()).find_one(
            {"dispatchId": dispatch_id}, {"_id": False}
        )
        return DispatchRecord.model_validate(doc) if doc else None

    @classmethod
    async def find_active(
        cls, incident_id: str, resource_id: str
    ) -> Optional[DispatchRecord]:
        """Return a live dispatch for (incident, resource), if any."""
        doc = await (await cls._coll()).find_one(
            {
                "incidentId": incident_id,
                "resourceId": resource_id,
                "dispatchStatus": {"$in": sorted(DISPATCH_ACTIVE_STATUSES)},
            },
            {"_id": False},
        )
        return DispatchRecord.model_validate(doc) if doc else None

    @classmethod
    async def list_by_incident(cls, incident_id: str) -> List[DispatchRecord]:
        cursor = (await cls._coll()).find({"incidentId": incident_id})
        docs = [d async for d in cursor]
        return sorted(
            (DispatchRecord.model_validate(d) for d in docs),
            key=lambda r: r.created_at,
        )


# ---------------------------------------------------------------------------
# Orchestrator.
# ---------------------------------------------------------------------------


class DispatchService:
    def __init__(
        self,
        *,
        storage=None,
        provider: Optional[ResponderNotificationProvider] = None,
        resource_service=None,
        incident_service=None,
    ):
        self._storage = storage or DispatchRepository
        self._provider = provider
        self._resources = resource_service or ResponseResourceService
        self._incidents = incident_service or IncidentService

    def _get_provider(self) -> ResponderNotificationProvider:
        return self._provider if self._provider is not None else _build_provider()

    @staticmethod
    def _effective_verdict(
        input_: DispatchInput, incident: FireIncident
    ) -> str:
        """Explicit confirmation verdict, or one derived from the lifecycle.

        Unknown explicit verdicts degrade conservatively to NEEDS_CONFIRMATION
        so a bad input can never authorise a dispatch.
        """
        if input_.confirmation_verdict:
            v = str(input_.confirmation_verdict).strip().upper()
            if v in KNOWN_VERDICTS:
                return v
            return VERDICT_NEEDS_CONFIRMATION
        status = incident.status
        if status in (
            INCIDENT_STATUS_VERIFIED,
            INCIDENT_STATUS_ACKNOWLEDGED,
            INCIDENT_STATUS_RESPONDING,
        ):
            return VERDICT_CONFIRMED
        if status == INCIDENT_STATUS_ASSESSING:
            return VERDICT_PROBABLE
        if status in (INCIDENT_STATUS_RESOLVED, INCIDENT_STATUS_DISMISSED):
            return VERDICT_NO_CURRENT_FIRE_EVIDENCE
        return VERDICT_NEEDS_CONFIRMATION

    @staticmethod
    def _blocked_reason(
        verdict: str, incident: FireIncident
    ) -> Tuple[str, str]:
        if incident.status in (
            INCIDENT_STATUS_RESOLVED,
            INCIDENT_STATUS_DISMISSED,
        ):
            return (
                "INCIDENT_NOT_ACTIVE",
                "the incident is resolved or dismissed; no response dispatch",
            )
        mapping = {
            VERDICT_NEEDS_CONFIRMATION: (
                "UNRESOLVED_EVIDENCE",
                "fire evidence is not yet confirmed; no automatic response dispatch",
            ),
            VERDICT_FUTURE_RISK: (
                "FUTURE_RISK_ONLY",
                "future-risk-only signal; no current fire, no response dispatch",
            ),
            VERDICT_NO_CURRENT_FIRE_EVIDENCE: (
                "NO_CURRENT_FIRE_EVIDENCE",
                "no current-fire evidence; no response dispatch",
            ),
            VERDICT_UNAVAILABLE: (
                "NO_USABLE_SOURCES",
                "no usable evidence source; unable to confirm or dispatch",
            ),
        }
        return mapping.get(
            verdict,
            ("UNRESOLVED_EVIDENCE", "evidence does not support a response dispatch"),
        )

    @staticmethod
    def _safe_summary(doc: dict) -> dict:
        """Public resource summary with private contact details redacted."""
        item = {"contactExcluded": True}
        for key in SUMMARY_KEYS:
            value = doc.get(key)
            if value is not None:
                item[key] = value
        return item

    def _build_summary(
        self, search: dict, ranked_safe: List[dict]
    ) -> Dict:
        return {
            "count": len(ranked_safe),
            "ranked": ranked_safe,
            "excludedUnavailable": search.get("excludedUnavailable", 0),
            "proximityRadiusKm": search.get("proximityRadiusKm"),
            "queryStatus": "OK" if ranked_safe else "EMPTY",
            "sources": search.get("sources", []),
        }

    def _to_response(
        self,
        record: DispatchRecord,
        *,
        summary: Optional[Dict] = None,
        duplicate: bool = False,
    ) -> DispatchResponse:
        return DispatchResponse(
            status=_top_status(record.dispatch_status),
            dispatch_id=record.dispatch_id,
            incident_id=record.incident_id,
            fire_id=record.fire_id,
            confirmation_verdict=record.confirmation_verdict,
            priority=record.priority,
            dispatch_status=record.dispatch_status,
            recommended_resource=record.recommended_resource,
            distance_km=record.distance_km,
            reason=record.explanation,
            reason_code=record.reason_code,
            response_resource_summary=summary
            or self._build_summary(
                {
                    "count": len(record.ranked_resources),
                    "excludedUnavailable": record.excluded_unavailable,
                },
                list(record.ranked_resources),
            ),
            assignment_simulated=record.assignment_simulated,
            human_review_required=record.human_review_required,
            auto_assign_requested=record.auto_assign_requested,
            notification_reference=record.notification_reference,
            duplicate=duplicate,
            warning=record.warning,
        )

    # ------------------------------------------------------------- decision
    async def _resolve_incident(self, input_: DispatchInput) -> FireIncident:
        if input_.incident_id:
            incident = await self._incidents.get_incident(input_.incident_id)
        elif input_.fire_id:
            incident = await self._incidents.get_incident_by_fire(input_.fire_id)
        else:
            raise IncidentNotFoundError(
                "incidentId or fireId is required for a dispatch request"
            )
        if incident is None:
            raise IncidentNotFoundError(
                f"incident for {input_.incident_id or input_.fire_id} not found"
            )
        return incident

    async def _reject(
        self,
        input_: DispatchInput,
        incident: FireIncident,
        verdict: str,
        reason_code: str,
        explanation: str,
        search: Optional[Dict] = None,
    ) -> DispatchResponse:
        now = now_utc()
        record = DispatchRecord(
            dispatch_id=uuid.uuid4().hex,
            incident_id=incident.incident_id,
            fire_id=incident.fire_id,
            confirmation_verdict=verdict,
            reason_code=reason_code,
            explanation=explanation,
            priority=incident.priority,
            dispatch_status=DISPATCH_STATUS_NO_DISPATCH,
            auto_assign_requested=input_.auto_assign,
            excluded_unavailable=(
                search.get("excludedUnavailable", 0) if search else 0
            ),
            created_at=now,
            updated_at=now,
        )
        await self._storage.save(record)
        if search is not None:
            return self._to_response(record, summary=self._build_summary(search, []))
        return self._to_response(record)

    async def create_dispatch(self, input_: DispatchInput) -> DispatchResponse:
        """Decide a dispatch for an incident, honestly.

        The caller can never select the responder: the nearest eligible
        verified response resource is always chosen via the existing
        ResponseResourceService.search ranking.
        """
        incident = await self._resolve_incident(input_)
        verdict = self._effective_verdict(input_, incident)

        # Conflicting evidence blocks a dispatch regardless of any verdict.
        if input_.conflict_detected:
            return await self._reject(
                input_,
                incident,
                verdict,
                "CONFLICTING_EVIDENCE",
                "conflicting fire evidence detected; dispatch blocked pending "
                "operator review",
            )
        if verdict not in (VERDICT_CONFIRMED, VERDICT_PROBABLE):
            reason_code, explanation = self._blocked_reason(verdict, incident)
            return await self._reject(
                input_, incident, verdict, reason_code, explanation
            )

        human_review = verdict == VERDICT_PROBABLE

        # Reuse the existing ranked search — distance, verification and
        # availability guarantees all live there (no duplicated logic).
        search = await self._resources.search(
            incident.latitude,
            incident.longitude,
            resource_type=input_.resource_type,
            limit=config.dispatch_max_candidates(),
        )
        resources: List[dict] = search["resources"]
        ranked_safe = [self._safe_summary(doc) for doc in resources]
        summary = self._build_summary(search, ranked_safe)

        if not ranked_safe:
            return await self._reject(
                input_,
                incident,
                verdict,
                "NO_ELIGIBLE_RESOURCES",
                "no eligible verified response resource within the response "
                "radius; nothing to recommend",
                search=search,
            )

        recommended = resources[0]
        resource_id = str(recommended["resourceId"])
        distance_km = recommended.get("distanceKm")
        recommended_safe = ranked_safe[0]
        auto_assign_requested = bool(input_.auto_assign)

        # Duplicate protection: never re-dispatch a live (incident, resource).
        existing = await self._storage.find_active(
            incident.incident_id, resource_id
        )
        if existing is not None:
            response = self._to_response(
                existing,
                summary=summary,
                duplicate=True,
            )
            if not response.warning:
                response.warning = (
                    f"resource {resource_id} already has an active dispatch for "
                    f"incident {incident.incident_id}"
                )
            return response

        now = now_utc()
        record = DispatchRecord(
            dispatch_id=uuid.uuid4().hex,
            incident_id=incident.incident_id,
            fire_id=incident.fire_id,
            confirmation_verdict=verdict,
            reason_code=(
                ("PROBABLE_REVIEW" if human_review else "RESOURCE_RECOMMENDED")
            ),
            explanation=(
                "probable fire; nearest verified resource recommended for human "
                "review before assignment"
                if human_review
                else "confirmed fire; nearest verified response resource recommended"
            ),
            priority=incident.priority,
            dispatch_status=DISPATCH_STATUS_RECOMMENDED,
            resource_id=resource_id,
            distance_km=distance_km,
            recommended_resource=recommended_safe,
            ranked_resources=ranked_safe,
            excluded_unavailable=search.get("excludedUnavailable", 0),
            auto_assign_requested=auto_assign_requested,
            human_review_required=human_review,
            created_at=now,
            updated_at=now,
        )

        # Auto-assignment: CONFIRMED verdict + explicit request + enabled env.
        auto_assign_allowed = (
            auto_assign_requested
            and not human_review
            and config.dispatch_auto_assign_enabled()
        )
        if auto_assign_requested and not auto_assign_allowed:
            record.warning = (
                "auto-assign not granted: requires a CONFIRMED verdict and "
                "DISPATCH_AUTO_ASSIGN=true; recommendation stands for human "
                "review"
            )

        if auto_assign_allowed:
            record.auto_assign_granted = True
            if config.dispatch_dry_run():
                record.assignment_simulated = True
            else:
                # Real internal assignment via the EXISTING lifecycle; it
                # re-verifies availability/verification before writing.
                try:
                    await self._incidents.assign_resource(
                        incident.incident_id, resource_id
                    )
                    record.assignment_simulated = False
                except ValueError as exc:
                    record.assignment_simulated = True
                    record.warning = (
                        f"real assignment refused ({str(exc)}); no assignment "
                        "created"
                    )
            record.dispatch_status = DISPATCH_STATUS_ASSIGNED
            # Responder notification — always the built-in dry-run provider.
            provider = self._get_provider()
            record.notification_reference = provider.notify(
                dispatch_id=record.dispatch_id,
                incident_id=record.incident_id,
                resource_id=resource_id,
                priority=record.priority,
            )
            record.dispatch_status = DISPATCH_STATUS_DISPATCHED

        await self._storage.save(record)
        return self._to_response(record, summary=summary)

    # ------------------------------------------------------- state machine
    async def advance_dispatch(
        self, dispatch_id: str, target_status: str
    ) -> DispatchResponse:
        """Advance a dispatch record through its own lifecycle.

        RECOMMENDED → ASSIGNED → DISPATCHED → ACKNOWLEDGED → ON_SCENE →
        RESOLVED (or CANCEL / NO_DISPATCH where permitted). Incident state is
        left untouched — the existing lifecycle remains authoritative.
        """
        target = str(target_status).strip().upper()
        record = await self._storage.get(dispatch_id)
        if record is None:
            raise DispatchNotFoundError(f"dispatch {dispatch_id} not found")
        if target == record.dispatch_status:
            return self._to_response(record)
        allowed = ALLOWED_DISPATCH_TRANSITIONS.get(record.dispatch_status, set())
        if target not in allowed:
            raise InvalidDispatchTransitionError(
                f"invalid dispatch transition {record.dispatch_status} -> "
                f"{target}; permitted from {record.dispatch_status}: "
                f"{sorted(allowed)}"
            )
        now = now_utc()
        record.dispatch_status = target
        record.updated_at = now
        if target == DISPATCH_STATUS_CANCELLED:
            record.cancelled_at = now
        await self._storage.save(record)
        return self._to_response(record)