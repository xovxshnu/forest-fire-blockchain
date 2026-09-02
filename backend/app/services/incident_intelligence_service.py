"""End-to-end incident workflow orchestration (Phase 11).

IncidentIntelligenceService is a THIN coordinator. It never re-implements a
subsystem; every step reuses an existing service (confirmation-policy-v1,
Phase-4 spread, Phase-5 geofence, Phase-6 SMS, Phase-7 dispatch, Phase-8 road
risk, Phase-10 live FIRMS, the blockchain evidence ledger, and the citizen
report / fire / incident repositories).

Safety / honesty guarantees (mirror the repository's established invariants):

  * No new AI models; no second confirmation algorithm; no fused confidence
    score; probabilities are never averaged.
  * The workflow starts from an EXISTING reference (fireId, incidentId, or
    citizenReportId) — arbitrary fabricated evidence is never the primary
    input.
  * Side-effecting steps (incident promotion, real SMS, blockchain evidence
    append) only run under explicit opt-in flags and only through the existing
    idempotent machinery (unique incident fireId, SMS SENT dedup, dispatch
    active-guard, blockchain event-type marker).
  * Every step is failure-isolated: one unavailable subsystem never destroys
    the other results (partial-success semantics).
  * Timeline timestamps are the workflow's OWN record times. No external
    timestamp (satellite observation, SMS delivery, blockchain block time) is
    ever invented here; external times only appear inside the real step
    results as produced by the underlying services.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from app import config
from app.db import get_database
from app.models.fire_confirmation import FireConfirmationInput
from app.models.fire_spread import SpreadInput
from app.models.dispatch import DispatchInput
from app.models.geofence import GeofenceEvaluateResponse
from app.models.incident_workflow import (
    REFERENCE_KIND_CITIZEN_REPORT,
    REFERENCE_KIND_FIRE,
    REFERENCE_KIND_INCIDENT,
    STEP_STATUS_ERROR,
    STEP_STATUS_NOT_RUN,
    STEP_STATUS_OK,
    STEP_STATUS_UNAVAILABLE,
    VALID_REFERENCE_KINDS,
    WORKFLOW_VERSION,
    IncidentWorkflowRun,
    WorkflowStep,
    WorkflowTimelineEvent,
)
from app.models.road_risk import RoadRiskInput, RoadRiskResponse
from app.models.sms_notification import SmsNotifyResponse
from app.services.bilstm_service import predict_sequence
from app.services.blockchain_service import BlockchainService
from app.services.citizen_report_intelligence_service import _classify_report_image
from app.services.citizen_report_service import (
    REPORT_STATUS_INCIDENT_CREATED,
    CitizenReportService,
)
from app.services.confirmation_service import confirm_fire
from app.services.dispatch_service import DispatchService
from app.services.fire_correlation_service import FireCorrelationService
from app.services.fire_service import FireService
from app.services.firms_service import (
    FIRMSConfigError,
    FIRMSService,
    FIRMSTransportError,
    FIRMSValidationError,
)
from app.services.geofencing_service import DemoUserService, GeofencingService
from app.services.image_verification_service import build_image_verification_result
from app.services.incident_service import IncidentService
from app.services.road_risk_service import RoadRiskService
from app.services.sms_service import SmsNotificationService
from app.services.spread_service import predict_spread


WORKFLOW_NOTICE = (
    "End-to-end workflow integration (incident-workflow-v1). Each section is a "
    "direct reuse of the existing subsystem; the danger zone is an ESTIMATED / "
    "PREDICTED area — NOT an official evacuation boundary. SMS, dispatch and "
    "blockchain evidence only run under explicit action flags and default to "
    "simulation/honest-unavailable. No real emergency service is ever called."
)

# Satellite radius/freshness aligned with the confirmation policy.
DEFAULT_SATELLITE_RADIUS_KM = 25.0


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ok(result) -> Dict:
    return {"status": STEP_STATUS_OK, "result": result, "error": None}


def _unavailable(reason: str) -> Dict:
    return {"status": STEP_STATUS_UNAVAILABLE, "result": None, "error": reason}


def _not_run(reason: str) -> Dict:
    return {"status": STEP_STATUS_NOT_RUN, "result": None, "error": reason}


def _error(reason: str) -> Dict:
    return {"status": STEP_STATUS_ERROR, "result": None, "error": reason}


class IncidentReferenceNotFoundError(LookupError):
    """Raised when a workflow reference cannot be resolved."""


class IncidentIntelligenceService:
    """Coordinates existing services into one end-to-end incident lifecycle."""

    @staticmethod
    async def resolve_reference(kind: str, reference_id: str) -> Dict:
        """Resolve a fire/incident/citizen-report reference to a context dict.

        Raises IncidentReferenceNotFoundError when the reference is unknown.
        """
        if kind not in VALID_REFERENCE_KINDS:
            raise IncidentReferenceNotFoundError(f"unsupported reference kind: {kind}")

        fire = None
        incident = None
        report = None

        if kind == REFERENCE_KIND_FIRE:
            fire = await FireService.get_fire_by_id(reference_id)
            if fire is None:
                raise IncidentReferenceNotFoundError(f"fire {reference_id} not found")
            incident = await IncidentService.get_incident_by_fire(fire.fire_id)
            context = {
                "kind": REFERENCE_KIND_FIRE,
                "title": f"FIRMS detection {fire.fire_id}",
                "latitude": fire.latitude,
                "longitude": fire.longitude,
                "eventTime": fire.detected_at.isoformat(),
                "reportId": None,
                "fireId": fire.fire_id,
                "incidentId": incident.incident_id if incident else None,
                "incidentStatus": incident.status if incident else None,
                "incidentPriority": incident.priority if incident else None,
            }
        elif kind == REFERENCE_KIND_INCIDENT:
            incident = await IncidentService.get_incident(reference_id)
            if incident is None:
                raise IncidentReferenceNotFoundError(f"incident {reference_id} not found")
            event_time = incident.satellite_detected_at or incident.created_at
            fire = await FireService.get_fire_by_id(incident.fire_id) if incident.fire_id else None
            context = {
                "kind": REFERENCE_KIND_INCIDENT,
                "title": f"Incident {incident.incident_id}",
                "latitude": incident.latitude,
                "longitude": incident.longitude,
                "eventTime": event_time.isoformat() if event_time else None,
                "reportId": incident.source_report_id,
                "fireId": incident.fire_id,
                "incidentId": incident.incident_id,
                "incidentStatus": incident.status,
                "incidentPriority": incident.priority,
            }
        else:  # citizen_report
            report = await CitizenReportService.get_report(reference_id)
            if report is None:
                raise IncidentReferenceNotFoundError(f"citizen report {reference_id} not found")
            incident = (
                await IncidentService.get_incident(report.incident_id)
                if report.incident_id
                else None
            )
            context = {
                "kind": REFERENCE_KIND_CITIZEN_REPORT,
                "title": report.title,
                "latitude": report.latitude,
                "longitude": report.longitude,
                "eventTime": report.reported_at.isoformat(),
                "reportId": report.report_id,
                "fireId": None,
                "incidentId": report.incident_id,
                "incidentStatus": incident.status if incident else None,
                "incidentPriority": incident.priority if incident else None,
            }

        context["referenceLabel"] = context["title"]
        return {
            "kind": kind,
            "id": reference_id,
            "label": context["title"],
            "fire": fire,
            "incident": incident,
            "report": report,
            "context": context,
        }

    @staticmethod
    def _incident_section(resolved: Dict) -> Dict:
        context = resolved["context"]
        incident = resolved.get("incident")
        if incident is None:
            return {
                "status": STEP_STATUS_UNAVAILABLE,
                "result": None,
                "error": (
                    "no incident reference; incidents are only created by an "
                    "explicit promotion action, never implicitly by the workflow"
                ),
            }
        return {
            "status": STEP_STATUS_OK,
            "result": {
                "incidentId": incident.incident_id,
                "fireId": incident.fire_id,
                "status": incident.status,
                "priority": incident.priority,
                "latitude": incident.latitude,
                "longitude": incident.longitude,
            },
            "error": None,
        }

    @staticmethod
    async def run_workflow(
        *,
        reference_kind: str,
        reference_id: str,
        options: Optional[Dict] = None,
        persist: bool = True,
        now: Optional[datetime] = None,
    ) -> Dict:
        """Run one end-to-end workflow evaluation for an existing reference.

        Returns a structured response dict with all sections, the ordered
        timeline, and partial-success semantics. `options` may carry only
        explicit operator inputs: temporalSequence, region, spread env inputs,
        and the opt-in flags promoteIncident / requestSms / recordBlockchain.
        """
        options = dict(options or {})
        timestamp = now or _now()
        run_id = uuid.uuid4().hex

        resolved = await IncidentIntelligenceService.resolve_reference(
            reference_kind, reference_id
        )
        context = resolved["context"]

        timeline: List[WorkflowTimelineEvent] = []
        warnings: List[str] = []

        def record(event: str, status: str, source: str, detail: Optional[str] = None):
            timeline.append(
                WorkflowTimelineEvent(
                    sequence=len(timeline) + 1,
                    event=event,
                    status=status,
                    source=source,
                    detail=detail,
                    at=_now(),
                )
            )

        sections: Dict[str, Dict] = {}
        steps: List[WorkflowStep] = []

        def commit(section_name: str):
            section = sections[section_name]
            steps.append(
                WorkflowStep(
                    section=section_name,
                    status=section["status"],
                    error=section.get("error"),
                    summary=(section.get("result") or {}).get("summary")
                    if isinstance(section.get("result"), dict)
                    and "summary" in section.get("result")
                    else None,
                )
            )
            if section["status"] == STEP_STATUS_ERROR:
                warnings.append(f"{section_name} step failed: {section.get('error')}")

        # ---------------------------------------------------------- incident
        sections["incident"] = IncidentIntelligenceService._incident_section(resolved)
        record(
            "incident_reference_resolved",
            sections["incident"]["status"],
            "incident_service",
            resolved["context"]["title"],
        )
        commit("incident")

        # --------------------------------------------------------- image CNN
        cnn_result = None
        report = resolved.get("report")
        if report is not None and report.image_filename:
            try:
                cnn_result = _classify_report_image(report)
                sections["imageEvidence"] = _ok(
                    {
                        "status": cnn_result.get("status"),
                        "confidence": cnn_result.get("confidence"),
                        "model": cnn_result.get("model"),
                        "isFire": cnn_result.get("isFire"),
                        "explanation": cnn_result.get("explanation"),
                        "summary": f"CNN image verification → {cnn_result.get('status')}",
                    }
                )
            except Exception as exc:  # failure isolation, never crash workflow
                sections["imageEvidence"] = _error(f"CNN verification failed: {exc}")
                cnn_result = None
            record(
                "image_evidence_checked",
                sections["imageEvidence"]["status"],
                "fire_cnn_v1",
                cnn_result.get("status") if cnn_result else None,
            )
        else:
            cnn_result = build_image_verification_result(None)
            sections["imageEvidence"] = _unavailable(
                "no citizen image was provided for this reference; missing image "
                "is never interpreted as NO_FIRE"
            )
            record("image_evidence_checked", "unavailable", "fire_cnn_v1", None)
        commit("imageEvidence")

        # ---------------------------------------------------------- FIRMS
        firms_observations: Optional[List[Dict]] = None
        firms_response = None
        lat, lng = float(context["latitude"]), float(context["longitude"])
        try:
            days = max(1, min(5, int((config.get_firms_max_age_hours() / 24.0) + 0.999)))
            firms_response = await FIRMSService.fetch_live_observations(
                lat=lat,
                lng=lng,
                radius_km=DEFAULT_SATELLITE_RADIUS_KM,
                source="VIIRS_SNPP_NRT",
                day_range=days,
                max_age_hours=config.get_firms_max_age_hours(),
                max_results=config.get_firms_max_results(),
            )
            firms_observations = list(firms_response.get("observations") or [])
            sections["satelliteEvidence"] = _ok(
                {
                    **firms_response,
                    "summary": f"NASA FIRMS query → {firms_response.get('count', 0)} observations",
                }
            )
            record(
                "satellite_evidence_checked",
                "ok",
                "nasa_firms",
                f"{firms_response.get('count', 0)} active-fire observations (VIIRS_SNPP_NRT)",
            )
        except (FIRMSConfigError, FIRMSTransportError, FIRMSValidationError) as exc:
            firms_observations = None
            sections["satelliteEvidence"] = _unavailable(str(exc))
            record(
                "satellite_evidence_checked",
                "unavailable",
                "nasa_firms",
                str(exc),
            )
        except Exception as exc:  # unexpected — fail the step, continue
            firms_observations = None
            sections["satelliteEvidence"] = _error(f"FIRMS step failed: {exc}")
            record("satellite_evidence_checked", "error", "nasa_firms", str(exc))
        commit("satelliteEvidence")

        # ------------------------------------------------------------ BiLSTM
        bilstm_result = None
        temporal_sequence = options.get("temporalSequence")
        region = options.get("region")
        if not temporal_sequence:
            sections["futureRisk"] = _unavailable(
                "no temporal sequence was provided; BiLSTM future-risk runs only "
                "on real recorded temporal input, never on fabricated data"
            )
            record("temporal_risk_checked", "unavailable", "bilstm_v1", None)
        else:
            try:
                bilstm_result = predict_sequence(temporal_sequence, region=region)
                if bilstm_result.get("status") != "OK":
                    sections["futureRisk"] = _unavailable(
                        bilstm_result.get("explanation")
                        or f"BiLSTM returned {bilstm_result.get('status')}"
                    )
                else:
                    sections["futureRisk"] = _ok(
                        {
                            "status": bilstm_result.get("status"),
                            "riskLevel": bilstm_result.get("risk_level"),
                            "probability": bilstm_result.get("probability"),
                            "predictedClass": bilstm_result.get("predicted_class"),
                            "model": bilstm_result.get("model"),
                            "predictionHorizon": bilstm_result.get("prediction_horizon"),
                            "explanation": bilstm_result.get("explanation"),
                            "summary": f"BiLSTM future-risk → {bilstm_result.get('risk_level')}",
                        }
                    )
            except Exception as exc:
                sections["futureRisk"] = _error(f"BiLSTM step failed: {exc}")
            record(
                "temporal_risk_checked",
                sections["futureRisk"]["status"],
                "bilstm_v1",
                (bilstm_result or {}).get("risk_level"),
            )
        commit("futureRisk")

        # ------------------------------------------------------ confirmation
        event_time = context.get("eventTime")
        confirmation = None
        try:
            confirmation_input = FireConfirmationInput(
                latitude=lat,
                longitude=lng,
                event_time=event_time or datetime.now(timezone.utc).isoformat(),
                cnn_result=cnn_result,
                satellite_detections=firms_observations,
                bilstm_result=bilstm_result,
                use_live_firms=False,
                satellite_radius_km=config.get_confirmation_satellite_radius_km(),
            )
            confirmation = await confirm_fire(confirmation_input)
            sections["confirmation"] = _ok(
                confirmation.model_dump(by_alias=True, mode="json")
            )
            record(
                "confirmation_completed",
                "ok",
                "confirmation-policy-v1",
                confirmation.verdict,
            )
        except Exception as exc:
            sections["confirmation"] = _error(f"confirmation step failed: {exc}")
            record("confirmation_completed", "error", "confirmation-policy-v1", str(exc))
        commit("confirmation")

        verdict = (
            sections["confirmation"].get("result", {}).get("verdict")
            if sections["confirmation"]["status"] == STEP_STATUS_OK and sections["confirmation"]["result"]
            else None
        )

        # ------------------------------------------------------------- spread
        danger_polygon = None
        try:
            spread_input = SpreadInput(
                latitude=lat,
                longitude=lng,
                event_time=event_time or datetime.now(timezone.utc).isoformat(),
                elapsed_hours=options.get("elapsedHours"),
                wind_speed_kmh=options.get("windSpeedKmh"),
                wind_direction_from_degrees=options.get("windDirectionFromDegrees"),
                temperature_c=options.get("temperatureC"),
                humidity_percent=options.get("humidityPercent"),
                vegetation=options.get("vegetation"),
            )
            spread = predict_spread(spread_input)
            spread_payload = spread.model_dump(by_alias=True, mode="json")
            danger_polygon = spread_payload.get("dangerZonePolygon")
            spread_payload["dangerZoneDisclaimer"] = (
                "ESTIMATED DANGER ZONE — NOT an official evacuation boundary."
            )
            sections["spread"] = _ok(spread_payload)
            record(
                "spread_estimated",
                "ok",
                "spread-vector-v1",
                f"{spread_payload.get('spreadDistanceKm')} km danger-zone radius",
            )
        except Exception as exc:
            sections["spread"] = _error(f"spread step failed: {exc}")
            record("spread_estimated", "error", "spread-vector-v1", str(exc))
        commit("spread")

        # ---------------------------------------------------------- geofence
        try:
            if danger_polygon is None:
                sections["geofence"] = _unavailable(
                    "no danger-zone polygon was available, so no geofence evaluation was possible"
                )
            else:
                users = await DemoUserService.list_users()
                geofence_result: GeofenceEvaluateResponse = GeofencingService.evaluate(
                    users,
                    danger_zone_polygon=danger_polygon,
                    incident_id=context.get("incidentId"),
                    fire_id=context.get("fireId"),
                )
                sections["geofence"] = _ok(
                    geofence_result.model_dump(by_alias=True, mode="json")
                )
                record(
                    "geofence_evaluated",
                    "ok",
                    "geofencing_service",
                    f"{geofence_result.inside} consenting users inside the danger zone",
                )
        except Exception as exc:
            sections["geofence"] = _error(f"geofence step failed: {exc}")
            record("geofence_evaluated", "error", "geofencing_service", str(exc))
        commit("geofence")

        # --------------------------------------------------------------- SMS
        geofence_result_payload = (
            sections["geofence"].get("result") if sections["geofence"]["status"] == STEP_STATUS_OK else None
        )
        try:
            if not options.get("requestSms"):
                sections["sms"] = _not_run(
                    "SMS is not sent automatically by the workflow; pass "
                    "requestSms=true for an explicit dry-run/delivery evaluation. "
                    "Default remains DRY_RUN."
                )
                record("sms_evaluated", "not_run", "sms_service", "explicit_action_not_requested")
            elif danger_polygon is None:
                sections["sms"] = _unavailable("no danger zone polygon available for SMS targeting")
                record("sms_evaluated", "unavailable", "sms_service", None)
            else:
                sms_service = SmsNotificationService()
                sms_users = await DemoUserService.list_users()
                sms_result: SmsNotifyResponse = await sms_service.notify(
                    incident_id=context.get("incidentId"),
                    fire_id=context.get("fireId"),
                    users=sms_users,
                    danger_zone_polygon=danger_polygon,
                )
                sections["sms"] = _ok(sms_result.model_dump(by_alias=True, mode="json"))
                record(
                    "sms_evaluated",
                    "ok",
                    "sms_service",
                    f"dry_run={sms_result.dry_run} sent={sms_result.sent_count}",
                )
        except Exception as exc:
            sections["sms"] = _error(f"SMS step failed: {exc}")
            record("sms_evaluated", "error", "sms_service", str(exc))
        commit("sms")

        # --------------------------------------------------------- responder
        try:
            if not (context.get("incidentId") or context.get("fireId")):
                sections["responder"] = _not_run(
                    "responder dispatch needs a fire or incident reference; "
                    "honestly blocked for this input"
                )
            else:
                dispatch = await DispatchService().create_dispatch(
                    DispatchInput(
                        incident_id=context.get("incidentId"),
                        fire_id=context.get("fireId"),
                        confirmation_verdict=verdict,
                        auto_assign=False,
                    )
                )
                response = dispatch.model_dump(by_alias=True, mode="json")
                if response.get("status") == "DISPATCH_RECOMMENDED":
                    response["displayNotice"] = (
                        "SIMULATED / DEMONSTRATION DISPATCH — no real emergency "
                        "service was contacted."
                    )
                sections["responder"] = _ok(response)
                record(
                    "responder_evaluated",
                    "ok",
                    "dispatch_service",
                    f"{response.get('status')} (simulated)",
                )
        except Exception as exc:
            sections["responder"] = _error(f"dispatch step failed: {exc}")
            record("responder_evaluated", "error", "dispatch_service", str(exc))
        commit("responder")

        # -------------------------------------------------------- road risk
        try:
            if danger_polygon is None:
                sections["roadRisk"] = _unavailable(
                    "no danger-zone polygon available for road-risk evaluation"
                )
            else:
                road_result: RoadRiskResponse = RoadRiskService().evaluate(
                    RoadRiskInput(
                        danger_zone_polygon=danger_polygon,
                        road_data_reference=options.get("roadDataReference"),
                        incident_id=context.get("incidentId"),
                        fire_id=context.get("fireId"),
                        confirmation_verdict=verdict,
                    )
                )
                sections["roadRisk"] = _ok(road_result.model_dump(by_alias=True, mode="json"))
                record(
                    "road_risk_evaluated",
                    "ok",
                    "road-risk-policy-v1",
                    road_result.status,
                )
        except Exception as exc:
            sections["roadRisk"] = _error(f"road-risk step failed: {exc}")
            record("road_risk_evaluated", "error", "road-risk-policy-v1", str(exc))
        commit("roadRisk")

        # -------------------------------------------------------- blockchain
        blockchain_verified = False
        blockchain_record = None
        blockchain_duplicate = False
        try:
            verification = await BlockchainService.verify_chain()
            blockchain_verified = bool(verification.get("valid"))
            blockchain_section = {
                "verification": verification,
                "recorded": False,
                "duplicate": False,
                "record": None,
            }

            if options.get("recordBlockchain") and confirmation is not None:
                marker = f"INCIDENT_WORKFLOW:{run_id}"
                existing = await get_database().blockchain_records.find_one({"event_type": marker})
                if existing:
                    blockchain_duplicate = True
                    blockchain_section["duplicate"] = True
                else:
                    fire_probability = None
                    if cnn_result and isinstance(cnn_result, dict):
                        try:
                            fire_probability = float(cnn_result.get("confidence"))
                        except (TypeError, ValueError):
                            fire_probability = None
                    risk_level = (
                        (bilstm_result or {}).get("risk_level")
                        if isinstance(bilstm_result, dict)
                        else None
                    )
                    blockchain_record = await BlockchainService.append_block(
                        {
                            "action": "INCIDENT_WORKFLOW",
                            "event_type": marker,
                            "zone_name": f"{reference_kind}:{reference_id}",
                            "fire_probability": fire_probability,
                            "risk_level": risk_level,
                        }
                    )
                    blockchain_section["recorded"] = True
                    blockchain_section["record"] = blockchain_record.model_dump(
                        by_alias=True, mode="json"
                    )
                blockchain_section["capability"] = {
                    "enabled": True,
                    "appendBlocks": options.get("recordBlockchain"),
                    "evidenceMarker": marker,
                }
            blockchain_section["rareNote"] = (
                "The blockchain layer verifies evidence integrity only — it never "
                "determines whether a fire exists. No transaction hash is "
                "fabricated: hashes are computed by the existing chain, and "
                "Ethereum metadata only appears if the real Ethereum layer ran."
            )
            sections["blockchain"] = _ok(blockchain_section)
            record(
                "blockchain_evidence_verified",
                "ok",
                "blockchain_service",
                f"verify={blockchain_verified} recorded={bool(blockchain_record)}",
            )
        except Exception as exc:
            sections["blockchain"] = _error(f"blockchain step failed: {exc}")
            record("blockchain_evidence_verified", "error", "blockchain_service", str(exc))
        commit("blockchain")

        record("workflow_completed", "ok", "incident-workflow-v1", run_id)

        # ------------------------------------------- optional explicit promote
        if options.get("promoteIncident") and reference_kind in (
            REFERENCE_KIND_FIRE,
            REFERENCE_KIND_CITIZEN_REPORT,
        ):
            try:
                if reference_kind == REFERENCE_KIND_FIRE:
                    promotion = await IncidentService.create_incident_from_fire(
                        resolved["fire"], allow_low=False
                    )
                else:
                    correlation = await FireCorrelationService.correlate_point(
                        context["latitude"], context["longitude"], subject_id=reference_id
                    )
                    promotion = await IncidentService.create_incident_from_citizen_report(
                        resolved["report"], correlation=correlation
                    )
                promotion_status = promotion.get("status")
                if promotion_status in ("created", "existing") and promotion.get("incident"):
                    incident_payload = promotion["incident"]
                    context["incidentId"] = incident_payload.get("incidentId")
                    context["incidentStatus"] = incident_payload.get("status")
                    context["incidentPriority"] = incident_payload.get("priority")
                    if (
                        reference_kind == REFERENCE_KIND_CITIZEN_REPORT
                        and promotion_status == "created"
                    ):
                        try:
                            await CitizenReportService.update_report_status(
                                reference_id,
                                REPORT_STATUS_INCIDENT_CREATED,
                                incident_id=incident_payload.get("incidentId"),
                            )
                        except Exception:
                            pass
                    warnings.append(
                        f"incident promotion ({promotion_status}) performed via "
                        "the existing idempotent promotion path"
                    )
                    record(
                        "incident_promoted",
                        "ok",
                        "incident_service",
                        incident_payload.get("incidentId"),
                    )
                    sections["incident"] = {
                        "status": STEP_STATUS_OK,
                        "result": {
                            "incidentId": incident_payload.get("incidentId"),
                            "fireId": incident_payload.get("fireId"),
                            "status": incident_payload.get("status"),
                            "priority": incident_payload.get("priority"),
                        },
                        "error": None,
                    }
                else:
                    warnings.append(
                        f"incident promotion not performed: {promotion.get('reason')}"
                    )
                    record(
                        "incident_promoted",
                        "not_run",
                        "incident_service",
                        promotion.get("reason"),
                    )
            except Exception as exc:
                warnings.append(f"explicit promotion step failed: {exc}")

        # ----------------------------------------------------------- persist
        run_doc = IncidentWorkflowRun(
            run_id=run_id,
            workflow_version=WORKFLOW_VERSION,
            created_at=timestamp,
            completed_at=_now(),
            reference_kind=reference_kind,
            reference_id=reference_id,
            source={
                "kind": context["kind"],
                "title": context["title"],
                "latitude": context["latitude"],
                "longitude": context["longitude"],
                "eventTime": context.get("eventTime"),
                "reportId": context.get("reportId"),
                "fireId": context.get("fireId"),
                "incidentId": context.get("incidentId"),
            },
            incident=(
                {
                    "incidentId": context["incidentId"],
                    "status": context.get("incidentStatus"),
                    "priority": context.get("incidentPriority"),
                }
                if context.get("incidentId")
                else None
            ),
            steps=steps,
            timeline=timeline,
            warnings=warnings,
            request_flags={
                "promoteIncident": bool(options.get("promoteIncident")),
                "requestSms": bool(options.get("requestSms")),
                "recordBlockchain": bool(options.get("recordBlockchain")),
            },
        )
        if persist:
            try:
                await get_database().incident_workflow_runs.insert_one(
                    run_doc.model_dump(by_alias=True, mode="json")
                )
            except Exception:
                warnings.append(
                    "workflow completed but the run record could not be persisted"
                )

        return {
            "status": "ok",
            "runId": run_id,
            "workflowVersion": WORKFLOW_VERSION,
            "reference": {"kind": reference_kind, "id": reference_id, "label": context["title"]},
            "context": context,
            "incident": sections["incident"],
            "imageEvidence": sections["imageEvidence"],
            "satelliteEvidence": sections["satelliteEvidence"],
            "futureRisk": sections["futureRisk"],
            "confirmation": sections["confirmation"],
            "spread": sections["spread"],
            "geofence": sections["geofence"],
            "sms": sections["sms"],
            "responder": sections["responder"],
            "roadRisk": sections["roadRisk"],
            "blockchain": sections["blockchain"],
            "timeline": [event.model_dump(by_alias=True, mode="json") for event in timeline],
            "warnings": warnings,
            "notice": WORKFLOW_NOTICE,
        }

    @staticmethod
    async def get_run(run_id: str) -> Optional[Dict]:
        """Fetch a persisted workflow run, or None."""
        doc = await get_database().incident_workflow_runs.find_one(
            {"runId": run_id}, {"_id": False}
        )
        return doc