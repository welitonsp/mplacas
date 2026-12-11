"""Conservative evidence rules; registration time is not installation time."""
from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Protocol, TypeVar

from mplacas.data_quality import is_valid_daily_energy
from mplacas.db.models import DailyEnergy, DataStatus, Device


class DeviceDayReading(Protocol):
    @property
    def device_id(self) -> uuid.UUID: ...

    @property
    def production_date(self) -> date: ...

    @property
    def status(self) -> DataStatus: ...


def first_observed_days(rows: Iterable[DeviceDayReading]) -> dict[uuid.UUID, date]:
    first: dict[uuid.UUID, date] = {}
    for row in rows:
        first[row.device_id] = min(
            first.get(row.device_id, row.production_date), row.production_date
        )
    return first


def missing_observed_devices(
    rows: Sequence[DeviceDayReading], first: dict[uuid.UUID, date], day: date,
    periods: Sequence[DeviceOperatingPeriod] = (),
) -> bool:
    """Lower bound on missing devices; no inference before first observation."""
    expected = expected_devices(first, day, periods)
    present = {row.device_id for row in rows if row.status != DataStatus.UNAVAILABLE}
    return bool(expected - present)


@dataclass(frozen=True, slots=True)
class DeviceOperatingPeriod:
    device_id: uuid.UUID
    active_from: date | None = None
    retired_on: date | None = None
    first_observed: date | None = None

    def expected_on(self, day: date, first_observed: date | None) -> bool:
        observed = [value for value in (self.first_observed, first_observed) if value is not None]
        start = self.active_from if self.active_from is not None else min(observed, default=None)
        return start is not None and start <= day and (
            self.retired_on is None or day < self.retired_on
        )


async def load_operating_periods(
    session: AsyncSession, plant_id: uuid.UUID
) -> tuple[DeviceOperatingPeriod, ...]:
    rows = (await session.execute(
        select(Device.id, Device.active_from, Device.retired_on,
               func.min(DailyEnergy.production_date))
        .outerjoin(DailyEnergy, DailyEnergy.device_id == Device.id)
        .where(Device.plant_id == plant_id)
        .group_by(Device.id, Device.active_from, Device.retired_on)
        .order_by(Device.id)
    )).all()
    return tuple(
        DeviceOperatingPeriod(device, start, end, observed)
        for device, start, end, observed in rows
    )


def expected_devices(
    first: dict[uuid.UUID, date], day: date,
    periods: Sequence[DeviceOperatingPeriod] = (),
) -> set[uuid.UUID]:
    by_device = {period.device_id: period for period in periods}
    return {
        device for device in first.keys() | by_device.keys()
        if by_device.get(device, DeviceOperatingPeriod(device)).expected_on(day, first.get(device))
    }



class QualityReading(DeviceDayReading, Protocol):
    @property
    def energy_kwh(self) -> Decimal: ...


class DeviceDayQuality(StrEnum):
    MISSING = "MISSING"
    UNAVAILABLE = "UNAVAILABLE"
    INVALID = "INVALID"
    DUPLICATE = "DUPLICATE"
    INCOMPLETE = "INCOMPLETE"
    PROVISIONAL = "PROVISIONAL"
    CONSOLIDATED = "CONSOLIDATED"


@dataclass(frozen=True, slots=True)
class DeviceQualityEntry:
    device_id: uuid.UUID
    quality: DeviceDayQuality


@dataclass(frozen=True, slots=True)
class DayCompleteness:
    day: date
    expected: tuple[DeviceQualityEntry, ...]
    unexpected: tuple[uuid.UUID, ...]

    @property
    def consolidated_count(self) -> int:
        return sum(row.quality == DeviceDayQuality.CONSOLIDATED for row in self.expected)

    @property
    def fully_consolidated(self) -> bool:
        return (
            bool(self.expected)
            and not self.unexpected
            and self.consolidated_count == len(self.expected)
        )


def assess_device_day(
    rows: Iterable[QualityReading],
    first: dict[uuid.UUID, date],
    day: date,
    periods: Sequence[DeviceOperatingPeriod] = (),
) -> DayCompleteness:
    """Describe evidence without treating a missing roster or zero as a reading."""
    roster = expected_devices(first, day, periods)
    grouped: dict[uuid.UUID, list[QualityReading]] = {}
    for row in rows:
        if row.production_date == day:
            grouped.setdefault(row.device_id, []).append(row)
    entries: list[DeviceQualityEntry] = []
    for device_id in sorted(roster):
        observations = grouped.get(device_id, [])
        quality = DeviceDayQuality.MISSING
        if len(observations) > 1:
            quality = DeviceDayQuality.DUPLICATE
        elif observations:
            row = observations[0]
            if row.status == DataStatus.UNAVAILABLE:
                quality = DeviceDayQuality.UNAVAILABLE
            else:
                if not is_valid_daily_energy(row.energy_kwh):
                    quality = DeviceDayQuality.INVALID
                else:
                    quality = DeviceDayQuality(row.status.value)
        entries.append(DeviceQualityEntry(device_id, quality))
    return DayCompleteness(day, tuple(entries), tuple(sorted(grouped.keys() - roster)))


_ReadingT = TypeVar("_ReadingT", bound=QualityReading)


def usable_day_readings(
    rows: Iterable[_ReadingT], *, day: date, roster: set[uuid.UUID] | None = None
) -> tuple[_ReadingT, ...]:
    """Exclude all duplicate copies, invalid values and out-of-roster readings."""
    grouped: dict[uuid.UUID, list[_ReadingT]] = {}
    for row in rows:
        if row.production_date == day:
            grouped.setdefault(row.device_id, []).append(row)
    return tuple(
        group[0] for device, group in grouped.items()
        if (roster is None or device in roster)
        and len(group) == 1
        and group[0].status != DataStatus.UNAVAILABLE
        and is_valid_daily_energy(group[0].energy_kwh)
    )
