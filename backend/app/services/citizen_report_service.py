"""Citizen Fire Report Service (Phase 5 Step 14.7.1).

Owns the report lifecycle for this foundation stage:
  * server-assigned human-readable report IDs (FR-YYYY-NNNNNN) via an atomic
    counter, so an ID is never fabricated before persistence succeeds
  * strict coordinate validation (rejects invalid input, never infers a spot)
  * safe local image storage keyed by the generated report ID
  * bounded listing (never unlimited) and singular retrieval

No citizen identity, no phone numbers, no fabricated data of any kind.
Subsequent steps (FIRMS correlation, AI validation, dedup, incident
creation, dispatch) are explicitly out of scope.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional

import pymongo
from pymongo.errors import DuplicateKeyError

from app import config
from app.db import get_database
from app.models.citizen_fire_report import (
    REPORT_STATUS_NEW,
    REPORT_STATUS_CORRELATED,
    REPORT_STATUS_INCIDENT_CREATED,
    REPORT_STATUS_REJECTED,
    REPORT_STATUS_RESOLVED,
    REPORT_STATUS_UNDER_REVIEW,
    CitizenFireReport,
)
from app.services.geo import validate_coordinates

REPORT_STATUSES = {
    REPORT_STATUS_NEW,
    REPORT_STATUS_UNDER_REVIEW,
    REPORT_STATUS_CORRELATED,
    REPORT_STATUS_INCIDENT_CREATED,
    REPORT_STATUS_RESOLVED,
    REPORT_STATUS_REJECTED,
}

# Documented lifecycle for the analysis step (14.7.3). Only the server-side
# citizen intelligence flow may move a report; nothing else may set INCIDENT_CREATED.
#   NEW → CORRELATED → INCIDENT_CREATED
# The remaining statuses are terminal / operator-only for later stages.
ALLOWED_REPORT_TRANSITIONS: Dict[str, set] = {
    REPORT_STATUS_NEW: {REPORT_STATUS_CORRELATED},
    REPORT_STATUS_CORRELATED: {REPORT_STATUS_INCIDENT_CREATED},
}

# Allowed image formats: magic-byte sniffing is the authority, not the
# declared MIME type alone. Extension and content type are derived from the
# detected format only.
_IMAGE_EXT_BY_MIME = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_CONTENT_TYPE_BY_EXT = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
_SAFE_FILENAME_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]*\.(jpg|png|webp)$")


class CitizenReportValidationError(ValueError):
    """Raised for invalid report input — mapped to HTTP 422 by the routes."""


class InvalidReportStatusError(ValueError):
    """Raised when a target report status is not part of the lifecycle."""


class InvalidReportTransitionError(ValueError):
    """Raised when a report lifecycle transition is not permitted."""


def sniff_image_format(data: bytes) -> Optional[str]:
    """Return the detected image extension ('jpg'|'png'|'webp') or None."""
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def validate_image_bytes(
    data: bytes,
    content_type: Optional[str] = None,
    max_bytes: Optional[int] = None,
) -> str:
    """Validate raw uploaded image bytes and return the detected extension.

    Raises CitizenReportValidationError for empty/oversized/unrecognised
    content. The declared MIME type is a first gate only; the sniffed format
    is the authority so a mislabeled payload is rejected.
    """
    limit = max_bytes or config.get_citizen_report_image_max_bytes()
    if not data:
        raise CitizenReportValidationError("Image file is empty.")
    if len(data) > limit:
        raise CitizenReportValidationError("Image is too large.")

    declared = (content_type or "").split(";")[0].strip().lower()
    if declared and declared not in _IMAGE_EXT_BY_MIME:
        raise CitizenReportValidationError(
            "Unsupported image type: please submit a JPG, PNG, or WebP image."
        )

    extension = sniff_image_format(data)
    if extension is None:
        raise CitizenReportValidationError(
            "Unsupported image content: please submit a valid JPG, PNG, or WebP image."
        )
    return extension


class CitizenReportService:
    # ------------------------------------------------------------- identity
    @staticmethod
    async def next_report_id() -> str:
        """Atomically allocate the next FR-YYYY-NNNNNN report ID.

        The counter document is created lazily by MongoDB on the first real
        submission (`find_one_and_update` with upsert) — no extra collection
        is created up front and nothing is written unless a report is saved.
        """
        now = datetime.now(timezone.utc)
        counter = await get_database().counters.find_one_and_update(
            {"name": "citizen_report_seq"},
            {"$inc": {"seq": 1}},
            upsert=True,
            return_document=pymongo.ReturnDocument.AFTER,
        )
        seq = (counter or {}).get("seq", 1)
        return f"FR-{now.year}-{int(seq):06d}"

    # --------------------------------------------------------- create side
    @staticmethod
    async def create_report(
        *,
        title: str,
        latitude: float,
        longitude: float,
        description: Optional[str] = None,
        image_bytes: Optional[bytes] = None,
        image_content_type: Optional[str] = None,
    ) -> CitizenFireReport:
        """Create and persist one citizen report; returns the stored model.

        The report ID is allocated only at this point (never before the
        submission is applied), coordinates must be valid, and any image must
        pass strict format/size validation.
        """
        normalized_title = (title or "").strip()
        if not normalized_title:
            raise CitizenReportValidationError("Report title is required.")
        if len(normalized_title) > 200:
            raise CitizenReportValidationError("Report title is too long.")

        try:
            validate_coordinates(float(latitude), float(longitude))
        except (TypeError, ValueError) as exc:
            raise CitizenReportValidationError(f"Invalid location: {exc}") from exc

        normalized_description = (description or "").strip() or None
        if normalized_description is not None and len(normalized_description) > 1000:
            raise CitizenReportValidationError("Description is too long.")

        image_extension = None
        image_size = None
        if image_bytes:
            image_extension = validate_image_bytes(image_bytes, image_content_type)
            image_size = len(image_bytes)

        now = datetime.now(timezone.utc)
        report_id = await CitizenReportService.next_report_id()

        report = CitizenFireReport(
            report_id=report_id,
            title=normalized_title,
            description=normalized_description,
            latitude=float(latitude),
            longitude=float(longitude),
            reported_at=now,
            status=REPORT_STATUS_NEW,
            created_at=now,
            updated_at=now,
            image_url=f"/citizen/reports/{report_id}/image" if image_extension else None,
            image_filename=f"{report_id}.{image_extension}" if image_extension else None,
            image_content_type=(_CONTENT_TYPE_BY_EXT[image_extension]
                                if image_extension else None),
            image_size=image_size,
        )

        if image_extension:
            CitizenReportService.write_image(report_id, image_extension, image_bytes)
        try:
            await get_database().citizen_fire_reports.insert_one(
                report.model_dump(by_alias=True)
            )
        except DuplicateKeyError:
            # Unique reportId guard — roll back the orphaned file best-effort.
            if report.image_filename:
                CitizenReportService.delete_image(report.image_filename)
            raise
        return report

    # ------------------------------------------------------------ read side
    @staticmethod
    async def get_report(report_id: str) -> Optional[CitizenFireReport]:
        document = await get_database().citizen_fire_reports.find_one(
            {"reportId": report_id}, {"_id": False}
        )
        return CitizenFireReport.model_validate(document) if document else None

    @staticmethod
    async def list_reports(
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[CitizenFireReport]:
        if not 1 <= int(limit) <= 100:
            raise CitizenReportValidationError("limit must be between 1 and 100")

        query: dict = {}
        if status:
            normalized = str(status).strip().upper()
            if normalized not in REPORT_STATUSES:
                raise CitizenReportValidationError(
                    f"invalid status filter {status!r}; allowed: {sorted(REPORT_STATUSES)}"
                )
            query["status"] = normalized

        documents = await get_database().citizen_fire_reports.find(
            query, {"_id": False}
        ).sort("reportedAt", -1).limit(int(limit)).to_list(None)
        return [CitizenFireReport.model_validate(document) for document in documents]

    # -------------------------------------------------------- status lifecycle
    @staticmethod
    async def update_report_status(
        report_id: str, new_status: str, incident_id: Optional[str] = None
    ) -> CitizenFireReport:
        """Advance a report through the documented lifecycle (14.7.3).

        NEW → CORRELATED → INCIDENT_CREATED is the only automatic path and is
        reserved for the server-side analysis flow. INCIDENT_CREATED can never
        be set by client input — only THIS method (invoked by the intelligence
        service after an incident exists) applies it.
        """
        report = await CitizenReportService.get_report(report_id)
        if report is None:
            raise InvalidReportStatusError(f"report {report_id} not found")

        normalized = str(new_status).strip().upper()
        if normalized not in REPORT_STATUSES:
            raise InvalidReportStatusError(
                f"invalid status {new_status!r}; allowed: {sorted(REPORT_STATUSES)}"
            )
        allowed = ALLOWED_REPORT_TRANSITIONS.get(report.status, set())
        if normalized not in allowed:
            raise InvalidReportTransitionError(
                f"transition {report.status} → {normalized} not allowed; "
                f"permitted from {report.status}: {sorted(allowed)}"
            )

        now = datetime.now(timezone.utc)
        update: dict = {"status": normalized, "updatedAt": now}
        if incident_id is not None:
            update["incidentId"] = incident_id
        await get_database().citizen_fire_reports.update_one(
            {"reportId": report_id}, {"$set": update}
        )
        updated = await CitizenReportService.get_report(report_id)
        if updated is None:  # pragma: no cover — read-back guard
            raise InvalidReportStatusError(f"report {report_id} not found")
        return updated

    # -------------------------------------------------------- image storage
    @staticmethod
    def _upload_dir() -> str:
        directory = config.get_citizen_report_upload_dir()
        os.makedirs(directory, exist_ok=True)
        return directory

    @staticmethod
    def write_image(report_id: str, extension: str, data: bytes) -> None:
        filename = f"{report_id}.{extension}"
        CitizenReportService.assert_safe_filename(filename)
        path = os.path.join(CitizenReportService._upload_dir(), filename)
        with open(path, "wb") as handle:
            handle.write(data)

    @staticmethod
    def delete_image(filename: str) -> None:
        if not CitizenReportService.assert_safe_filename(filename):
            return
        path = os.path.join(CitizenReportService._upload_dir(), filename)
        if os.path.isfile(path):
            os.remove(path)

    @staticmethod
    def assert_safe_filename(filename: str) -> bool:
        """Only our generated FR-...-NNNNNN.<ext> names ever reach disk."""
        return bool(_SAFE_FILENAME_RE.match(filename or ""))

    @staticmethod
    def resolve_image_path(filename: str) -> Optional[str]:
        if not CitizenReportService.assert_safe_filename(filename):
            return None
        path = os.path.join(CitizenReportService._upload_dir(), filename)
        # Defense-in-depth: served file must exist inside the upload dir.
        uploaded = os.path.realpath(CitizenReportService._upload_dir())
        resolved = os.path.realpath(path)
        if not (resolved.startswith(uploaded + os.sep) or resolved == uploaded):
            return None
        return resolved if os.path.isfile(resolved) else None