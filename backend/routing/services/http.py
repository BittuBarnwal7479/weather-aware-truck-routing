"""Shared HTTP handling: timeouts, status codes and JSON decoding."""

import requests

from .errors import (
    ExternalServiceError,
    InvalidResponseError,
    RateLimitedError,
    ServiceAuthError,
    UpstreamRequestRejectedError,
)

DEFAULT_TIMEOUT_S = 10
_MAX_DETAIL_CHARS = 200


def _error_detail(body) -> str:
    """Short, human-readable reason from an error body (Mapbox 'message', Open-Meteo 'reason')."""
    if isinstance(body, dict):
        for key in ('message', 'reason'):
            value = body.get(key)
            if isinstance(value, str) and value:
                return value[:_MAX_DETAIL_CHARS]
    return 'no details'


def get_json(session, url: str, params: dict, timeout_s: float, service: str, headers=None):
    """GET url and return the decoded JSON body, or raise a service error."""
    try:
        response = session.get(url, params=params, timeout=timeout_s, headers=headers)
    except requests.Timeout:
        raise ExternalServiceError(service, 'request timed out') from None
    except requests.RequestException as exc:
        # str(exc) can contain the full URL (and token), so only the type is reported.
        raise ExternalServiceError(service, f'request failed ({type(exc).__name__})') from None

    status = response.status_code
    if status == 429:
        raise RateLimitedError(service, response.headers.get('Retry-After'))

    try:
        body = response.json()
    except ValueError:
        body = None

    if status in (401, 403):
        raise ServiceAuthError(service, f'access denied: {_error_detail(body)}', status)
    if 400 <= status < 500:
        raise UpstreamRequestRejectedError(service, f'request rejected: {_error_detail(body)}', status)
    if status >= 500:
        raise ExternalServiceError(service, f'server error {status}', status)
    if body is None:
        raise InvalidResponseError(service, 'response is not valid JSON', status)
    return body
