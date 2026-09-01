"""Citizen Report Correlation / Corroboration Service (Step 14.7.7).

Deterministic service that finds other citizen reports near a given
report (within a configurable radius and time window) to support
corroboration and duplicate-incident protection.

Honesty rules:
  * No fabricated reports or distances.
  * Only REJECTED and RESOLVED reports are excluded from corroboration.
  * Results are sorted deterministically: distance ascending, then
    reportId ascending.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional

from app import config
from app.db import get_database
from app.services.geo import haversine_km

_CORROBORATION_RADIUS_KM = config.get_corroboration_radius_km()
_CORROBORATION_TIME_WINDOW_MINUTES = config.get_corroboration_time_window_minutes()


async def find_corroborating_reports(
    report_id: str,
    latitude: float,
    longitude: float,
    reported_at: datetime,
    statuses_to_exclude: Optional[List[str]] = None,
) -> Dict:
    """Find citizen reports that corroborate the given report.

    Returns a dict with corroboratingReports (sorted), corroboratingCount,
    correlationRadiusKm, and corroborationTimeWindowMinutes.
    """
    exclude = statuses_to_exclude or ["REJECTED", "RESOLVED"]
    window_start = reported_at - timedelta(minutes=_CORROBORATION_TIME_WINDOW_MINUTES)
    window_end = reported_at + timedelta(minutes=_CORROBORATION_TIME_WINDOW_MINUTES)

    documents = await get_database().citizen_fire_reports.find(
        {
            "reportId": {"$ne": report_id},
            "status": {"$nin": exclude},
            "reportedAt": {"$gte": window_start, "$lte": window_end},
        },
        {"_id": False},
    ).to_list(None)

    corroborating_reports: List[dict] = []
    for doc in documents:
        doc_lat = doc.get("latitude")
        doc_lng = doc.get("longitude")
        if doc_lat is None or doc_lng is None:
            continue
        try:
            dist = haversine_km(latitude, longitude, float(doc_lat), float(doc_lng))
        except Exception:
            continue
        if dist > _CORROBORATION_RADIUS_KM:
            continue
        corroborating_reports.append({
            "reportId": doc["reportId"],
            "distanceKm": round(dist, 3),
            "timeDifferenceMinutes": round(
                abs((doc["reportedAt"] - reported_at).total_seconds() / 60),
                1,
            ),
        })

    corroborating_reports.sort(key=lambda r: (r["distanceKm"], r["reportId"]))

    return {
        "corroboratingReports": corroborating_reports,
        "corroboratingCount": len(corroborating_reports),
        "corroborationRadiusKm": _CORROBORATION_RADIUS_KM,
        "corroborationTimeWindowMinutes": _CORROBORATION_TIME_WINDOW_MINUTES,
    }


def build_corroboration_field(
    corroborating_reports_result: Dict,
) -> Dict:
    """Build the corroboration field for CitizenReportIntelligence."""
    return {
        "corroboratingReports": corroborating_reports_result.get("corroboratingReports", []),
        "corroboratingCount": corroborating_reports_result.get("corroboratingCount", 0),
        "corroborationRadiusKm": corroborating_reports_result.get("corroborationRadiusKm", _CORROBORATION_RADIUS_KM),
        "corroborationTimeWindowMinutes": corroborating_reports_result.get("corroborationTimeWindowMinutes", _CORROBORATION_TIME_WINDOW_MINUTES),
    }