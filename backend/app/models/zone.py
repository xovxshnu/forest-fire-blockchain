from datetime import datetime
from typing import List, Optional
from app.models.base import CamelModel

class Factor(CamelModel):
    label: str
    value: float

class Zone(CamelModel):
    id: str
    name: str
    lat: float
    lng: float
    # Live risk + weather data. These are None for verified real forests
    # that do not have telemetered sensors yet — the UI renders them as
    # "Not Available" instead of fabricating values.
    risk_score: Optional[float] = None
    level: Optional[str] = None
    temperature: Optional[float] = None
    humidity: Optional[float] = None
    wind_speed: Optional[float] = None
    rainfall: Optional[float] = None
    vegetation: Optional[str] = None
    trend: Optional[List[float]] = None
    factors: Optional[List[Factor]] = None
    prevention_priority: Optional[str] = None
    recommended: Optional[List[str]] = None
    # Fields for forest monitoring
    monitoring_enabled: bool = False
    state: Optional[str] = None
    district: Optional[str] = None
    last_scanned_at: Optional[datetime] = None
    # Geographic intelligence fields (verified real-forest data)
    is_real_forest: bool = False
    forest_id: Optional[str] = None
    normalized_name: Optional[str] = None
    protected_area_type: Optional[str] = None
    geo_coordinate_type: Optional[str] = None
    boundary: Optional[dict] = None
    boundary_source: Optional[str] = None
    area_hectares: Optional[float] = None
    established: Optional[int] = None
    source: Optional[str] = None
    source_url: Optional[str] = None
    source_updated_at: Optional[str] = None