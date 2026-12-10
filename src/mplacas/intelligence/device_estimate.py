"""Estimate missing device energy without overwriting actual readings."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol

from mplacas.data_quality import is_nonnegative_finite
from mplacas.db.models import DataStatus
from mplacas.intelligence.integrity import (
    DeviceDayReading,
    DeviceOperatingPeriod,
    expected_devices,
    first_observed_days,
    usable_day_readings,
)
from mplacas.intelligence.production_estimate import reference_yield


class EnergyReading(DeviceDayReading, Protocol):
    @property
    def energy_kwh(self) -> Decimal: ...


@dataclass(frozen=True, slots=True)
class DeviceEstimate:
    energy_kwh: Decimal
    estimated_device_days: int
    unresolved_device_days: int


def estimate_partial_devices(
    rows: Iterable[EnergyReading],
    cycle_days: Sequence[date],
    irradiation: dict[date, Decimal],
    periods: Sequence[DeviceOperatingPeriod] = (),
) -> DeviceEstimate:
    """Prior 30 days, same device, consolidated reference; no future leakage."""
    readings = tuple(rows)
    first = first_observed_days(readings)
    raw_by_day: dict[date, list[EnergyReading]] = {}
    for row in readings:
        raw_by_day.setdefault(row.production_date, []).append(row)
    by_day: dict[date, dict[uuid.UUID, EnergyReading]] = {}
    by_device: dict[uuid.UUID, dict[date, Decimal]] = {}
    for day, raw_rows in raw_by_day.items():
        usable = usable_day_readings(
            raw_rows, day=day, roster=expected_devices(first, day, periods)
        )
        by_day[day] = {row.device_id: row for row in usable}
        for row in usable:
            if row.status == DataStatus.CONSOLIDATED:
                by_device.setdefault(row.device_id, {})[day] = row.energy_kwh

    total = Decimal(0)
    estimated = unresolved = 0
    for day in sorted(set(cycle_days)):
        day_rows = by_day.get(day, {})
        # Entirely absent days remain the responsibility of the existing
        # whole-plant estimator; do not impute the same energy twice.
        if not any(row.status != DataStatus.UNAVAILABLE for row in day_rows.values()):
            continue
        expected = expected_devices(first, day, periods)
        for device in expected:
            reading = day_rows.get(device)
            if reading is not None and reading.status != DataStatus.UNAVAILABLE:
                if reading.status == DataStatus.INCOMPLETE:
                    # The recorded subtotal cannot establish the missing fraction.
                    unresolved += 1
                continue
            history = {
                sample: value for sample, value in by_device.get(device, {}).items()
                if day - timedelta(days=30) <= sample < day
                and device in expected_devices(first, sample, periods)
            }
            ratio = reference_yield(history, irradiation)
            sun = irradiation.get(day)
            if ratio is None or sun is None or not is_nonnegative_finite(sun) or sun <= 0:
                unresolved += 1
                continue
            total += (ratio * sun).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            estimated += 1
    return DeviceEstimate(total, estimated, unresolved)
