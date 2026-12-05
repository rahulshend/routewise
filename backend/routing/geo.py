"""Small geometry helpers shared by the planner and the routing service."""
import math

EARTH_RADIUS_MI = 3958.8


def haversine_mi(a, b):
    """Distance in miles between two [lon, lat] points."""
    lat1, lat2 = math.radians(a[1]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, math.radians(b[0] - a[0])
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(math.sqrt(h))