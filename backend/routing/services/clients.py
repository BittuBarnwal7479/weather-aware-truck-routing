"""Client factories. The API view calls these; tests replace them with fakes."""

from django.conf import settings

from .errors import ServiceConfigurationError
from .mapbox import MapboxDirectionsClient
from .open_meteo import SERVICE as OPEN_METEO, OpenMeteoClient

PROXY_KEY_HEADER = 'X-Proxy-Key'
PROXY_FORECAST_PATH = '/v1/forecast'


def get_directions_client() -> MapboxDirectionsClient:
    # Raises ServiceConfigurationError if MAPBOX_TOKEN is empty.
    return MapboxDirectionsClient(settings.MAPBOX_TOKEN)


def get_weather_client() -> OpenMeteoClient:
    """Direct Open-Meteo access, or the Cloudflare Worker proxy when configured.

    Both OPEN_METEO_PROXY_URL and OPEN_METEO_PROXY_KEY empty: direct (default).
    Both set: requests go to <URL>/v1/forecast with the key in X-Proxy-Key.
    Only one set, or a non-https URL: ServiceConfigurationError (503
    service_not_configured), never a silent fallback or a key sent in clear.
    """
    url = settings.OPEN_METEO_PROXY_URL
    key = settings.OPEN_METEO_PROXY_KEY
    if not url and not key:
        return OpenMeteoClient()
    if not url or not key:
        raise ServiceConfigurationError(
            OPEN_METEO, 'OPEN_METEO_PROXY_URL and OPEN_METEO_PROXY_KEY must be set together'
        )
    if not url.startswith('https://'):
        raise ServiceConfigurationError(OPEN_METEO, 'OPEN_METEO_PROXY_URL must use https')
    return OpenMeteoClient(
        forecast_url=url.rstrip('/') + PROXY_FORECAST_PATH,
        headers={PROXY_KEY_HEADER: key},
    )
