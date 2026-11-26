"""Uniform API error bodies: {"error": {"code", "message", ...}}.

Messages come from our own exception text, which never contains request URLs
or tokens. Upstream auth/server details are replaced by generic messages.
"""

import logging

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from routing.risk import InvalidRouteError
from routing.services.errors import (
    ExternalServiceError,
    ForecastUnavailableError,
    InvalidResponseError,
    NoRouteFoundError,
    RateLimitedError,
    ServiceAuthError,
    ServiceConfigurationError,
    UpstreamRequestRejectedError,
)

logger = logging.getLogger(__name__)


def error_response(http_status: int, code: str, message: str, **extra) -> Response:
    return Response({'error': {'code': code, 'message': message, **extra}}, status=http_status)


def service_error_response(exc: Exception) -> Response:
    """Map a domain or service exception to an HTTP response. Order matters (subclasses first)."""
    if isinstance(exc, InvalidRouteError):
        return error_response(422, 'invalid_route', str(exc))
    if isinstance(exc, NoRouteFoundError):
        return error_response(422, 'no_route_found', 'No drivable route was found between these locations.')
    if isinstance(exc, ForecastUnavailableError):
        return error_response(422, 'forecast_unavailable', exc.message, service=exc.service)

    logger.warning('External service failure: %s', exc)
    if isinstance(exc, RateLimitedError):
        response = error_response(
            503, 'upstream_rate_limited',
            f'{exc.service} rate limit reached. Try again later.', service=exc.service,
        )
        if exc.retry_after:
            response['Retry-After'] = exc.retry_after
        return response
    if isinstance(exc, ServiceConfigurationError):
        return error_response(503, 'service_not_configured',
                              f'{exc.service} is not configured on the server.', service=exc.service)
    if isinstance(exc, ServiceAuthError):
        return error_response(502, 'upstream_auth_failed',
                              f'{exc.service} rejected the server credentials.', service=exc.service)
    if isinstance(exc, UpstreamRequestRejectedError):
        return error_response(502, 'upstream_rejected', exc.message, service=exc.service)
    if isinstance(exc, InvalidResponseError):
        return error_response(502, 'upstream_invalid_response',
                              f'{exc.service} returned an unexpected response.', service=exc.service)
    if isinstance(exc, ExternalServiceError):
        return error_response(502, 'upstream_unavailable',
                              f'{exc.service} is unavailable: {exc.message}.', service=exc.service)
    raise exc


def exception_handler(exc, context):
    """DRF errors (bad JSON, 405, 415, ...) in the same shape as our own errors."""
    response = drf_exception_handler(exc, context)
    if response is None:
        return None
    detail = response.data.get('detail') if isinstance(response.data, dict) else None
    code = getattr(detail, 'code', None) or 'error'
    response.data = {'error': {'code': code, 'message': str(detail or 'Request failed.')}}
    return response


def validation_error_response(errors) -> Response:
    return error_response(status.HTTP_400_BAD_REQUEST, 'invalid_request',
                          'Request validation failed.', fields=errors)
