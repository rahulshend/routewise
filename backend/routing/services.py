
"""Thin wrappers around third-party APIs (geocoding, routing, weather)."""

import copy
import math
import threading
import time
from functools import lru_cache

import requests

from .geo import haversine_mi


# Third-party API endpoints
NOMINATIM = "https://nominatim.openstreetmap.org/search"
PHOTON = "https://photon.komoot.io/api/"
OSRM = "https://router.project-osrm.org/route/v1/driving"
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"

HEADERS = {
    "User-Agent": "RouteWise/1.0 (https://github.com/rahulshend/routewise)",
    "Accept": "application/json",
}

TIMEOUT = 20

# Gusts are used as the wind-risk value for trucks.
WIND_FIELD = "wind_gusts_10m"

M_TO_MI = 0.000621371

# Reuse successful weather responses for 15 minutes per backend instance.
WEATHER_CACHE_TTL = 900
_WEATHER_CACHE = {}
_WEATHER_CACHE_LOCK = threading.Lock()


class ValidationError(Exception):
    """The request itself is wrong (400)."""


class UpstreamError(Exception):
    """A third-party API failed (502)."""


def _get(url, params, label):
    """Make a GET request and return JSON with useful server-side logging."""

    try:
        response = requests.get(
            url,
            params=params,
            headers=HEADERS,
            timeout=TIMEOUT,
        )

        response.raise_for_status()
        return response.json()

    except (requests.RequestException, ValueError) as exc:
        status_code = getattr(
            getattr(exc, "response", None),
            "status_code",
            None,
        )

        print(
            f"[{label}] API ERROR | "
            f"Status: {status_code} | "
            f"Error: {type(exc).__name__}: {exc}",
            flush=True,
        )

        raise UpstreamError(
            f"{label} is unavailable right now. Please try again."
        ) from exc


def _geocode_nominatim(query):
    """Try OpenStreetMap Nominatim geocoding."""

    data = _get(
        NOMINATIM,
        {
            "q": query,
            "format": "jsonv2",
            "limit": 1,
        },
        "Nominatim geocoding",
    )

    if not data:
        return None

    result = data[0]

    return {
        "name": result.get("display_name", query),
        "lat": float(result["lat"]),
        "lon": float(result["lon"]),
    }


def _geocode_photon(query):
    """Fallback geocoding using Photon."""

    data = _get(
        PHOTON,
        {
            "q": query,
            "limit": 1,
        },
        "Photon geocoding",
    )

    features = data.get("features", [])

    if not features:
        return None

    feature = features[0]
    coordinates = feature.get("geometry", {}).get("coordinates", [])
    properties = feature.get("properties", {})

    if len(coordinates) < 2:
        return None

    lon, lat = coordinates[0], coordinates[1]

    # Build a readable location name from available address fields.
    name_parts = []

    for key in (
        "name",
        "street",
        "city",
        "county",
        "state",
        "postcode",
        "country",
    ):
        value = properties.get(key)

        if value and value not in name_parts:
            name_parts.append(value)

    display_name = ", ".join(name_parts) if name_parts else query

    return {
        "name": display_name,
        "lat": float(lat),
        "lon": float(lon),
    }


@lru_cache(maxsize=256)
def geocode(query):
    """
    Convert a location name into latitude and longitude.

    First tries Nominatim. If it fails or returns no result,
    tries Photon as a fallback.
    """

    if not query or not query.strip():
        raise ValidationError("Please enter a valid location.")

    query = query.strip()
    errors = []

    # First provider: Nominatim
    try:
        result = _geocode_nominatim(query)

        if result:
            print(
                f"[Geocoding] Nominatim success: {query}",
                flush=True,
            )
            return result

    except UpstreamError as exc:
        errors.append(str(exc))

    # Second provider: Photon fallback
    try:
        result = _geocode_photon(query)

        if result:
            print(
                f"[Geocoding] Photon fallback success: {query}",
                flush=True,
            )
            return result

    except UpstreamError as exc:
        errors.append(str(exc))

    # Both providers returned no result.
    if not errors:
        raise ValidationError(
            f'Could not find a place called "{query}". '
            "Please check the spelling."
        )

    # Both providers failed.
    print(
        f"[Geocoding] All providers failed for '{query}': {errors}",
        flush=True,
    )

    raise UpstreamError(
        "Geocoding providers are temporarily unavailable. "
        "Please try again later."
    )


