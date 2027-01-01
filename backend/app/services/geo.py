"""Shared geographic utilities (Step 14.5).

Extracted from FireCorrelationService so distance and coordinate validation
are defined once and reused by the correlation engine and the emergency
response resource intelligence engine. Behavior is identical to the original
implementation (mean Earth radius 6371.0088 km).
"""
import math
from typing import List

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


def validate_bbox(
    west: float, south: float, east: float, north: float
) -> None:
    """Validate a FIRMS-style bounding box (west,south,east,north).

    Raises ValueError when any coordinate is out of range or the box is
    inverted (west >= east or south >= north). Longitude is the first axis,
    matching the FIRMS area API and the project's persisted GeoJSON order.
    """
    lats = (south, north)
    lngs = (west, east)
    for latitude in lats:
        if not -90.0 <= latitude <= 90.0:
            raise ValueError(f"latitude out of range: {latitude}")
    for longitude in lngs:
        if not -180.0 <= longitude <= 180.0:
            raise ValueError(f"longitude out of range: {longitude}")
    if not west < east:
        raise ValueError(f"west must be less than east: west={west}, east={east}")
    if not south < north:
        raise ValueError(f"south must be less than north: south={south}, north={north}")


# ---------------------------------------------------------------------------
# Line-segment geometry (Phase 8 — road risk / closure recommendation).
#
# Positions are consistently [longitude, latitude] degree pairs (the same
# convention as GeoJSON rings throughout the project). Segment intersection is
# a proper orientation-based test; distances use haversine between the queried
# point and the nearest point on the segment (found on a local
# equirectangular-projected plane). These are decision-support estimates, not
# geodesically-exact measurements — documented so callers never over-claim.
# ---------------------------------------------------------------------------

SEGMENT_EPSILON = 1e-12
ON_SEGMENT_EPSILON = 1e-9


def point_to_segment_nearest(
    lng: float, lat: float, a: List[float], b: List[float]
) -> tuple:
    """Closest point on closed segment a->b to (lng, lat).

    The segment is projected onto a local plane (longitude scaled by
    cos(latitude) to equalise degrees) and the perpendicular foot is clamped
    to the segment.
    """
    cos_lat = math.cos(math.radians(lat)) or 1.0
    x, y = lng * cos_lat, lat
    x1, y1 = a[0] * cos_lat, a[1]
    x2, y2 = b[0] * cos_lat, b[1]
    dx, dy = x2 - x1, y2 - y1
    length2 = dx * dx + dy * dy
    if length2 == 0.0:
        nearest_x, nearest_y = x1, y1
    else:
        t = ((x - x1) * dx + (y - y1) * dy) / length2
        t = max(0.0, min(1.0, t))
        nearest_x, nearest_y = x1 + t * dx, y1 + t * dy
    return nearest_x / cos_lat, nearest_y


def point_segment_distance_km(
    lng: float, lat: float, a: List[float], b: List[float]
) -> float:
    """Great-circle distance (km) from (lng, lat) to the closed segment a->b."""
    nearest_lng, nearest_lat = point_to_segment_nearest(lng, lat, a, b)
    return haversine_km(lat, lng, nearest_lat, nearest_lng)


def _orientation(p: List[float], q: List[float], r: List[float]) -> int:
    """Orientation of ordered triplet (p, q, r): 0 colinear, 1 ccw, 2 cw."""
    value = (q[1] - p[1]) * (r[0] - q[0]) - (q[0] - p[0]) * (r[1] - q[1])
    if abs(value) < SEGMENT_EPSILON:
        return 0
    return 1 if value > 0 else 2


def _on_segment(p: List[float], q: List[float], r: List[float]) -> bool:
    """True when r lies on the closed segment p..q (colinear case)."""
    return (
        min(p[0], q[0]) - ON_SEGMENT_EPSILON <= r[0] <= max(p[0], q[0]) + ON_SEGMENT_EPSILON
        and min(p[1], q[1]) - ON_SEGMENT_EPSILON <= r[1] <= max(p[1], q[1]) + ON_SEGMENT_EPSILON
    )


def segments_intersect(
    a: List[float], b: List[float], c: List[float], d: List[float]
) -> bool:
    """True when segments a->b and c->d intersect or touch.

    Standard orientation test (proper geometric intersection, not a
    center-point approximation). Touching endpoints count as intersecting.
    """
    o1 = _orientation(a, b, c)
    o2 = _orientation(a, b, d)
    o3 = _orientation(c, d, a)
    o4 = _orientation(c, d, b)
    if o1 != o2 and o3 != o4:
        return True
    if o1 == 0 and _on_segment(a, b, c):
        return True
    if o2 == 0 and _on_segment(a, b, d):
        return True
    if o3 == 0 and _on_segment(c, d, a):
        return True
    if o4 == 0 and _on_segment(c, d, b):
        return True
    return False


def line_distance_km(
    a: List[float], b: List[float], c: List[float], d: List[float]
) -> float:
    """Minimum distance (km) between two closed segments; 0.0 when they touch."""
    if segments_intersect(a, b, c, d):
        return 0.0
    return min(
        point_segment_distance_km(a[0], a[1], c, d),
        point_segment_distance_km(b[0], b[1], c, d),
        point_segment_distance_km(c[0], c[1], a, b),
        point_segment_distance_km(d[0], d[1], a, b),
    )