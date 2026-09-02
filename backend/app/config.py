"""Application configuration (environment-driven).

Project convention: runtime configuration is read from environment
variables loaded from backend/.env via python-dotenv (same mechanism as
app/db.py). No secrets are ever hardcoded or exported anywhere.
"""
import os
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

# Official NASA LANCE FIRMS Area API base — verified against
# https://firms.modaps.eosdis.nasa.gov/api/area/ (API v4, JSON format).
DEFAULT_FIRMS_BASE_URL = "https://firms.modaps.eosdis.nasa.gov/api/area"

# Bounded default area (west,south,east,north) matching the project's
# geographic scope — Tamil Nadu, India. Keeps default live requests small and
# safe. Configurable via FIRMS_DEFAULT_AREA.
DEFAULT_FIRMS_AREA = "76.0,8.0,80.5,13.5"

# FIRMS is a no-op unless a FIRMS_API_KEY is present. FIRMS_ENABLED is an
# explicit kill-switch on top of that: only when both are on can the backend
# issue live NASA requests. Default on, because without a key nothing fires.
DEFAULT_FIRMS_ENABLED = True

# Outbound FIRMS request timeout (seconds). Near-real-time provisioning can be
# slow; 30s matches the service's original hardcoded timeout.
DEFAULT_FIRMS_TIMEOUT_SECONDS = 30.0

# Cap on observations returned by GET /firms/active-fires in one response.
DEFAULT_FIRMS_MAX_RESULTS = 100

# Observations older than this are treated as stale and omitted from live
# responses / evidence. Matches the confirmation satellite max-age default so
# the live FIRMS read and the confirmation policy stay consistent.
DEFAULT_FIRMS_MAX_AGE_HOURS = 48.0

# Spatial correlation proximity radius (fire → forest, in km). Configurable
# via FIRE_FOREST_CORRELATION_RADIUS_KM; a fire beyond this radius from every
# forest zone is classified OUTSIDE_PROXIMITY (not a forest-adjacent event).
DEFAULT_FIRE_FOREST_CORRELATION_RADIUS_KM = 25.0

# Incident → emergency resource search radius (km). Configurable via
# INCIDENT_RESOURCE_RADIUS_KM; surfaced as proximityRadiusKm in responses.
DEFAULT_INCIDENT_RESOURCE_RADIUS_KM = 25.0

# Citizen fire report image uploads (Phase 5 Step 14.7.1). Local development
# storage under backend/uploads/citizen_reports — no external service. Only
# jpg/png/webp are accepted and only sizes up to CITIZEN_REPORT_IMAGE_MAX_BYTES.
DEFAULT_CITIZEN_REPORT_IMAGE_MAX_BYTES = 10 * 1024 * 1024
_DEFAULT_CITIZEN_REPORT_UPLOAD_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "uploads",
    "citizen_reports",
)


