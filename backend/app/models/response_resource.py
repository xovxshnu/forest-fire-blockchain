"""Emergency response resource — a located, provenance-carrying record.

Step 14.5. A resource is a real-world emergency response unit whose
coordinates, source and (where known) availability are stored from verified
records. The intelligence system never invents resources, coordinates or
availability: `verified=False` and `is_test=False` defaults mean a record is
never treated as a real response asset unless it was explicitly checked and
seeded from a cited official source.

    satellite observation → FireDetection (NASA FIRMS)
    forest risk          → FireIncident.forestRiskLevel/Score (AI)
    resource             → ResponseResource (verified registry record)

Deliberately absent: response-time estimates. Distance (km) is the only
operationally-derived figure; anything else would be fabricated.
"""
from datetime import datetime
from typing import Optional

from pydantic import Field

from app.models.base import CamelModel

VALID_RESOURCE_TYPES = ("FIRE_STATION", "FOREST_OFFICE", "POLICE_STATION")


class ResponseResource(CamelModel):
    resource_id: str
    name: str
    resource_type: str
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)

    # Geographic context (matches zone conventions, free-form text).
    state: Optional[str] = None
    district: Optional[str] = None

    # Provenance — the source of this record must always be preserved.
    source: Optional[str] = None
    source_url: Optional[str] = None
    source_updated_at: Optional[str] = None

    # Real-vs-test distinction. A resource only participates in real
    # response awareness when verified and not a test/mock record.
    verified: bool = False
    is_test: bool = False

    # Availability is never asserted without data: None (default) means the
    # system does not know. Declared False excludes the resource from ranking.
    available: Optional[bool] = None

    # Contact details ONLY when carried by a verified official record.
    # Never generated or guessed.
    contact: Optional[str] = None

    # Geographic point for potential 2dsphere queries (GeoJSON: [lng, lat]).
    location: Optional[dict] = None

    created_at: datetime
    updated_at: datetime