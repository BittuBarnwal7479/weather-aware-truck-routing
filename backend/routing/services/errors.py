"""Errors raised by the external service layer.

Messages never include request URLs or query strings, because the Mapbox
URL contains the access token.
"""


class ExternalServiceError(Exception):
    """An external API call failed. Base class for all service errors."""

    def __init__(self, service: str, message: str, status_code: int | None = None):
        self.service = service
        self.message = message
        self.status_code = status_code
        super().__init__(f'{service}: {message}')


class ServiceConfigurationError(ExternalServiceError):
    """Required configuration (for example MAPBOX_TOKEN) is missing."""


class ServiceAuthError(ExternalServiceError):
    """The service rejected our credentials (HTTP 401/403)."""


class RateLimitedError(ExternalServiceError):
    """The service returned HTTP 429."""

    def __init__(self, service: str, retry_after: str | None = None):
        self.retry_after = retry_after
        super().__init__(service, 'rate limit exceeded', 429)


class UpstreamRequestRejectedError(ExternalServiceError):
    """The service rejected the request as invalid (HTTP 400/404/422)."""


class InvalidResponseError(ExternalServiceError):
    """The service answered, but the body is not what the documentation describes."""


class NoRouteFoundError(ExternalServiceError):
    """Mapbox found no route between the given points (code NoRoute / NoSegment)."""


class ForecastUnavailableError(ExternalServiceError):
    """No forecast exists for a checkpoint's arrival hour.

    Raised instead of substituting current or nearby weather.
    """
