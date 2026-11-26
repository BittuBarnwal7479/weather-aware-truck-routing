from django.http import HttpResponse
from django.utils import timezone
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .api_errors import error_response, service_error_response, validation_error_response
from .heatmap_presenter import present_heatmap
from .presenters import present_trip
from .risk import InvalidRouteError
from .risk.numbers import to_non_negative_decimal
from .serializers import HeatmapRequestSerializer, RouteRequestSerializer
from .services import clients
from .services.errors import ExternalServiceError
from .services.evaluation import evaluate_trip
from .services.heatmap import build_heatmap
from .services.heatmap_cache import get_heatmap_cache, heatmap_cache_key, heatmap_is_complete
from .services.heatmap_grid import MAX_CELLS, CorridorTooLargeError
from .services.open_meteo import forecast_hour_for, last_forecast_hour

MAX_HEATMAP_REQUEST_BYTES = 128 * 1024


@api_view(['GET'])
def health(request):
    """Liveness check used to verify the backend and the Vite proxy."""
    return Response({'status': 'ok'})


@api_view(['POST'])
@parser_classes([JSONParser])
def plan_routes(request):
    """Evaluate up to three routes and return them ranked, with checkpoints.

    Validation, evaluation and presentation live in their own modules; this
    view only connects them and maps errors to HTTP responses.
    """
    now = timezone.now()
    serializer = RouteRequestSerializer(data=request.data, context={'now': now})
    if not serializer.is_valid():
        return validation_error_response(serializer.errors)
    data = serializer.validated_data

    try:
        evaluation = evaluate_trip(
            origin=data['origin'],
            destination=data['destination'],
            departure=data['departure_time'],
            interval_miles=data['checkpoint_interval_miles'],
            load_lb=data['load_lb'],
            directions=clients.get_directions_client(),
            weather=clients.get_weather_client(),
            now=now,
        )
    except (InvalidRouteError, ExternalServiceError) as exc:
        return service_error_response(exc)

    return Response(present_trip(evaluation))


@api_view(['POST'])
@parser_classes([JSONParser])
def corridor_heatmap(request):
    """0-48 h weather grid along the given route corridor (#35-#42).

    Separate from plan_routes: a failure here never affects route results.
    Complete successful responses are cached for 15 minutes (heatmap_cache.py).
    """
    if len(request.body) > MAX_HEATMAP_REQUEST_BYTES:
        return error_response(413, 'request_too_large',
                              f'Request body exceeds {MAX_HEATMAP_REQUEST_BYTES // 1024} KB.')
    now = timezone.now()
    serializer = HeatmapRequestSerializer(data=request.data, context={'now': now})
    if not serializer.is_valid():
        return validation_error_response(serializer.errors)
    data = serializer.validated_data

    load = to_non_negative_decimal(data['load_lb'], 'load_lb').normalize()  # 35000 == 35000.0
    key = heatmap_cache_key(
        start_hour=forecast_hour_for(data['departure_time']),
        load_lb=load,
        lines=data['corridor'],
        tolerance_deg=float(data['simplification_tolerance_deg']),
        forecast_horizon=last_forecast_hour(now),
    )

    def compute():
        heatmap = build_heatmap(
            lines=data['corridor'],
            tolerance_deg=float(data['simplification_tolerance_deg']),
            departure=data['departure_time'],
            load_lb=load,
            weather=clients.get_weather_client(),
            now=now,
        )
        body = JSONRenderer().render(present_heatmap(heatmap))
        return body, heatmap_is_complete(heatmap)

    try:
        body, cache_status = get_heatmap_cache().get_or_compute(key, compute)
    except CorridorTooLargeError as exc:
        return error_response(422, 'corridor_too_large', str(exc),
                              cell_count=exc.cell_count, cell_limit=MAX_CELLS)
    except ExternalServiceError as exc:
        return service_error_response(exc)

    response = HttpResponse(body, content_type='application/json')
    response['X-Heatmap-Cache'] = cache_status  # hit | shared | miss
    return response
