"""Conservative evidence rules; registration time is not installation time."""
from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Protocol

from mplacas.db.models import DataStatus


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
    rows: Sequence[DeviceDayReading], first: dict[uuid.UUID, date], day: date
) -> bool:
    """Lower bound on missing devices; no inference before first observation."""
    expected = {device for device, seen in first.items() if seen <= day}
    present = {row.device_id for row in rows if row.status != DataStatus.UNAVAILABLE}
    return bool(expected - present)
