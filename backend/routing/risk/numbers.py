"""Exact decimal arithmetic for distances, weather values and risk (#17).

Floats are converted through their shortest repr (Decimal(str(x))), so 0.1
becomes Decimal('0.1'), not 0.1000000000000000055511151231257827. No value is
rounded here; rounding happens only when results are presented.
"""

from decimal import Decimal


def to_decimal(value, name: str = 'value') -> Decimal:
    """Convert int/float/Decimal to a finite Decimal. Rejects bool, NaN, inf."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f'{name} must be a number, got {value!r}')
    result = value if isinstance(value, Decimal) else Decimal(str(value))
    if not result.is_finite():
        raise ValueError(f'{name} must be finite, got {value!r}')
    return result


def to_non_negative_decimal(value, name: str = 'value') -> Decimal:
    result = to_decimal(value, name)
    if result < 0:
        raise ValueError(f'{name} must be >= 0, got {value!r}')
    return result
