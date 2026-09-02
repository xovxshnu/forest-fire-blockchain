"""NASA FIRMS satellite fire detection service.

Phase 5 — Step 14.1 built the architecture foundation; Step 14.2 connects
the pipeline to the real NASA FIRMS Area API. No live FIRMS request is made
at runtime unless a valid FIRMS_API_KEY is present in the environment, and
the service never logs, stores or exposes the API key. It is embedded only
inside the request URL and that URL is scrubbed from any transport error.

Interfaces:
    fetch_fire_detections(...)  async FIRMS read → normalized detections
    fetch_live_observations(...) async live read → normalized response dict
    normalize_detection(...)    raw FIRMS row → FireDetection (throws on bad rows)
    deduplicate(...)            source_id dedup strategy (in-memory, per batch)
    save_detections(...)        persist new detections (source_id-gated)
    ingest(...)                 end-to-end live pipeline with summary counts

The default area is a bounded bbox matching the project's geographic scope
(Tamil Nadu, India) so accidental/manual runs always start small and safe.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import math
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pymongo.errors import BulkWriteError

from app import config
from app.db import get_database
from app.models.fire_detection import FireDetection
from app.services.geo import EARTH_RADIUS_KM, haversine_km, validate_bbox

FIRMS_SOURCE = "NASA FIRMS"

# FIRMS area API sources (verified against firms.modaps.eosdis.nasa.gov docs).
VALID_FIRMS_SOURCES = {
    "LANDSAT_NRT",
    "MODIS_NRT",
    "MODIS_SP",
    "VIIRS_SNPP_NRT",
    "VIIRS_SNPP_SP",
    "VIIRS_NOAA20_NRT",
    "VIIRS_NOAA20_SP",
    "VIIRS_NOAA21_NRT",
}

# Bounded default area (west,south,east,north) covering the project's
# geographic scope — Tamil Nadu, India. Keeps the first live request small.
# Canonical value lives in config (FIRMS_DEFAULT_AREA); this alias preserves
# the existing import surface.
DEFAULT_FIRMS_AREA = config.DEFAULT_FIRMS_AREA


class FIRMSConfigError(RuntimeError):
    """Raised when the FIRMS service is used without a configured API key."""


class FIRMSValidationError(ValueError):
    """Raised when a raw FIRMS detection row cannot be normalized."""


class FIRMSTransportError(RuntimeError):
    """Raised when a FIRMS HTTP request fails."""


class FIRMSService:
    # ------------------------------------------------------------------ config
    @staticmethod
    def is_configured() -> bool:
        return config.firms_configured()

    @staticmethod
    def config_status() -> Dict[str, object]:
        """Non-secret configuration status. Never includes the API key."""
        return {
            "enabled": config.get_firms_enabled(),
            "configured": config.firms_configured(),
            "provider": "NASA FIRMS",
            "base_url": config.get_firms_base_url(),
            "data_format": "json",
            "key_status": "configured" if config.get_firms_api_key() else "missing",
            "timeout_seconds": config.get_firms_timeout_seconds(),
            "max_results": config.get_firms_max_results(),
            "max_age_hours": config.get_firms_max_age_hours(),
            "default_area": config.get_firms_default_area(),
        }

    # ------------------------------------------------------------------ request
    @staticmethod
    def build_request_url(
        area: str = DEFAULT_FIRMS_AREA,
        source: str = "VIIRS_SNPP_NRT",
        day_range: int = 1,
    ) -> str:
        """Build the NASA FIRMS area API URL:
        {base}/json/{MAP_KEY}/{SOURCE}/{AREA}/{DAY_RANGE} (verified schema)."""
        key = config.get_firms_api_key()
        if not key:
            raise FIRMSConfigError("FIRMS_API_KEY is not configured")
        if source not in VALID_FIRMS_SOURCES:
            raise FIRMSValidationError(f"Unsupported FIRMS source: {source}")
        if not 1 <= day_range <= 5:
            raise FIRMSValidationError("day_range must be between 1 and 5")
        if not area:
            raise FIRMSValidationError("area must be a bbox (west,south,east,north) or 'world'")
        return f"{config.get_firms_base_url()}/json/{key}/{source}/{area}/{day_range}"

    @staticmethod
    def _http_get_json(url: str) -> object:
        """Synchronous FIRMS GET (runs inside a thread via asyncio.to_thread).

        Standard-library only — no new HTTP dependency was required.
        """
        try:
            with urllib.request.urlopen(url, timeout=config.get_firms_timeout_seconds()) as response:
                payload = response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # The request URL embeds the API key; scrub it from the error so
            # the secret can never surface in logs, exceptions or responses.
            message = str(exc).replace(url, "[REDACTED]")
            raise FIRMSTransportError(f"FIRMS request failed: {message}") from exc

        try:
            return json.loads(payload.decode("utf-8"))
        except json.JSONDecodeError:
            # The JSON format is requested; tolerate a CSV body defensively.
            return list(csv.DictReader(io.StringIO(payload.decode("utf-8"))))

    @staticmethod
    async def _fetch_and_normalize(
        area: str = DEFAULT_FIRMS_AREA,
        source: str = "VIIRS_SNPP_NRT",
        day_range: int = 1,
    ) -> tuple:
        """Execute one real FIRMS request and normalize every row independently.

        Returns (rows, valid_detections, invalid_reasons). A single malformed
        detection is recorded and skipped — it never aborts the batch.
        """
        url = FIRMSService.build_request_url(area=area, source=source, day_range=day_range)
        raw_payload = await asyncio.to_thread(FIRMSService._http_get_json, url)
        rows = raw_payload if isinstance(raw_payload, list) else raw_payload.get("data", [])

        valid: List[FireDetection] = []
        invalid: List[str] = []
        for row in rows:
            try:
                valid.append(FIRMSService.normalize_detection(row))
            except FIRMSValidationError as exc:
                invalid.append(str(exc))
                continue
        return rows, valid, invalid

    @staticmethod
    async def fetch_fire_detections(
        area: str = DEFAULT_FIRMS_AREA,
        source: str = "VIIRS_SNPP_NRT",
        day_range: int = 1,
    ) -> List[FireDetection]:
        """Fetch, validate, normalize and deduplicate FIRMS detections. Only
        valid rows are returned; malformed rows are skipped, never fatal."""
        _, valid, _invalid = await FIRMSService._fetch_and_normalize(
            area=area, source=source, day_range=day_range
        )
        return FIRMSService.deduplicate(valid)

    @staticmethod
    async def ingest(
        area: str = DEFAULT_FIRMS_AREA,
        source: str = "VIIRS_SNPP_NRT",
        day_range: int = 1,
        persist: bool = True,
    ) -> Dict[str, object]:
        """End-to-end live ingestion: real FIRMS fetch → validation →
        normalization → deduplication → idempotent MongoDB persistence.

        Returns a non-secret summary (counts + provenance). Never includes,
        logs or constructs the API key.

        Summary semantics:
            received         raw FIRMS rows returned by the API
            valid            rows that normalized successfully
            rejected         received - valid (malformed rows)
            duplicates       valid rows not inserted (in-batch repeats +
                             observations already persisted from a prior run)
            new_records      rows actually inserted into MongoDB
            already_existing already-persisted rows (re-ingestion idempotent)
        """
        rows, valid, invalid = await FIRMSService._fetch_and_normalize(
            area=area, source=source, day_range=day_range
        )
        unique = FIRMSService.deduplicate(valid)
        inserted = 0
        already_existing = 0
        if persist:
            inserted = await FIRMSService.save_detections(unique)
            already_existing = len(unique) - inserted

        return {
            "status": "ok",
            "provider": FIRMS_SOURCE,
            "area": area,
            "source": source,
            "day_range": day_range,
            "received": len(rows),
            "valid": len(valid),
            "rejected": len(invalid),
            "duplicates": len(valid) - inserted,
            "new_records": inserted,
            "already_existing": already_existing,
            "rejection_reasons": invalid[:20],
            "ingested_at": datetime.now(timezone.utc).isoformat(),
        }

    # ------------------------------------------------------------ live reads
    @staticmethod
    def aoi_from_point(
        latitude: float, longitude: float, radius_km: float
    ) -> tuple:
        """Bounding box (west,south,east,north) around a point + radius.

        A small square is deliberately used (not a circle) because the FIRMS
        area API only accepts a bbox; the exact radius filter is applied
        downstream with the existing haversine utility.
        """
        delta_lat = radius_km / EARTH_RADIUS_KM * 180.0 / math.pi
        cos_lat = max(abs(math.cos(math.radians(latitude))), 1e-6)
        delta_lng = radius_km / (EARTH_RADIUS_KM * cos_lat) * 180.0 / math.pi
        west = max(longitude - delta_lng, -180.0)
        east = min(longitude + delta_lng, 180.0)
        south = max(latitude - delta_lat, -90.0)
        north = min(latitude + delta_lat, 90.0)
        return west, south, east, north

    @staticmethod
    def _observation_payload(detection: FireDetection, product: str, retrieved_at: datetime) -> Dict[str, object]:
        """Normalized camelCase observation with explicit age metadata.

        Only fields FIRMS actually provides are present; anything the provider
        omitted stays null (v3 project convention). `detected_at` is the
        satellite observation (acquisition) time — `retrieved_at` (the API
        retrieval time) is separate and both are always distinguishable.
        """
        payload = detection.model_dump(by_alias=True)
        payload["product"] = product
        age_hours = (retrieved_at - detection.detected_at).total_seconds() / 3600.0
        payload["detectionAgeHours"] = round(age_hours, 3)
        return payload

    @staticmethod
    async def fetch_live_observations(
        west: Optional[float] = None,
        south: Optional[float] = None,
        east: Optional[float] = None,
        north: Optional[float] = None,
        source: str = "VIIRS_SNPP_NRT",
        day_range: int = 1,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius_km: Optional[float] = None,
        max_age_hours: Optional[float] = None,
        max_results: Optional[int] = None,
    ) -> Dict[str, object]:
        """Fetch live NASA FIRMS active-fire observations and normalize them.

        The caller must already have validated the query shape; this method
        applies the remaining safety boundaries deterministically:

            - FIRMS must be enabled AND configured (else FIRMSConfigError → the
              caller reports an honest UNAVAILABLE; no fabricated data).
            - the area must be a valid bbox (geo.validate_bbox).
            - a point + radius mode is supported: a square bbox is queried and
              the exact radius filter reuses the existing haversine utility.
            - observations older than max_age_hours are dropped and counted as
              `staleOmitted`; they are never silently presented as current.
            - at most `maxResults` observations are returned.

        Returns a non-secret response dict:
            status "ok" | observations[]; counts; product/source metadata;
            retrievedAt (API retrieval time), timeWindow (query coverage) and
            a notice clarifying what the data is (and is not).
        """
        if not config.firms_effective_enabled():
            if not config.get_firms_enabled():
                raise FIRMSConfigError(
                    "NASA FIRMS integration is unavailable because FIRMS_ENABLED is off."
                )
            raise FIRMSConfigError(
                "NASA FIRMS integration is unavailable because no API key is configured."
            )
        if source not in VALID_FIRMS_SOURCES:
            raise FIRMSValidationError(f"Unsupported FIRMS source: {source}")
        if not 1 <= day_range <= 5:
            raise FIRMSValidationError("day_range must be between 1 and 5")

        if lat is not None or lng is not None or radius_km is not None:
            if lat is None or lng is None:
                raise FIRMSValidationError("point mode requires both lat and lng")
            if radius_km is None or radius_km <= 0:
                raise FIRMSValidationError("point mode requires a positive radius_km")
            west, south, east, north = FIRMSService.aoi_from_point(lat, lng, radius_km)
        else:
            if west is None or south is None or east is None or north is None:
                area = config.get_firms_default_area()
                try:
                    west, south, east, north = (float(part.strip()) for part in area.split(","))
                except (ValueError, AttributeError):
                    raise FIRMSValidationError(f"invalid default area: {area!r}") from None
        try:
            validate_bbox(west, south, east, north)
        except ValueError as exc:
            raise FIRMSValidationError(str(exc)) from exc

        area = f"{west},{south},{east},{north}"
        retrieved_at = datetime.now(timezone.utc)
        effective_max_age = float(max_age_hours if max_age_hours is not None else config.get_firms_max_age_hours())
        effective_max_results = int(max_results if max_results is not None else config.get_firms_max_results())
        if effective_max_age <= 0:
            raise FIRMSValidationError("max_age_hours must be positive")
        if effective_max_results <= 0:
            raise FIRMSValidationError("max_results must be positive")

        _, valid, invalid = await FIRMSService._fetch_and_normalize(
            area=area, source=source, day_range=day_range
        )
        unique = FIRMSService.deduplicate(valid)

        observations: List[Dict[str, object]] = []
        stale_omitted = 0
        spatially_filtered_out = 0
        for detection in unique:
            age_hours = (retrieved_at - detection.detected_at).total_seconds() / 3600.0
            if abs(float(age_hours)) > effective_max_age:
                stale_omitted += 1
                continue
            if lat is not None:
                try:
                    distance = haversine_km(lat, lng, detection.latitude, detection.longitude)
                except ValueError:
                    spatially_filtered_out += 1
                    continue
                if distance > radius_km:
                    spatially_filtered_out += 1
                    continue
            observations.append(
                FIRMSService._observation_payload(detection, source, retrieved_at)
            )

        return {
            "status": "ok",
            "provider": FIRMS_SOURCE,
            "source": FIRMS_SOURCE,
            "product": source,
            "area": area,
            "query": {
                "west": west,
                "south": south,
                "east": east,
                "north": north,
                "lat": lat,
                "lng": lng,
                "radiusKm": radius_km,
                "days": day_range,
                "source": source,
            },
            "capability": FIRMSService.config_status(),
            "retrievedAt": retrieved_at.isoformat(),
            "timeWindow": {
                "start": (retrieved_at - timedelta(days=day_range)).isoformat(),
                "end": retrieved_at.isoformat(),
            },
            "maxAgeHours": effective_max_age,
            "received": len(valid) + len(invalid),
            "valid": len(valid),
            "rejected": len(invalid),
            "staleOmitted": stale_omitted,
            "spatiallyFilteredOut": spatially_filtered_out,
            "count": len(observations),
            "observations": observations[:effective_max_results],
            "notice": (
                "NASA FIRMS reports active-fire observations near-real-time. "
                "These are NOT official ground truth, not minute-by-minute "
                "satellite imagery, and not an automatic incident/SMS/dispatch."
            ),
        }

    # ------------------------------------------------------------------ parsing
    @staticmethod
    def normalize_detection(raw: Dict) -> FireDetection:
        """Normalize one FIRMS row into a validated FireDetection.

        FIRMS area rows carry: latitude, longitude, bright_ti4, acq_date,
        acq_time, satellite, instrument, confidence, version, frp, daynight.
        Data provenance is fixed to source="NASA FIRMS".
        """
        try:
            latitude = float(raw.get("latitude"))
            longitude = float(raw.get("longitude"))
        except (TypeError, ValueError):
            raise FIRMSValidationError("missing or invalid latitude/longitude") from None

        if not -90.0 <= latitude <= 90.0:
            raise FIRMSValidationError(f"latitude out of range: {latitude}")
        if not -180.0 <= longitude <= 180.0:
            raise FIRMSValidationError(f"longitude out of range: {longitude}")

        if raw.get("acq_date") in (None, "") or raw.get("acq_time") in (None, ""):
            raise FIRMSValidationError("row is missing acq_date/acq_time")

        try:
            day = datetime.strptime(str(raw["acq_date"]).strip(), "%Y-%m-%d").date()
            minute = datetime.strptime(str(int(raw["acq_time"])).zfill(4), "%H%M").time()
        except ValueError:
            raise FIRMSValidationError("invalid acq_date/acq_time") from None
        detected_at = datetime.combine(day, minute, tzinfo=timezone.utc)

        def _opt_float(key: str) -> Optional[float]:
            value = raw.get(key)
            if value in (None, ""):
                return None
            try:
                return float(value)
            except (TypeError, ValueError):
                raise FIRMSValidationError(f"invalid {key}: {value!r}") from None

        satellite = str(raw.get("satellite") or "").strip() or None
        instrument = str(raw.get("instrument") or "").strip() or None
        confidence = raw.get("confidence")
        if confidence is not None:
            confidence = str(confidence)

        source_id = FIRMSService._build_source_id(
            satellite, instrument, detected_at, latitude, longitude
        )

        return FireDetection(
            fire_id=str(uuid.uuid4()),
            latitude=latitude,
            longitude=longitude,
            detected_at=detected_at,
            created_at=datetime.now(timezone.utc),
            confidence=confidence,
            brightness=_opt_float("bright_ti4"),
            satellite=satellite,
            instrument=instrument,
            source=FIRMS_SOURCE,
            source_id=source_id,
            location={"type": "Point", "coordinates": [longitude, latitude]},
            frp=_opt_float("frp"),
            daynight=str(raw.get("daynight") or "").strip() or None,
            version=str(raw.get("version") or "").strip() or None,
            scan=_opt_float("scan"),
            track=_opt_float("track"),
        )

    @staticmethod
    def _build_source_id(
        satellite: Optional[str],
        instrument: Optional[str],
        detected_at: datetime,
        latitude: float,
        longitude: float,
    ) -> str:
        """Deterministic detection key for deduplication across re-ingestion."""
        token = (
            f"{satellite or '-'}|{instrument or '-'}|{detected_at.isoformat()}"
            f"|{latitude:.6f}|{longitude:.6f}"
        )
        return uuid.uuid5(uuid.NAMESPACE_DNS, token).hex

    # ------------------------------------------------------------------ dedup
    @staticmethod
    def deduplicate(detections: List[FireDetection]) -> List[FireDetection]:
        """Drop repeats on source_id within a batch (order preserved).

        The MongoDB unique index on sourceId is the final guard on disk.
        """
        seen: set = set()
        unique: List[FireDetection] = []
        for detection in detections:
            if detection.source_id in seen:
                continue
            seen.add(detection.source_id)
            unique.append(detection)
        return unique

    # ------------------------------------------------------------------ persist
    @staticmethod
    async def save_detections(detections: List[FireDetection]) -> int:
        """Persist detections not already stored (keyed on sourceId).

        Idempotent and non-destructive: storage is gated by the unique
        sourceId index and an explicit existence pre-query; existing rows are
        never overwritten.
        """
        if not detections:
            return 0

        detections = FIRMSService.deduplicate(detections)
        db = get_database()

        existing = await db.fire_detections.find(
            {"sourceId": {"$in": [d.source_id for d in detections]}},
            {"_id": False, "sourceId": True},
        ).to_list(None)
        existing_ids = {doc.get("sourceId") for doc in existing}

        new_rows = [
            d.model_dump(by_alias=True)
            for d in detections
            if d.source_id not in existing_ids
        ]
        if not new_rows:
            return 0

        try:
            result = await db.fire_detections.insert_many(new_rows, ordered=False)
            return int(result.inserted_count)
        except BulkWriteError as exc:
            # Unique source_id guard rejected some rows mid-batch; report
            # the number actually written on this attempt.
            return int(exc.details.get("nInserted", 0))