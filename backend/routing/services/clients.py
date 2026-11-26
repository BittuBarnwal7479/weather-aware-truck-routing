"""Client factories. The API view calls these; tests replace them with fakes."""

from django.conf import settings

from .mapbox import MapboxDirectionsClient
from .open_meteo import OpenMeteoClient


def get_directions_client() -> MapboxDirectionsClient:
    # Raises ServiceConfigurationError if MAPBOX_TOKEN is empty.
    return MapboxDirectionsClient(settings.MAPBOX_TOKEN)


def get_weather_client() -> OpenMeteoClient:
    return OpenMeteoClient()
