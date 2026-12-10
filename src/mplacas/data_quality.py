"""Versioned validation rules for new observations; never rewrite historical facts."""
from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

QUALITY_CONTRACT_VERSION = "INT_003_V1"
MAX_DAILY_ENERGY_KWH = Decimal("999999999.999")


class QualityCode(StrEnum):
    INVALID_TYPE = "INVALID_TYPE"
    NON_FINITE = "NON_FINITE"
    BELOW_MINIMUM = "BELOW_MINIMUM"
    ABOVE_MAXIMUM = "ABOVE_MAXIMUM"
    INVALID_SOURCE = "INVALID_SOURCE"
    PHYSICAL_LIMIT_EXCEEDED = "PHYSICAL_LIMIT_EXCEEDED"


class DataQualityError(ValueError):
    """Stable error code with a field name, without echoing provider payloads."""

    def __init__(self, code: QualityCode, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{field}: {code.value}")


def require_decimal(
    value: Decimal,
    field: str,
    *,
    minimum: Decimal | None = None,
    maximum: Decimal | None = None,
) -> None:
    if not isinstance(value, Decimal):
        raise DataQualityError(QualityCode.INVALID_TYPE, field)
    if not value.is_finite():
        raise DataQualityError(QualityCode.NON_FINITE, field)
    if minimum is not None and value < minimum:
        raise DataQualityError(QualityCode.BELOW_MINIMUM, field)
    if maximum is not None and value > maximum:
        raise DataQualityError(QualityCode.ABOVE_MAXIMUM, field)


def validate_daily_energy(value: Decimal) -> None:
    require_decimal(
        value, "energy_kwh", minimum=Decimal(0), maximum=MAX_DAILY_ENERGY_KWH
    )


def require_source(source: str) -> str:
    if not isinstance(source, str):
        raise DataQualityError(QualityCode.INVALID_SOURCE, "source")
    normalized = source.strip()
    if not normalized or len(normalized) > 40:
        raise DataQualityError(QualityCode.INVALID_SOURCE, "source")
    return normalized


def is_nonnegative_finite(value: Decimal | None) -> bool:
    return isinstance(value, Decimal) and value.is_finite() and value >= 0


def is_valid_daily_energy(value: Decimal | None) -> bool:
    return (
        isinstance(value, Decimal)
        and is_nonnegative_finite(value)
        and value <= MAX_DAILY_ENERGY_KWH
    )