def get_incident_resource_radius_km() -> float:
    """Proximity threshold for incident → resource search (km)."""
    raw = (os.getenv("INCIDENT_RESOURCE_RADIUS_KM") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return DEFAULT_INCIDENT_RESOURCE_RADIUS_KM


def get_citizen_report_image_max_bytes() -> int:
    """Maximum accepted citizen-report image size in bytes."""
    raw = (os.getenv("CITIZEN_REPORT_IMAGE_MAX_BYTES") or "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return DEFAULT_CITIZEN_REPORT_IMAGE_MAX_BYTES


def get_citizen_firms_evidence_radius_km() -> float:
    """Proximity threshold for NASA FIRMS evidence around a citizen report (km).

    Persisted detections within this radius of the real report GPS are treated
    as satellite corroboration. Absence of detections is honest evidence
    absence — never a claim that no fire exists. Configurable via
    CITIZEN_FIRMS_EVIDENCE_RADIUS_KM.
    """
    raw = (os.getenv("CITIZEN_FIRMS_EVIDENCE_RADIUS_KM") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return 25.0


def get_citizen_report_upload_dir() -> str:
    """Directory for locally stored citizen-report images (created on demand).

    Overridable via CITIZEN_REPORT_UPLOAD_DIR. Production MUST point this at a
    persistent volume; ephemeral disks lose uploaded photos on restart.
    The stored image reference is always the public API route, never this path.
    """
    return (os.getenv("CITIZEN_REPORT_UPLOAD_DIR") or "").strip() or _DEFAULT_CITIZEN_REPORT_UPLOAD_DIR


def get_corroboration_radius_km() -> float:
    """Radius (km) for finding corroborating citizen reports near a report."""
    raw = (os.getenv("CORROBORATION_RADIUS_KM") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return 5.0


def get_corroboration_time_window_minutes() -> float:
    """Time window (minutes) for corroborating citizen reports."""
    raw = (os.getenv("CORROBORATION_TIME_WINDOW_MINUTES") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return 30.0


def get_fire_forest_correlation_radius_km() -> float:
    """Proximity threshold for fire→forest spatial correlation (km)."""
    raw = (os.getenv("FIRE_FOREST_CORRELATION_RADIUS_KM") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return DEFAULT_FIRE_FOREST_CORRELATION_RADIUS_KM


def get_firms_api_key() -> Optional[str]:
    """Return the FIRMS API key from the environment, or None if unset.

    The key is read lazily (not cached or logged). Never expose it outside
    the backend process.
    """
    key = os.getenv("FIRMS_API_KEY")
    if not key or not key.strip():
        return None
    return key.strip()


def get_firms_base_url() -> str:
    """Return the configured FIRMS base URL, defaulting to the official NASA
    endpoint when FIRMS_BASE_URL is not set."""
    url = (os.getenv("FIRMS_BASE_URL") or "").strip().rstrip("/")
    return url or DEFAULT_FIRMS_BASE_URL


def firms_configured() -> bool:
    """True when a FIRMS API key is available in the environment."""
    return get_firms_api_key() is not None


def get_firms_enabled() -> bool:
    """True unless FIRMS_ENABLED explicitly disables live NASA requests.

    Defaults to on: with no API key the service is still a no-op, so the
    default cannot cause live traffic. The literal value `true`/`1`/`yes`/`on`
    (case-insensitive) enables; `false`/`0`/`no`/`off` disables.
    """
    raw = (os.getenv("FIRMS_ENABLED") or "").strip().lower()
    if raw in ("false", "0", "no", "off"):
        return False
    if raw in ("true", "1", "yes", "on"):
        return True
    return DEFAULT_FIRMS_ENABLED


def firms_effective_enabled() -> bool:
    """True only when FIRMS is both enabled AND an API key is configured.

    This is the gate every live request path uses. A disabled service or a
    missing key produces an honest UNAVAILABLE — never fabricated data.
    """
    return get_firms_enabled() and get_firms_api_key() is not None


def get_firms_timeout_seconds() -> float:
    """Outbound FIRMS request timeout in seconds (FIRMS_TIMEOUT_SECONDS)."""
    try:
        value = float((os.getenv("FIRMS_TIMEOUT_SECONDS") or "").strip())
        if value > 0:
            return value
    except ValueError:
        pass
    return DEFAULT_FIRMS_TIMEOUT_SECONDS


def get_firms_max_results() -> int:
    """Maximum FIRMS observations returned per live response."""
    try:
        value = int((os.getenv("FIRMS_MAX_RESULTS") or "").strip())
        if value > 0:
            return value
    except ValueError:
        pass
    return DEFAULT_FIRMS_MAX_RESULTS


def get_firms_max_age_hours() -> float:
    """Stale-age threshold (hours) for live FIRMS observations."""
    try:
        value = float((os.getenv("FIRMS_MAX_AGE_HOURS") or "").strip())
        if value > 0:
            return value
    except ValueError:
        pass
    return DEFAULT_FIRMS_MAX_AGE_HOURS


def get_firms_default_area() -> str:
    """Default FIRMS area bbox string (west,south,east,north) — Tamil Nadu."""
    area = (os.getenv("FIRMS_DEFAULT_AREA") or "").strip()
    return area or DEFAULT_FIRMS_AREA


def get_image_verification_model_name() -> Optional[str]:
    """Return the configured image verification model name, or None."""
    key = os.getenv("AI_IMAGE_VERIFICATION_MODEL")
    if not key or not key.strip():
        return None
    return key.strip()


def get_image_verification_model_path() -> Optional[str]:
    """Return the path to the CNN image-verification checkpoint, or None.

    The model must be explicitly configured via AI_IMAGE_VERIFICATION_MODEL
    (name) to enable the feature; the artifact path is read from
    AI_IMAGE_VERIFICATION_MODEL_PATH and, if unset, defaults to the checked-in
    artifact under the project tree (mirroring how model_loader.py resolves the
    RandomForest artifact). Returns None only when no usable path can be found,
    in which case the service reports UNAVAILABLE.
    """
    raw = (os.getenv("AI_IMAGE_VERIFICATION_MODEL_PATH") or "").strip()
    if raw:
        return raw
    if not os.getenv("AI_IMAGE_VERIFICATION_MODEL", "").strip():
        return None
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    default = root / "ai-model" / "models" / "fire_cnn_v1.pt"
    return str(default)


def get_image_verification_uncertain_threshold() -> float:
    """Max softmax confidence below which a result is UNCERTAIN."""
    raw = (os.getenv("AI_IMAGE_VERIFICATION_CONFIDENCE_THRESHOLD") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if 0.0 < value <= 1.0:
            return value
    return 0.55


def get_bilstm_model_name() -> Optional[str]:
    """Return the configured BiLSTM temporal model name, or None."""
    key = os.getenv("AI_BILSTM_MODEL")
    if not key or not key.strip():
        return None
    return key.strip()


def get_bilstm_model_path() -> Optional[str]:
    """Return the path to the BiLSTM checkpoint, or None.

    The feature must be explicitly enabled via AI_BILSTM_MODEL (name); the
    artifact path is read from AI_BILSTM_MODEL_PATH and defaults to the
    checked-in temporal artifact under the project tree. None with an honest
    explanation from the service whenever the feature is off or unusable.
    """
    raw = (os.getenv("AI_BILSTM_MODEL_PATH") or "").strip()
    if raw:
        return raw
    if not os.getenv("AI_BILSTM_MODEL", "").strip():
        return None
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    default = root / "ai-model" / "models" / "fire_bilstm_v1.pt"
    return str(default)


def get_bilstm_risk_policy_path() -> Optional[str]:
    """Path to the operational risk-policy JSON (shared with RandomForest)."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    default = root / "ai-model" / "models" / "risk_policy.json"
    raw = os.getenv("AI_RISK_POLICY_PATH")
    if raw and raw.strip():
        return raw.strip()
    return str(default)


def get_confirmation_satellite_radius_km() -> float:
    """Spatial relevance radius for satellite corroboration (km).

    A FIRMS/VIIRS hotspot only counts toward fire confirmation when it lies
    within this distance of the reported event location. Configurable via
    CONFIRMATION_SATELLITE_RADIUS_KM. Reuses the same geographic primitives as
    the citizen-report FIRMS evidence radius; hotspots beyond it are recorded
    but never treated as corroboration.
    """
    raw = (os.getenv("CONFIRMATION_SATELLITE_RADIUS_KM") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return 25.0


def get_confirmation_freshness_hours() -> float:
    """Freshness window (hours) for a satellite hotspot to corroborate a report.

    A hotspot observed within this window of the event time is treated as a
    current observation. Older hotspots are still recorded but are explicitly
    age-capped (see get_confirmation_satellite_max_age_hours) and never give
    full current-fire corroboration. Configurable via
    CONFIRMATION_FRESHNESS_HOURS.
    """
    raw = (os.getenv("CONFIRMATION_FRESHNESS_HOURS") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return 6.0


def get_confirmation_satellite_max_age_hours() -> float:
    """Ceiling age (hours) after which a hotspot is no longer relevant at all.

    Hotspots older than this are recorded in the evidence trail but are
    excluded from the corroboration logic entirely. Configurable via
    CONFIRMATION_SATELLITE_MAX_AGE_HOURS.
    """
    raw = (os.getenv("CONFIRMATION_SATELLITE_MAX_AGE_HOURS") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return 48.0


def ethereum_dry_run_enabled() -> bool:
    """Fail-safe Ethereum broadcast gate (Step 14.8.2).

    Production safety rule: broadcasting is OFF unless the environment
    explicitly enables it. Only the literal value `0` switches dry-run off
    (i.e. permits real transaction broadcasting). Missing, empty, or any
    other value — including `1`, `true`, `yes`, garbage — means DRY-RUN ON
    and the application must NEVER sign or broadcast a transaction.

    Returns:
        True  → dry-run ON (default; no broadcast, ever)
        False → live broadcasting explicitly enabled (ETHEREUM_DRY_RUN=0)
    """
    raw = (os.getenv("ETHEREUM_DRY_RUN") or "").strip()
    return raw != "0"


def ethereum_broadcast_enabled() -> bool:
    """True only when real Ethereum broadcasting is explicitly enabled."""
    if not ethereum_dry_run_enabled():
        return True
    return False


# ---------------------------------------------------------------------------
# SMS alerting (Phase 6 — targeted SMS safety alerts).
#
# Safety-first defaults: SMS is DISABLED unless SMS_ENABLED=true, and even when
# enabled it runs in DRY-RUN unless SMS_DRY_RUN=false. No SMS is ever sent
# accidentally. All provider credentials come ONLY from environment variables;
# nothing is hardcoded and nothing is committed.
# ---------------------------------------------------------------------------

DEFAULT_SMS_PROVIDER = "dryrun"
DEFAULT_SMS_DRY_RUN = True
DEFAULT_SMS_ENABLED = False
# Max recipients per POST /sms/notify call (endpoint rate limit); high enough
# for a hackathon registry, low enough to bound blast radius.
DEFAULT_SMS_MAX_RECIPIENTS = 200


def sms_enabled() -> bool:
    """True only when SMS is explicitly enabled (SMS_ENABLED=true)."""
    return (os.getenv("SMS_ENABLED") or "").strip().lower() == "true"


def sms_dry_run() -> bool:
    """True (default) when SMS should be simulated, not actually delivered.

    The fail-safe rule mirrors Ethereum dry-run: only the literal value
    `false` (case-insensitive) turns dry-run OFF and permits real delivery.
    """
    raw = (os.getenv("SMS_DRY_RUN") or "").strip().lower()
    return raw != "false"


def sms_provider() -> str:
    """SMS provider name; defaults to the built-in 'dryrun' provider."""
    return (os.getenv("SMS_PROVIDER") or "").strip() or DEFAULT_SMS_PROVIDER


def sms_api_key() -> Optional[str]:
    """SMS provider API key from the environment, or None if unset.

    Read lazily and never logged or cached beyond the call. Never expose it
    outside the backend process.
    """
    key = os.getenv("SMS_PROVIDER_API_KEY")
    return key.strip() if key and key.strip() else None


def sms_sender() -> Optional[str]:
    """SMS sender/reply ID from the environment, or None if unset."""
    value = (os.getenv("SMS_PROVIDER_SENDER") or "").strip()
    return value or None


def sms_base_url() -> Optional[str]:
    """Optional custom SMS provider endpoint URL (defaults to provider default)."""
    value = (os.getenv("SMS_PROVIDER_BASE_URL") or "").strip()
    return value or None


def sms_max_recipients() -> int:
    """Per-request ceiling on the number of recipients processed once."""
    raw = (os.getenv("SMS_MAX_RECIPIENTS") or "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return DEFAULT_SMS_MAX_RECIPIENTS


# ---------------------------------------------------------------------------
# Responder dispatch (Phase 7 — responder notification / dispatch workflow).
#
# Safety-first defaults mirror SMS: the workflow RUNS in DRY-RUN unless
# DISPATCH_DRY_RUN=false, and it NEVER creates a real resource assignment
# unless DISPATCH_AUTO_ASSIGN=true AND the incident is CONFIRMED AND a human
# explicitly requests auto_assign. There is deliberately NO real responder
# provider in this phase — only the built-in dry-run provider — so no request
# path can ever contact an emergency dispatch channel.
# ---------------------------------------------------------------------------

DEFAULT_DISPATCH_DRY_RUN = True
DEFAULT_DISPATCH_AUTO_ASSIGN = False
# How many ranked candidate resources are surfaced per dispatch request.
DEFAULT_DISPATCH_MAX_CANDIDATES = 5


def dispatch_dry_run() -> bool:
    """True (default) when dispatch actions are simulated, never executed.

    Mirrors the Ethereum/SMS fail-safe: only the literal value `false`
    (case-insensitive) turns dry-run OFF.
    """
    raw = (os.getenv("DISPATCH_DRY_RUN") or "").strip().lower()
    return raw != "false"


def dispatch_auto_assign_enabled() -> bool:
    """True only when real resource assignment is explicitly enabled.

    Even with this enabled, the service additionally requires a CONFIRMED
    verdict and an explicit `autoAssign=true` in the request before an
    assignment record is created.
    """
    return (os.getenv("DISPATCH_AUTO_ASSIGN") or "").strip().lower() == "true"


def dispatch_max_candidates() -> int:
    """Per-request ceiling on the number of ranked candidates returned."""
    raw = (os.getenv("DISPATCH_MAX_CANDIDATES") or "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return DEFAULT_DISPATCH_MAX_CANDIDATES


# ---------------------------------------------------------------------------
# Road risk / closure recommendation (Phase 8).
#
# Decision-support only: this phase recommends whether a forest road is worth
# monitoring or a temporary closure. It NEVER claims an official closure order
# and it never fabricates road data. Roads are as provided in the request (or
# via an explicitly-referenced data provider); with no roads present the
# service honestly reports NO_ROAD_DATA. Buffer = distance band (km) around
# the predicted danger-zone polygon where roads are classified MONITOR.
# ---------------------------------------------------------------------------

DEFAULT_ROAD_RISK_BUFFER_KM = 1.0
DEFAULT_ROAD_RISK_MAX_ROADS = 200


def road_risk_buffer_km() -> float:
    """Distance band (km) around the danger polygon for MONITOR status."""
    raw = (os.getenv("ROAD_RISK_BUFFER_KM") or "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return DEFAULT_ROAD_RISK_BUFFER_KM


def road_risk_max_roads() -> int:
    """Per-request ceiling on the number of roads evaluated once."""
    raw = (os.getenv("ROAD_RISK_MAX_ROADS") or "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value > 0:
            return value
    return DEFAULT_ROAD_RISK_MAX_ROADS
