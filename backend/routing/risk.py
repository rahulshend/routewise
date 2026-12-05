"""Weather risk classification, exactly as specified in the assignment.

Levels are integers so they can be compared and averaged:
0 Low, 1 Moderate, 2 High, 3 Severe, 4 No Travel.
"""

LABELS = ["Low", "Moderate", "High", "Severe", "No Travel"]
LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = range(5)


def wind_level(mph):
    # <25 | 25-34 | 35-44 | 45-54 | >=55
    return sum(mph >= edge for edge in (25, 35, 45, 55))


def rain_level(inch_per_hr):
    # <0.10 | 0.10-0.25 | 0.25-0.50 | 0.50-1.00 | >1.00  (upper edges inclusive)
    if inch_per_hr < 0.10:
        return LOW
    if inch_per_hr <= 0.25:
        return MODERATE
    if inch_per_hr <= 0.50:
        return HIGH
    if inch_per_hr <= 1.00:
        return SEVERE
    return NO_TRAVEL


def snow_level(inch_per_hr):
    # <0.5 | 0.5-1.0 | 1.0-2.0 | 2.0-3.0 | >3.0  (upper edges inclusive)
    if inch_per_hr < 0.5:
        return LOW
    if inch_per_hr <= 1.0:
        return MODERATE
    if inch_per_hr <= 2.0:
        return HIGH
    if inch_per_hr <= 3.0:
        return SEVERE
    return NO_TRAVEL


def assess(wind_mph, rain_in_hr, snow_in_hr, load_lb):
    """Return the overall risk for one checkpoint after applying load rules."""
    parts = {
        "wind": wind_level(wind_mph),
        "rain": rain_level(rain_in_hr),
        "snow": snow_level(snow_in_hr),
    }
    level = max(parts.values())
    reasons = []

    if wind_mph >= 55:
        level = NO_TRAVEL
        reasons.append("Wind of 55 mph or more: no travel for any load")
    elif wind_mph >= 45 and load_lb > 30000:
        level = NO_TRAVEL
        reasons.append("Wind 45-54 mph with a load over 30,000 lb: no travel")
    elif wind_mph >= 35 and load_lb > 40000 and level < SEVERE:
        level = SEVERE
        reasons.append("Wind 35-44 mph with a load over 40,000 lb: severe")

    return {
        "level": level,
        "label": LABELS[level],
        "components": parts,
        "load_rule": bool(reasons),
        "reasons": reasons,
    }
