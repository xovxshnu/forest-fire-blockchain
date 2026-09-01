"""Shared geographic utilities (Step 14.5).

Extracted from FireCorrelationService so distance and coordinate validation
are defined once and reused by the correlation engine and the emergency
response resource intelligence engine. Behavior is identical to the original
implementation (mean Earth radius 6371.0088 km).
"""
import math

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometres between two coordinate points."""
    r = EARTH_RADIUS_KM
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    )
    return 2 * r * math.asin(math.sqrt(a))


def validate_coordinates(latitude: float, longitude: float) -> None:
    """Raise ValueError when a coordinate point is outside valid ranges."""
    if not -90.0 <= latitude <= 90.0:
        raise ValueError(f"latitude out of range: {latitude}")
    if not -180.0 <= longitude <= 180.0:
        raise ValueError(f"longitude out of range: {longitude}")