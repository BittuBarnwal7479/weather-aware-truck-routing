"""Validation for POST /api/routes/. No risk or routing logic here.

Engineering decisions (docs/ASSUMPTIONS.md #24-#27):
- JSON numbers only: strings and booleans are rejected, never coerced.
- departure_time must be ISO 8601 with a UTC offset; naive times are ambiguous.
- departure_time may be at most PAST_DEPARTURE_GRACE in the past, so a form
  submitted with "now" is not rejected by clock drift or network delay.
- origin and destination are "the same" if equal at 5 decimal places (~1 m).
"""

import math
from datetime import timedelta

from django.utils.dateparse import parse_datetime
from rest_framework import serializers

from routing.risk.official_rules import SAMPLING_INTERVALS_MILES
from routing.services.geo import Coordinate
from routing.services.open_meteo import COORDINATE_DECIMALS, last_forecast_hour

PAST_DEPARTURE_GRACE = timedelta(minutes=5)


def validate_departure(value, now):
    """Shared by /api/routes/ and /api/heatmap/ (#24, #27)."""
    try:
        parsed = parse_datetime(value) if isinstance(value, str) else None
    except ValueError:  # well-formed but impossible, e.g. month 13
        parsed = None
    if parsed is None:
        raise serializers.ValidationError('Use ISO 8601, e.g. 2026-12-01T14:00:00Z.')
    if parsed.tzinfo is None:
        raise serializers.ValidationError(
            'Include a UTC offset (e.g. Z or -06:00); local times are ambiguous.'
        )
    if parsed < now - PAST_DEPARTURE_GRACE:
        raise serializers.ValidationError('Departure time is in the past.')
    if parsed > last_forecast_hour(now):
        raise serializers.ValidationError('Departure time is beyond the 16-day forecast range.')
    return parsed


class StrictNumberField(serializers.Field):
    default_error_messages = {
        'invalid': 'A JSON number is required.',
        'not_finite': 'Must be a finite number.',
        'min_value': 'Must be greater than or equal to {min_value}.',
        'max_value': 'Must be less than or equal to {max_value}.',
    }

    def __init__(self, *, min_value=None, max_value=None, **kwargs):
        self.min_value = min_value
        self.max_value = max_value
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, (int, float)):
            self.fail('invalid')
        if not math.isfinite(data):
            self.fail('not_finite')
        if self.min_value is not None and data < self.min_value:
            self.fail('min_value', min_value=self.min_value)
        if self.max_value is not None and data > self.max_value:
            self.fail('max_value', max_value=self.max_value)
        return data

    def to_representation(self, value):
        return value


class CoordinateSerializer(serializers.Serializer):
    lat = StrictNumberField(min_value=-90, max_value=90)
    lon = StrictNumberField(min_value=-180, max_value=180)

    def to_internal_value(self, data):
        values = super().to_internal_value(data)
        return Coordinate(lat=float(values['lat']), lon=float(values['lon']))


class RouteRequestSerializer(serializers.Serializer):
    origin = CoordinateSerializer()
    destination = CoordinateSerializer()
    departure_time = serializers.CharField()
    load_lb = StrictNumberField(min_value=0)
    checkpoint_interval_miles = serializers.JSONField()

    def validate_departure_time(self, value):
        return validate_departure(value, self.context['now'])

    def validate_checkpoint_interval_miles(self, value):
        if isinstance(value, bool) or not isinstance(value, int) or value not in SAMPLING_INTERVALS_MILES:
            choices = ', '.join(str(v) for v in SAMPLING_INTERVALS_MILES)
            raise serializers.ValidationError(f'Must be one of {choices} (integer miles).')
        return value

    def validate(self, attrs):
        def key(c):
            return (round(c.lat, COORDINATE_DECIMALS), round(c.lon, COORDINATE_DECIMALS))

        if key(attrs['origin']) == key(attrs['destination']):
            raise serializers.ValidationError(
                {'destination': ['Origin and destination must be different locations.']}
            )
        return attrs


# ---- POST /api/heatmap/ (#39, #40) ----

MAX_CORRIDOR_ROUTES = 3
MAX_POINTS_PER_ROUTE = 500
MAX_TOLERANCE_DEG = 0.05


class LonLatField(serializers.Field):
    """A GeoJSON position [lon, lat] with strict number types and valid ranges."""

    default_error_messages = {'invalid': 'Each point must be [lon, lat] with lon -180..180 and lat -90..90.'}

    def to_internal_value(self, data):
        if not isinstance(data, list) or len(data) != 2:
            self.fail('invalid')
        lon, lat = data
        for v in (lon, lat):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                self.fail('invalid')
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            self.fail('invalid')
        return (float(lon), float(lat))


class HeatmapRequestSerializer(serializers.Serializer):
    departure_time = serializers.CharField()
    load_lb = StrictNumberField(min_value=0)
    corridor = serializers.ListField(
        child=serializers.ListField(
            child=LonLatField(), min_length=2, max_length=MAX_POINTS_PER_ROUTE,
        ),
        min_length=1, max_length=MAX_CORRIDOR_ROUTES,
    )
    simplification_tolerance_deg = StrictNumberField(min_value=0, max_value=MAX_TOLERANCE_DEG)

    def validate_departure_time(self, value):
        return validate_departure(value, self.context['now'])
