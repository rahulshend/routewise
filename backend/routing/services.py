"""Thin wrappers around the third-party APIs (geocoding, routing, weather)."""
import math
from functools import lru_cache

import requests

from .geo import haversine_mi

NOMINATIM = "https://nominatim.openstreetmap.org/search"
OSRM = "https://router.project-osrm.org/route/v1/driving"
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
HEADERS = {"User-Agent": "RouteWise/1.0 (weather-aware truck routing demo)"}
TIMEOUT = 20
# Gusts are what actually push a high-sided truck around, so they are used as "wind".
WIND_FIELD = "wind_gusts_10m"
M_TO_MI = 0.000621371


class ValidationError(Exception):
    """The request itself is wrong (400)."""


class UpstreamError(Exception):
    """A third-party API failed (502)."""


def _get(url, params, label):
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise UpstreamError(f"{label} is unavailable right now. Please try again.") from exc


@lru_cache(maxsize=256)
def geocode(query):
    data = _get(NOMINATIM, {"q": query, "format": "json", "limit": 1}, "Geocoding service")
    if not data:
        raise ValidationError(f'Could not find a place called "{query}".')
    return {"name": data[0]["display_name"], "lat": float(data[0]["lat"]), "lon": float(data[0]["lon"])}


def _osrm(points, alternatives):
    """Ask OSRM for routes through [(lon, lat), ...]. Returns [] if none found."""
    path = ";".join(f"{lon},{lat}" for lon, lat in points)
    data = _get(
        f"{OSRM}/{path}",
        {"alternatives": alternatives, "overview": "full", "geometries": "geojson", "steps": "false"},
        "Routing service",
    )
    if data.get("code") != "Ok":
        return []
    return [
        {"coords": r["geometry"]["coordinates"], "distance_mi": r["distance"] * M_TO_MI, "duration_s": r["duration"]}
        for r in data.get("routes", [])
    ]


def similar(a, b, tolerance_mi=3.0, share=0.8):
    """True when route `a` mostly runs along route `b` (so it is not a real alternative)."""
    sample = lambda c, n: c[:: max(1, len(c) // n)]
    a_pts, b_pts = sample(a, 25), sample(b, 400)
    close = sum(1 for p in a_pts if min(haversine_mi(p, q) for q in b_pts) <= tolerance_mi)
    return close / len(a_pts) >= share


def via_candidates(origin, destination):
    """Detour points left and right of the straight line, used to force different roads."""
    lat_mid = (origin["lat"] + destination["lat"]) / 2
    mid = ((origin["lon"] + destination["lon"]) / 2, lat_mid)
    dx = (destination["lon"] - origin["lon"]) * 69.0 * math.cos(math.radians(lat_mid))  # miles east
    dy = (destination["lat"] - origin["lat"]) * 69.0                                      # miles north
    length = math.hypot(dx, dy) or 1.0
    px, py = -dy / length, dx / length  # unit vector pointing to the left of travel
    points = []
    for fraction in (0.15, 0.30):
        for side in (1, -1):
            miles = length * fraction * side
            lon = mid[0] + px * miles / (69.0 * math.cos(math.radians(lat_mid)))
            lat = mid[1] + py * miles / 69.0
            points.append((lon, lat))
    return points


def fetch_routes(origin, destination):
    """Up to 3 different driving routes: [{coords: [[lon, lat], ...], distance_mi, duration_s}].

    OSRM often returns a single route. When it does, extra routes are found by routing
    through detour points on either side of the trip and keeping only the ones that are
    really different from the routes already found.
    """
    ends = [(origin["lon"], origin["lat"]), (destination["lon"], destination["lat"])]
    routes = _osrm(ends, 3)[:3]
    if not routes:
        raise ValidationError("No drivable route was found between these places.")

    for via in via_candidates(origin, destination):
        if len(routes) >= 3:
            break
        try:
            found = _osrm([ends[0], via, ends[1]], "false")
        except UpstreamError:
            continue
        if not found:
            continue
        cand = found[0]
        if cand["distance_mi"] > routes[0]["distance_mi"] * 1.6:  # absurd detour
            continue
        if any(similar(cand["coords"], r["coords"]) for r in routes):
            continue
        routes.append(cand)
    return routes


def fetch_weather(points):
    """Hourly weather for each (lat, lon): {start, wind, rain, snow, temp} (1 h steps)."""
    out = []
    for i in range(0, len(points), 50):
        chunk = points[i : i + 50]
        data = _get(
            OPEN_METEO,
            {
                "latitude": ",".join(f"{lat:.4f}" for lat, _ in chunk),
                "longitude": ",".join(f"{lon:.4f}" for _, lon in chunk),
                "hourly": f"rain,showers,snowfall,{WIND_FIELD},temperature_2m",
                "wind_speed_unit": "mph",
                "temperature_unit": "fahrenheit",
                "precipitation_unit": "inch",
                "timeformat": "unixtime",
                "timezone": "GMT",
                "past_days": 1,
                "forecast_days": 11,
            },
            "Weather service",
        )
        if isinstance(data, dict) and data.get("error"):
            raise UpstreamError("Weather service rejected the request. Please try again.")
        for loc in data if isinstance(data, list) else [data]:
            h = loc["hourly"]
            out.append(
                {
                    "start": h["time"][0],
                    "wind": [v or 0 for v in h[WIND_FIELD]],
                    "rain": [(a or 0) + (b or 0) for a, b in zip(h["rain"], h["showers"])],
                    "snow": [v or 0 for v in h["snowfall"]],
                    "temp": [v if v is not None else 0 for v in h["temperature_2m"]],
                }
            )
    return out