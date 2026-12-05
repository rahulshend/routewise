"""Trip planning: checkpoints, ETAs, risk per checkpoint, route ranking."""
import math
from bisect import bisect_left
from datetime import datetime, timedelta, timezone

from . import risk, services
from .geo import haversine_mi
from .services import ValidationError

# EARTH_RADIUS_MI = 3958.8
TRUCK_SPEED_FACTOR = 1.15  # OSRM times are for cars; trucks are slower
FORECAST_HOURS = 48
ALLOWED_INTERVALS = (10, 25, 50)

# Ranking order from the assignment. Lower is better for every criterion.
# (key, wording for the explanation, unit, decimals used when comparing)
CRITERIA = [
    ("no_travel_miles", "No Travel miles", "mi", 1),
    ("severe_miles", "Severe miles", "mi", 1),
    ("high_miles", "High-risk miles", "mi", 1),
    ("avg_risk", "average risk", "", 2),
    ("duration_h", "travel time", "h", 2),
]


# def haversine_mi(a, b):
#     """Distance in miles between two [lon, lat] points."""
#     lat1, lat2 = math.radians(a[1]), math.radians(b[1])
#     dlat, dlon = lat2 - lat1, math.radians(b[0] - a[0])
#     h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
#     return 2 * EARTH_RADIUS_MI * math.asin(math.sqrt(h))


