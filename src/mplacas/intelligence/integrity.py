"""Conservative evidence rules; registration time is not installation time."""
from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Protocol

from mplacas.db.models import DataStatus, Device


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

    def expected_on(self, day: date, first_observed: date | None) -> bool:
        start = self.active_from if self.active_from is not None else first_observed
        return start is not None and start <= day and (
            self.retired_on is None or day < self.retired_on
        )


async def load_operating_periods(
    session: AsyncSession, plant_id: uuid.UUID
) -> tuple[DeviceOperatingPeriod, ...]:
    rows = (await session.execute(
        select(Device.id, Device.active_from, Device.retired_on)
        .where(Device.plant_id == plant_id)
        .order_by(Device.id)
    )).all()
    return tuple(DeviceOperatingPeriod(device, start, end) for device, start, end in rows)


def expected_devices(
    first: dict[uuid.UUID, date], day: date,
    periods: Sequence[DeviceOperatingPeriod] = (),
) -> set[uuid.UUID]:
    by_device = {period.device_id: period for period in periods}
    return {
        device for device in first.keys() | by_device.keys()
        if by_device.get(device, DeviceOperatingPeriod(device)).expected_on(day, first.get(device))
    }
