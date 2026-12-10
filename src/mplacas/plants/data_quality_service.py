"""Read-only, tenant-scoped daily completeness over a bounded interval."""
from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.data_quality import QUALITY_CONTRACT_VERSION
from mplacas.db.models import DailyEnergy, Device
from mplacas.intelligence.integrity import assess_device_day, load_operating_periods
from mplacas.plants.schemas import (
    DailyCompletenessView,
    DailyDeviceQualityView,
    PlantDataQualityView,
)


async def read_plant_data_quality(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> PlantDataQualityView:
    days = (end - start).days + 1
    if not 1 <= days <= 90:
        raise ValueError("date interval must be 1 to 90 days")
    periods = await load_operating_periods(session, plant_id)
    rows = await session.scalars(
        select(DailyEnergy).join(Device, Device.id == DailyEnergy.device_id).where(
            Device.plant_id == plant_id,
            DailyEnergy.production_date >= start,
            DailyEnergy.production_date <= end,
        )
    )
    by_day: dict[date, list[DailyEnergy]] = {}
    for row in rows:
        by_day.setdefault(row.production_date, []).append(row)
    result: list[DailyCompletenessView] = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        quality = assess_device_day(by_day.get(day, []), {}, day, periods)
        result.append(DailyCompletenessView(
            date=day, expected=tuple(
                DailyDeviceQualityView(device_id=entry.device_id, quality=entry.quality.value)
                for entry in quality.expected
            ),
            unexpected=quality.unexpected, fully_consolidated=quality.fully_consolidated,
        ))
    return PlantDataQualityView(
        contract_version=QUALITY_CONTRACT_VERSION, plant_id=plant_id,
        start=start, end=end, days=tuple(result),
    )
