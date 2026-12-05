import json
import logging
from datetime import datetime, timezone

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import planner
from .services import UpstreamError, ValidationError

logger = logging.getLogger(__name__)


def _parse(body):
    try:
        data = json.loads(body or "{}")
        origin, destination = str(data["origin"]).strip(), str(data["destination"]).strip()
        departure = datetime.fromisoformat(str(data["departure"]).replace("Z", "+00:00"))
        load, interval = float(data["load_lb"]), int(data["interval_mi"])
    except (ValueError, KeyError, TypeError):
        raise ValidationError("Send origin, destination, departure (ISO), load_lb and interval_mi.")
    if not origin or not destination:
        raise ValidationError("Origin and destination are required.")
    if departure.tzinfo is None:
        departure = departure.replace(tzinfo=timezone.utc)
    return origin, destination, departure, load, interval


@require_GET
def health(request):
    return JsonResponse({"status": "ok"})


@csrf_exempt
@require_POST
def plan(request):
    try:
        result = planner.plan_trip(*_parse(request.body))
        return JsonResponse(result)
    except ValidationError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except UpstreamError as exc:
        return JsonResponse({"error": str(exc)}, status=502)
    except Exception:  # never send an HTML error page to the frontend
        logger.exception("plan failed")
        return JsonResponse({"error": "Unexpected server error. See the backend terminal."}, status=500)