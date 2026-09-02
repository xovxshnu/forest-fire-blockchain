"""End-to-end incident workflow run recording (Phase 11).

The orchestration layer runs the EXISTING subsystems and records a single,
structured run document: which subsections ran, their honest status, and an
ordered operational timeline. It never re-implements a subsystem and never
fabricates data, timestamps, or external-system results.

Timeline honesty rule: `at` is always the workflow's OWN record time (when the
orchestrator completed that step). External timestamps (satellite acquisition,
SMS send, blockchain block time, …) are never invented here — they only appear
inside the step result payloads produced by the real services, or as text
detail when the source explicitly provided them.
"""
from datetime import datetime
from typing import Dict, List, Optional

from app.models.base import CamelModel

WORKFLOW_VERSION = "incident-workflow-v1"

# Controlled step-status vocabulary. `not_run` means the step was deliberately
# skipped because its explicit action was not requested or its prerequisite
# (e.g. a danger-zone polygon) was honestly unavailable.
STEP_STATUS_OK = "ok"
STEP_STATUS_UNAVAILABLE = "unavailable"
STEP_STATUS_ERROR = "error"
STEP_STATUS_NOT_RUN = "not_run"
VALID_STEP_STATUSES = {
    STEP_STATUS_OK,
    STEP_STATUS_UNAVAILABLE,
    STEP_STATUS_ERROR,
    STEP_STATUS_NOT_RUN,
}

# Incident references the workflow may start from (same identities used by the
# whole system — no second identity scheme).
REFERENCE_KIND_FIRE = "fire"
REFERENCE_KIND_INCIDENT = "incident"
REFERENCE_KIND_CITIZEN_REPORT = "citizen_report"
VALID_REFERENCE_KINDS = {
    REFERENCE_KIND_FIRE,
    REFERENCE_KIND_INCIDENT,
    REFERENCE_KIND_CITIZEN_REPORT,
}


class WorkflowStep(CamelModel):
    """One orchestrated subsystem section result header."""

    section: str
    status: str
    error: Optional[str] = None
    summary: Optional[str] = None


class WorkflowTimelineEvent(CamelModel):
    """A single operational timeline event (honest ordering + record time)."""

    sequence: int
    event: str
    status: str
    source: str
    detail: Optional[str] = None
    at: datetime


class IncidentWorkflowRun(CamelModel):
    """Persisted record of one end-to-end workflow evaluation/run."""

    run_id: str
    workflow_version: str = WORKFLOW_VERSION
    created_at: datetime
    completed_at: datetime

    reference_kind: str
    reference_id: str

    # Snapshot of the resolved input context (no secrets, no raw phones).
    source: dict

    # Incident snapshot when a resolvable incident exists for the reference.
    incident: Optional[dict] = None

    steps: List[WorkflowStep] = []
    timeline: List[WorkflowTimelineEvent] = []
    warnings: List[str] = []

    # Which explicit action flags this run was allowed to perform. Never
    # contains secrets; used for audit transparency of side-effect requests.
    request_flags: Dict[str, object] = {}


class WorkflowRunInput(CamelModel):
    """Body of POST /intelligence/run — references EXISTING repo identities.

    Exactly one of fireId / incidentId / citizenReportId must be supplied.
    Everything else is an explicit operator input: temporal sequence for the
    existing BiLSTM (never fabricated), optional environment inputs for the
    existing spread model, and the explicit side-effect request flags.
    """

    fire_id: Optional[str] = None
    incident_id: Optional[str] = None
    citizen_report_id: Optional[str] = None

    # BiLSTM future-risk evidence (existing Phase-2 pipeline only).
    temporal_sequence: Optional[List[dict]] = None
    region: Optional[str] = None

    # Spread-model environment inputs (Phase-4): never fabricated by the
    # workflow; only forwarded when the operator genuinely provides them.
    elapsed_hours: Optional[float] = None
    wind_speed_kmh: Optional[float] = None
    wind_direction_from_degrees: Optional[float] = None
    temperature_c: Optional[float] = None
    humidity_percent: Optional[float] = None
    vegetation: Optional[str] = None

    # Explicit side-effect requests. The workflow never performs destructive
    # or externally-visible actions unless the operator asks here. SMS stays
    # DRY RUN regardless (Phase-6 defaults preserved).
    promote_incident: bool = False
    request_sms: bool = False
    record_blockchain: bool = False
    road_data_reference: Optional[str] = None

    def resolved_reference(self) -> str:
        """Return (kind, id) of the single supplied reference.

        Raises ValueError when zero or multiple identities are supplied.
        """
        candidates = [
            (REFERENCE_KIND_FIRE, self.fire_id),
            (REFERENCE_KIND_INCIDENT, self.incident_id),
            (REFERENCE_KIND_CITIZEN_REPORT, self.citizen_report_id),
        ]
        supplied = [(kind, value) for kind, value in candidates if value]
        if len(supplied) != 1:
            raise ValueError(
                "exactly one of fireId, incidentId or citizenReportId must be provided"
            )
        return supplied[0]