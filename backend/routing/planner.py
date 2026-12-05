
"""Trip planning: checkpoints, ETAs, risk per checkpoint, route ranking."""

import math
from bisect import bisect_left
from datetime import datetime, timedelta, timezone

from . import risk, services
from .geo import haversine_mi
from .services import ValidationError

TRUCK_SPEED_FACTOR = 1.15
FORECAST_HOURS = 48
ALLOWED_INTERVALS = (10, 25, 50)

CRITERIA = [
    ("no_travel_miles", "No Travel miles", "mi", 1),
    ("severe_miles", "Severe miles", "mi", 1),
    ("high_miles", "High-risk miles", "mi", 1),
    ("avg_risk", "average risk", "", 2),
    ("duration_h", "travel time", "h", 2),
]


def sample_checkpoints(coords, interval_mi):
    """Generate checkpoints and their represented segment distances."""

    cum = [0.0]

    for p, q in zip(coords, coords[1:]):
        cum.append(cum[-1] + haversine_mi(p, q))

    total = cum[-1]

    if total <= 0:
        raise ValidationError("Origin and destination are the same place.")

    miles = [
        i * interval_mi
        for i in range(int(total // interval_mi) + 1)
    ]

    if total - miles[-1] > 1e-6:
        miles.append(total)
    else:
        miles[-1] = total

    points = []

    for m in miles:
        i = min(max(bisect_left(cum, m), 1), len(cum) - 1)
        span = cum[i] - cum[i - 1]
        t = 0 if span == 0 else (m - cum[i - 1]) / span

        lon = coords[i - 1][0] + t * (
            coords[i][0] - coords[i - 1][0]
        )
        lat = coords[i - 1][1] + t * (
            coords[i][1] - coords[i - 1][1]
        )

        points.append({
            "mile": m,
            "lat": lat,
            "lon": lon,
        })

    bounds = [0.0] + [
        (a["mile"] + b["mile"]) / 2
        for a, b in zip(points, points[1:])
    ] + [total]

    for point, low, high in zip(points, bounds, bounds[1:]):
        point["segment_miles"] = high - low

    return points, total


def hour_index(series, ts):
    idx = round((ts - series["start"]) / 3600)
    return min(max(idx, 0), len(series["wind"]) - 1)


def risk_at(series, idx, load_lb):
    return risk.assess(
        series["wind"][idx],
        series["rain"][idx],
        series["snow"][idx],
        load_lb,
    )


def summarise(checkpoints, duration_h):
    """Mile-weighted route statistics used for ranking."""

    total = sum(
        checkpoint["segment_miles"]
        for checkpoint in checkpoints
    ) or 1

    def by_level(level):
        return sum(
            checkpoint["segment_miles"]
            for checkpoint in checkpoints
            if checkpoint["risk"]["level"] == level
        )

    return {
        "no_travel_miles": by_level(risk.NO_TRAVEL),
        "severe_miles": by_level(risk.SEVERE),
        "high_miles": by_level(risk.HIGH),
        "avg_risk": sum(
            checkpoint["risk"]["level"]
            * checkpoint["segment_miles"]
            for checkpoint in checkpoints
        ) / total,
        "max_level": max(
            checkpoint["risk"]["level"]
            for checkpoint in checkpoints
        ),
        "duration_h": duration_h,
    }


def sort_key(summary):
    return tuple(
        round(summary[key], digits)
        for key, _, _, digits in CRITERIA
    )


def explain(best, other):
    """Explain which criterion made the best route win."""

    for key, label, unit, digits in CRITERIA:
        a = round(best[key], digits)
        b = round(other[key], digits)

        if a != b:
            suffix = f" {unit}" if unit else ""
            return (
                f"Lower {label}",
                f"{a}{suffix} vs {b}{suffix} on the next best route.",
            )

    return (
        "Equivalent routes",
        "All criteria are tied, so the first route was kept.",
    )


def simplify(coords, max_points=500):
    step = max(1, math.ceil(len(coords) / max_points))
    kept = coords[::step]

    if kept[-1] != coords[-1]:
        kept.append(coords[-1])

    return [[lat, lon] for lon, lat in kept]


def plan_trip(
    origin,
    destination,
    departure,
    load_lb,
    interval_mi,
    now=None,
    geocoder=services.geocode,
    router=services.fetch_routes,
    weather=services.fetch_weather,
):
    now = now or datetime.now(timezone.utc)

    if interval_mi not in ALLOWED_INTERVALS:
        raise ValidationError(
            "Checkpoint interval must be 10, 25 or 50 miles."
        )

    if not 0 <= load_lb <= 150000:
        raise ValidationError(
            "Load weight must be between 0 and 150,000 lb."
        )

    if not now - timedelta(hours=24) <= departure <= now + timedelta(days=3):
        raise ValidationError(
            "Departure must be within the next 3 days (WeatherAPI free plan forecast range)."
    )

    # Geocode origin and destination.
    o = geocoder(origin)
    d = geocoder(destination)

    # Get available driving routes.
    raw_routes = router(o, d)

    if not raw_routes:
        raise ValidationError(
            "No drivable route was found between these places."
        )

    dep_ts = departure.timestamp()

    # Prepare checkpoints for every route first.
    prepared_routes = []
    all_weather_points = []

    for raw in raw_routes:
        points, total_mi = sample_checkpoints(
            raw["coords"],
            interval_mi,
        )

        duration_h = (
            raw["duration_s"] / 3600 * TRUCK_SPEED_FACTOR
        )

        start_index = len(all_weather_points)

        all_weather_points.extend(
            (point["lat"], point["lon"])
            for point in points
        )

        prepared_routes.append({
            "raw": raw,
            "points": points,
            "total_mi": total_mi,
            "duration_h": duration_h,
            "weather_start": start_index,
            "weather_end": len(all_weather_points),
        })

    # IMPORTANT:
    # Fetch weather once for all routes instead of once per route.
    all_weather = weather(all_weather_points)

    if len(all_weather) != len(all_weather_points):
        raise services.UpstreamError(
            "Weather service returned incomplete checkpoint data."
        )

    routes = []

    for n, prepared in enumerate(prepared_routes):

        raw = prepared["raw"]
        points = prepared["points"]
        total_mi = prepared["total_mi"]
        duration_h = prepared["duration_h"]

        # Assign the corresponding weather results to this route.
        route_weather = all_weather[
            prepared["weather_start"]:prepared["weather_end"]
        ]

        checkpoints = []

        for i, (point, series) in enumerate(
            zip(points, route_weather)
        ):
            eta_ts = (
                dep_ts
                + point["mile"] / total_mi
                * duration_h * 3600
            )

            idx = hour_index(series, eta_ts)
            base = hour_index(series, dep_ts)

            forecast = [
                risk_at(
                    series,
                    min(base + hour, len(series["wind"]) - 1),
                    load_lb,
                )["level"]
                for hour in range(FORECAST_HOURS + 1)
            ]

            checkpoints.append({
                "index": i,
                "mile": round(point["mile"], 1),
                "lat": point["lat"],
                "lon": point["lon"],
                "segment_miles": point["segment_miles"],
                "eta": datetime.fromtimestamp(
                    eta_ts,
                    timezone.utc,
                ).isoformat(),
                "weather": {
                    "wind_mph": round(series["wind"][idx], 1),
                    "rain_in_hr": round(series["rain"][idx], 2),
                    "snow_in_hr": round(series["snow"][idx], 2),
                    "temp_f": round(series["temp"][idx]),
                },
                "risk": risk_at(series, idx, load_lb),
                "forecast": forecast,
            })

        summary = summarise(checkpoints, duration_h)

        routes.append({
            "id": f"route-{n + 1}",
            "name": f"Route {'ABC'[n] if n < 3 else n + 1}",
            "distance_mi": round(total_mi, 1),
            "duration_h": round(duration_h, 2),
            "geometry": simplify(raw["coords"]),
            "checkpoints": checkpoints,
            "summary": summary,
        })

    # Rank routes according to assignment criteria.
    ranked = sorted(
        routes,
        key=lambda route: sort_key(route["summary"]),
    )

    notes = []

    if len(ranked) < 3:
        notes.append(
            f"The routing service returned only {len(ranked)} "
            "route(s) for this trip."
        )

    for rank, route in enumerate(ranked, 1):
        route["rank"] = rank
        route["recommended"] = rank == 1

    best = ranked[0]

    if len(ranked) > 1:
        headline, detail = explain(
            best["summary"],
            ranked[1]["summary"],
        )
    else:
        headline = "Only route available"
        detail = "No alternatives to compare."

    if best["summary"]["no_travel_miles"] > 0:
        notes.append(
            "Every route has No Travel conditions. "
            "Consider delaying departure."
        )

    return {
        "origin": o,
        "destination": d,
        "departure": departure.isoformat(),
        "interval_mi": interval_mi,
        "load_lb": load_lb,
        "forecast_hours": FORECAST_HOURS,
        "routes": routes,
        "recommended_id": best["id"],
        "recommendation": {
            "headline": headline,
            "detail": detail,
        },
        "notes": notes,
    }