def _osrm(points, alternatives):
    """
    Ask OSRM for routes through [(lon, lat), ...].
    Returns an empty list if no route is found.
    """

    path = ";".join(
        f"{lon},{lat}" for lon, lat in points
    )

    data = _get(
        f"{OSRM}/{path}",
        {
            "alternatives": alternatives,
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
        },
        "Routing service",
    )

    if data.get("code") != "Ok":
        return []

    return [
        {
            "coords": route["geometry"]["coordinates"],
            "distance_mi": route["distance"] * M_TO_MI,
            "duration_s": route["duration"],
        }
        for route in data.get("routes", [])
    ]


def similar(a, b, tolerance_mi=3.0, share=0.8):
    """
    True when route a mostly runs along route b.
    Used to avoid duplicate alternatives.
    """

    sample = lambda coords, n: coords[::max(1, len(coords) // n)]

    a_pts = sample(a, 25)
    b_pts = sample(b, 400)

    if not a_pts or not b_pts:
        return False

    close = sum(
        1
        for point in a_pts
        if min(
            haversine_mi(point, other)
            for other in b_pts
        ) <= tolerance_mi
    )

    return close / len(a_pts) >= share


def via_candidates(origin, destination):
    """
    Generate detour points on both sides of the straight-line route.
    """

    lat_mid = (origin["lat"] + destination["lat"]) / 2

    mid = (
        (origin["lon"] + destination["lon"]) / 2,
        lat_mid,
    )

    dx = (
        (destination["lon"] - origin["lon"])
        * 69.0
        * math.cos(math.radians(lat_mid))
    )

    dy = (
        (destination["lat"] - origin["lat"])
        * 69.0
    )

    length = math.hypot(dx, dy) or 1.0

    px = -dy / length
    py = dx / length

    points = []

    for fraction in (0.15, 0.30):
        for side in (1, -1):
            miles = length * fraction * side

            lon = (
                mid[0]
                + px * miles
                / (69.0 * math.cos(math.radians(lat_mid)))
            )

            lat = mid[1] + py * miles / 69.0

            points.append((lon, lat))

    return points


def fetch_routes(origin, destination):
    """
    Get up to 3 different driving routes.

    OSRM may return fewer than 3 alternatives.
    Additional routes are attempted using detour points.
    """

    ends = [
        (origin["lon"], origin["lat"]),
        (destination["lon"], destination["lat"]),
    ]

    routes = _osrm(ends, 3)[:3]

    if not routes:
        raise ValidationError(
            "No drivable route was found between these places."
        )

    for via in via_candidates(origin, destination):

        if len(routes) >= 3:
            break

        try:
            found = _osrm(
                [ends[0], via, ends[1]],
                "false",
            )

        except UpstreamError:
            continue

        if not found:
            continue

        candidate = found[0]

        if (
            candidate["distance_mi"]
            > routes[0]["distance_mi"] * 1.6
        ):
            continue

        if any(
            similar(candidate["coords"], route["coords"])
            for route in routes
        ):
            continue

        routes.append(candidate)

    return routes


def _fetch_weather_with_retry(params):
    """Fetch weather with limited retries for rate limits and server errors."""

    for attempt in range(3):
        try:
            response = requests.get(
                OPEN_METEO,
                params=params,
                headers=HEADERS,
                timeout=TIMEOUT,
            )

            status = response.status_code

            if status == 429 or status >= 500:
                if attempt < 2:
                    retry_after = response.headers.get("Retry-After")
                    try:
                        wait = min(float(retry_after), 10) if retry_after else (2 ** (attempt + 1))
                    except (TypeError, ValueError):
                        wait = 2 ** (attempt + 1)

                    print(
                        f"[Weather service] HTTP {status}; retrying in {wait}s",
                        flush=True,
                    )
                    time.sleep(wait)
                    continue

            response.raise_for_status()
            return response.json()

        except requests.HTTPError as exc:
            status = getattr(exc.response, "status_code", None)
            print(
                f"[Weather service] API ERROR | Status: {status} | "
                f"Error: {type(exc).__name__}: {exc}",
                flush=True,
            )
            raise UpstreamError(
                "Weather service is unavailable right now. Please try again."
            ) from exc

        except (requests.RequestException, ValueError) as exc:
            print(
                f"[Weather service] API ERROR | "
                f"Error: {type(exc).__name__}: {exc}",
                flush=True,
            )
            raise UpstreamError(
                "Weather service is unavailable right now. Please try again."
            ) from exc

    raise UpstreamError(
        "Weather service is temporarily rate limited. Please try again shortly."
    )


def fetch_weather(points):
    """
    Fetch hourly weather for each (lat, lon).

    Uses coordinate deduplication and a 15-minute in-memory cache.
    Returns:
        start, wind, rain, snow, temp
    """

    if not points:
        return []

    # Round coordinates and remove duplicates while preserving order.
    original_keys = [
        (round(lat, 4), round(lon, 4))
        for lat, lon in points
    ]
    unique_keys = list(dict.fromkeys(original_keys))
    cache_key = tuple(unique_keys)

    # Keep the lock during fetching to prevent duplicate concurrent requests.
    with _WEATHER_CACHE_LOCK:
        cached = _WEATHER_CACHE.get(cache_key)

        if cached and time.monotonic() - cached["time"] < WEATHER_CACHE_TTL:
            print("[Weather service] Cache hit", flush=True)
            weather_by_key = cached["data"]
        else:
            print(
                f"[Weather service] Cache miss; fetching {len(unique_keys)} "
                f"unique checkpoints",
                flush=True,
            )

            fetched = []

            for i in range(0, len(unique_keys), 50):
                chunk = unique_keys[i:i + 50]

                params = {
                    "latitude": ",".join(f"{lat:.4f}" for lat, _ in chunk),
                    "longitude": ",".join(f"{lon:.4f}" for _, lon in chunk),
                    "hourly": (
                        f"rain,showers,snowfall,"
                        f"{WIND_FIELD},temperature_2m"
                    ),
                    "wind_speed_unit": "mph",
                    "temperature_unit": "fahrenheit",
                    "precipitation_unit": "inch",
                    "timeformat": "unixtime",
                    "timezone": "GMT",
                    "past_days": 1,
                    "forecast_days": 11,
                }

                data = _fetch_weather_with_retry(params)

                if isinstance(data, dict) and data.get("error"):
                    print(
                        f"[Weather service] API rejected request: {data}",
                        flush=True,
                    )
                    raise UpstreamError(
                        "Weather service rejected the request. Please try again."
                    )

                locations = data if isinstance(data, list) else [data]

                if len(locations) != len(chunk):
                    raise UpstreamError(
                        "Weather service returned incomplete checkpoint data."
                    )

                for location in locations:
                    hourly = location["hourly"]

                    fetched.append({
                        "start": hourly["time"][0],
                        "wind": [
                            value or 0
                            for value in hourly[WIND_FIELD]
                        ],
                        "rain": [
                            (rain or 0) + (showers or 0)
                            for rain, showers in zip(
                                hourly["rain"],
                                hourly["showers"],
                            )
                        ],
                        "snow": [
                            value or 0
                            for value in hourly["snowfall"]
                        ],
                        "temp": [
                            value if value is not None else 0
                            for value in hourly["temperature_2m"]
                        ],
                    })

            weather_by_key = dict(zip(unique_keys, fetched))

            # Cache only complete, successful responses.
            _WEATHER_CACHE[cache_key] = {
                "time": time.monotonic(),
                "data": weather_by_key,
            }

            # Keep memory usage bounded.
            if len(_WEATHER_CACHE) > 100:
                oldest_key = min(
                    _WEATHER_CACHE,
                    key=lambda key: _WEATHER_CACHE[key]["time"],
                )
                _WEATHER_CACHE.pop(oldest_key, None)

        # Restore the original checkpoint order, including repeated coordinates.
        return [
            copy.deepcopy(weather_by_key[key])
            for key in original_keys
        ]
