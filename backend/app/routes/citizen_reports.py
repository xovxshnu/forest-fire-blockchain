"""Citizen Fire Report API (Phase 5 Step 14.7.1).

    POST /citizen/reports                  multipart/form-data report creation
    GET  /citizen/reports                  bounded, status-filterable listing
    GET  /citizen/reports/{report_id}      404 if missing
    GET  /citizen/reports/{report_id}/image  safe image retrieval by report only

The public submit accepts only real browser-GPS coordinates and a real image
(jpg/png/webp, magic-byte verified, size-bounded). The operator list never
exposes filesystem paths or internal stacks.
"""
import os
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from app import config
from app.models.citizen_fire_report import CitizenFireReport
from app.models.citizen_report_intelligence import CitizenReportIntelligence
from app.services.citizen_report_service import (
    CitizenReportService,
    CitizenReportValidationError,
)
from app.services.image_verification_service import (
    build_image_verification_result,
    classify_image_bytes,
)
from app.services.citizen_report_intelligence_service import (
    CitizenReportIntelligenceService,
    CitizenReportNotFoundError,
)

router = APIRouter(prefix="/citizen", tags=["Citizen Reports"])


async def _read_image_bounded(upload: UploadFile) -> bytes:
    """Read an upload in chunks, never buffering past the configured limit."""
    limit = config.get_citizen_report_image_max_bytes()
    data = b""
    while len(data) <= limit:
        chunk = await upload.read(65536)
        if not chunk:
            break
        data += chunk
    return data


@router.post(
    "/reports",
    response_model=CitizenFireReport,
    status_code=201,
)
async def create_citizen_report(
    title: str = Form(...),
    latitude: float = Form(...),
    longitude: float = Form(...),
    description: Optional[str] = Form(None),
    image: Optional[UploadFile] = File(None),
):
    """Create a citizen fire report (multipart/form-data).

    Only title, latitude and longitude are required; description and image are
    optional. The server assigns reportId/reportedAt/status=NEW and never
    trusts client timestamps.
    """
    image_bytes = None
    image_content_type = None
    if image is not None and image.filename:
        image_bytes = await _read_image_bounded(image)
        image_content_type = image.content_type
        limit = config.get_citizen_report_image_max_bytes()
        if len(image_bytes) > limit:
            raise HTTPException(status_code=422, detail="Image is too large.")

    try:
        return await CitizenReportService.create_report(
            title=title,
            latitude=latitude,
            longitude=longitude,
            description=description,
            image_bytes=image_bytes,
            image_content_type=image_content_type,
        )
    except CitizenReportValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/reports", response_model=List[CitizenFireReport])
async def list_citizen_reports(
    status: Optional[str] = None,
    limit: int = Query(100, ge=1, le=100),
):
    """Bounded listing, newest first; optional status filter."""
    try:
        return await CitizenReportService.list_reports(status=status, limit=limit)
    except CitizenReportValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/reports/{report_id}", response_model=CitizenFireReport)
async def get_citizen_report(report_id: str):
    report = await CitizenReportService.get_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"report {report_id} not found")
    return report


@router.get("/reports/{report_id}/intelligence", response_model=CitizenReportIntelligence)
async def get_citizen_report_intelligence(report_id: str):
    """Read-only live intelligence for a real citizen report (Step 14.7.3).

    Never mutates report status and never creates an incident — it is a pure
    assessment of current evidence (correlation, FIRMS, AI risk, resources).
    """
    try:
        intelligence = await CitizenReportIntelligenceService.assess(
            report_id, persist=False
        )
    except CitizenReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return CitizenReportIntelligence.model_validate(intelligence)


@router.post("/reports/{report_id}/analyze", response_model=CitizenReportIntelligence)
async def analyze_citizen_report(report_id: str):
    """Explicit operator driven analysis + promotion (Step 14.7.3).

    Server decides the outcome: status advances NEW → CORRELATED, and when the
    report is eligible (HIGH/MEDIUM spatial correlation) it is promoted into
    the existing FireIncident system (idempotent by report ID). INCIDENT_CREATED
    can never be set by client input.
    """
    try:
        intelligence = await CitizenReportIntelligenceService.assess(
            report_id, persist=True
        )
    except CitizenReportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return CitizenReportIntelligence.model_validate(intelligence)


@router.get("/reports/{report_id}/image")
async def get_citizen_report_image(report_id: str):
    """Serve a stored citizen image ONLY through its report association."""
    report = await CitizenReportService.get_report(report_id)
    if report is None or not report.image_filename:
        raise HTTPException(status_code=404, detail=f"report {report_id} image not found")

    path = CitizenReportService.resolve_image_path(report.image_filename)
    if path is None:
        raise HTTPException(status_code=404, detail=f"report {report_id} image not found")

    media_type = report.image_content_type or "application/octet-stream"
    return FileResponse(path, media_type=media_type, filename=os.path.basename(path))


@router.get("/reports/{report_id}/image-verification")
async def get_citizen_report_image_verification(report_id: str):
    """Return AI image verification status for a citizen report (Step 14.7.6).

    Runs the real CNN over the stored image bytes when available; UNAVAILABLE
    when there is no image, the model is not configured, or inference fails.
    """
    report = await CitizenReportService.get_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"report {report_id} not found")
    if not report.image_filename:
        return build_image_verification_result(report.image_url)

    path = CitizenReportService.resolve_image_path(report.image_filename)
    if path is None:
        return build_image_verification_result(report.image_url)
    try:
        with open(path, "rb") as handle:
            image_bytes = handle.read()
    except OSError:
        return build_image_verification_result(report.image_url)
    return classify_image_bytes(image_bytes, report.image_content_type)