def sample_checkpoints(coords, interval_mi):
    """Checkpoints at mile 0, every interval, and the destination.

    Each checkpoint also gets `segment_miles`: the stretch of road it represents
    (halfway to its neighbours), so the segment miles add up to the route length.
    """
    cum = [0.0]
    for p, q in zip(coords, coords[1:]):
        cum.append(cum[-1] + haversine_mi(p, q))
    total = cum[-1]
    if total <= 0:
        raise ValidationError("Origin and destination are the same place.")

    miles = [i * interval_mi for i in range(int(total // interval_mi) + 1)]
    if total - miles[-1] > 1e-6:
        miles.append(total)
    else:
        miles[-1] = total

    points = []
    for m in miles:
        i = min(max(bisect_left(cum, m), 1), len(cum) - 1)
        span = cum[i] - cum[i - 1]
        t = 0 if span == 0 else (m - cum[i - 1]) / span
        lon = coords[i - 1][0] + t * (coords[i][0] - coords[i - 1][0])
        lat = coords[i - 1][1] + t * (coords[i][1] - coords[i - 1][1])
        points.append({"mile": m, "lat": lat, "lon": lon})

    bounds = [0.0] + [(a["mile"] + b["mile"]) / 2 for a, b in zip(points, points[1:])] + [total]
    for p, lo, hi in zip(points, bounds, bounds[1:]):
        p["segment_miles"] = hi - lo
    return points, total


def hour_index(series, ts):
    idx = round((ts - series["start"]) / 3600)
    return min(max(idx, 0), len(series["wind"]) - 1)


def risk_at(series, idx, load_lb):
    return risk.assess(series["wind"][idx], series["rain"][idx], series["snow"][idx], load_lb)


def summarise(checkpoints, duration_h):
    """Mile-weighted route statistics used for ranking."""
    total = sum(c["segment_miles"] for c in checkpoints) or 1
    by_level = lambda lvl: sum(c["segment_miles"] for c in checkpoints if c["risk"]["level"] == lvl)
    return {
        "no_travel_miles": by_level(risk.NO_TRAVEL),
        "severe_miles": by_level(risk.SEVERE),
        "high_miles": by_level(risk.HIGH),
        "avg_risk": sum(c["risk"]["level"] * c["segment_miles"] for c in checkpoints) / total,
        "max_level": max(c["risk"]["level"] for c in checkpoints),
        "duration_h": duration_h,
    }


def sort_key(summary):
    return tuple(round(summary[key], digits) for key, _, _, digits in CRITERIA)


def explain(best, other):
    """Say which criterion (in priority order) made `best` win over `other`."""
    for key, label, unit, digits in CRITERIA:
        a, b = round(best[key], digits), round(other[key], digits)
        if a != b:
            suffix = f" {unit}" if unit else ""
            return f"Lower {label}", f"{a}{suffix} vs {b}{suffix} on the next best route."
    return "Equivalent routes", "All criteria are tied, so the first route was kept."


def simplify(coords, max_points=500):
    step = max(1, math.ceil(len(coords) / max_points))
    kept = coords[::step]
    if kept[-1] != coords[-1]:
        kept.append(coords[-1])
    return [[lat, lon] for lon, lat in kept]


def plan_trip(origin, destination, departure, load_lb, interval_mi, now=None,
              geocoder=services.geocode, router=services.fetch_routes, weather=services.fetch_weather):
    now = now or datetime.now(timezone.utc)
    if interval_mi not in ALLOWED_INTERVALS:
        raise ValidationError("Checkpoint interval must be 10, 25 or 50 miles.")
    if not 0 <= load_lb <= 150000:
        raise ValidationError("Load weight must be between 0 and 150,000 lb.")
    if not now - timedelta(hours=24) <= departure <= now + timedelta(days=7):
        raise ValidationError("Departure must be within the next 7 days (forecast range).")

    o, d = geocoder(origin), geocoder(destination)
    raw_routes = router(o, d)
    dep_ts = departure.timestamp()
    routes = []

    for n, raw in enumerate(raw_routes):
        points, total_mi = sample_checkpoints(raw["coords"], interval_mi)
        duration_h = raw["duration_s"] / 3600 * TRUCK_SPEED_FACTOR
        series = weather([(p["lat"], p["lon"]) for p in points])
        checkpoints = []
        for i, (p, s) in enumerate(zip(points, series)):
            eta_ts = dep_ts + p["mile"] / total_mi * duration_h * 3600
            idx = hour_index(s, eta_ts)
            base = hour_index(s, dep_ts)
            forecast = [risk_at(s, min(base + h, len(s["wind"]) - 1), load_lb)["level"]
                        for h in range(FORECAST_HOURS + 1)]
            checkpoints.append({
                "index": i, "mile": round(p["mile"], 1), "lat": p["lat"], "lon": p["lon"],
                "segment_miles": p["segment_miles"],
                "eta": datetime.fromtimestamp(eta_ts, timezone.utc).isoformat(),
                "weather": {"wind_mph": round(s["wind"][idx], 1), "rain_in_hr": round(s["rain"][idx], 2),
                            "snow_in_hr": round(s["snow"][idx], 2), "temp_f": round(s["temp"][idx])},
                "risk": risk_at(s, idx, load_lb),
                "forecast": forecast,
            })
        summary = summarise(checkpoints, duration_h)
        routes.append({
            "id": f"route-{n + 1}", "name": f"Route {'ABC'[n]}",
            "distance_mi": round(total_mi, 1), "duration_h": round(duration_h, 2),
            "geometry": simplify(raw["coords"]), "checkpoints": checkpoints, "summary": summary,
        })

    ranked = sorted(routes, key=lambda r: sort_key(r["summary"]))
    notes = []
    if len(ranked) < 3:
        notes.append(f"The routing service returned only {len(ranked)} route(s) for this trip.")
    for rank, r in enumerate(ranked, 1):
        r["rank"] = rank
        r["recommended"] = rank == 1
    best = ranked[0]
    if len(ranked) > 1:
        headline, detail = explain(best["summary"], ranked[1]["summary"])
    else:
        headline, detail = "Only route available", "No alternatives to compare."
    if best["summary"]["no_travel_miles"] > 0:
        notes.append("Every route has No Travel conditions. Consider delaying departure.")

    return {
        "origin": o, "destination": d, "departure": departure.isoformat(),
        "interval_mi": interval_mi, "load_lb": load_lb, "forecast_hours": FORECAST_HOURS,
        "routes": routes, "recommended_id": best["id"],
        "recommendation": {"headline": headline, "detail": detail}, "notes": notes,
    }
