"""NASA FIRMS satellite fire detection.

Project model convention: snake_case Python attributes, camelCase API
representation (CamelModel). API representation:

    fireId, latitude, longitude, detectedAt, confidence, brightness,
    satellite, instrument, source, sourceId, createdAt

FIRMS-specific metadata fields are all optional so no uncontrolled schema is
introduced and uncertain FIRMS fields never block ingestion.
"""
from datetime import datetime
from typing import Optional

from app.models.base import CamelModel


class FireDetection(CamelModel):
    fire_id: str
    latitude: float
    longitude: float
    detected_at: datetime
    created_at: datetime

    # FIRMS detection attributes — optional where an attribute may be absent
    # for a given sensor/product.
    confidence: Optional[str] = None
    brightness: Optional[float] = None
    satellite: Optional[str] = None
    instrument: Optional[str] = None
    source: str = "NASA FIRMS"
    source_id: Optional[str] = None

    # Geographic point for 2dsphere queries (prepared for /fires/nearby).
    # Coordinates follow GeoJSON order: [longitude, latitude].
    location: Optional[dict] = None

    # Additional FIRMS metadata kept optional (attribute table per product).
    frp: Optional[float] = None
    daynight: Optional[str] = None
    version: Optional[str] = None
    scan: Optional[float] = None
    track: Optional[float] = None