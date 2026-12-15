"""Leitura do banco para a estimativa de sujeira (ADR-108).

Junta os dias completos de produção e sol (os mesmos do diário de
manutenção), a chuva de cada dia, as limpezas registradas pelo dono e o
valor de 1 kWh na conta. A conta fica em ``mplacas.soiling.estimate``.
Toda consulta filtra por ``plant_id`` além do contexto de RLS que quem chama
aplica à sessão.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.data_quality import is_nonnegative_finite
from mplacas.db.models import Device, DeviceDcCapacityChange, MaintenanceEvent
from mplacas.maintenance.service import (
    KIND_CLEANING,
    load_complete_days,
    load_complete_production,
)
from mplacas.reports.snapshot import MonthlyReportSnapshotRepository
from mplacas.soiling.estimate import SoilingStatus, estimate_soiling

#: Quanto do histórico entra na estimativa: três estações secas.
HISTORY_DAYS = 1100

_TARIFF_METRIC = "savings_tariff_brl_kwh"


async def _rain_by_day(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> dict[date, Decimal]:
    rows = (
        await session.execute(
            select(
                DailyClimateObservationRecord.observation_date,
                DailyClimateObservationRecord.precipitation_mm,
            ).where(
                DailyClimateObservationRecord.plant_id == plant_id,
                DailyClimateObservationRecord.observation_date >= start,
                DailyClimateObservationRecord.observation_date <= end,
            )
        )
    ).all()
    rain: dict[date, Decimal] = {}
    for day, amount in rows:
        if amount is None or not is_nonnegative_finite(amount):
            continue
        rain[day] = max(rain.get(day, Decimal(0)), amount)
    return rain


async def _manual_cleanings(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> list[date]:
    return list(
        (
            await session.scalars(
                select(MaintenanceEvent.occurred_on).where(
                    MaintenanceEvent.plant_id == plant_id,
                    MaintenanceEvent.kind == KIND_CLEANING,
                    MaintenanceEvent.occurred_on >= start,
                    MaintenanceEvent.occurred_on <= end,
                )
            )
        ).all()
    )


async def _capacity_change_days(session: AsyncSession, *, plant_id: uuid.UUID) -> set[date]:
    """Dias em que entrou ou saiu inversor, ou mudou a potência DC de algum."""
    days: set[date] = set()
    for active_from, retired_on in (
        await session.execute(
            select(Device.active_from, Device.retired_on).where(Device.plant_id == plant_id)
        )
    ).all():
        days.update(day for day in (active_from, retired_on) if day is not None)
    days.update(
        (
            await session.scalars(
                select(DeviceDcCapacityChange.changed_on)
                .join(Device, Device.id == DeviceDcCapacityChange.device_id)
                .where(Device.plant_id == plant_id)
            )
        ).all()
    )
    return days


async def latest_kwh_value(session: AsyncSession, *, plant_id: uuid.UUID) -> Decimal | None:
    """Valor de 1 kWh na conta: a tarifa da economia do relatório mais recente."""
    snapshot = await MonthlyReportSnapshotRepository(session).latest(plant_id=plant_id)
    if snapshot is None:
        return None
    for metric in snapshot.report.metrics:
        if metric.key != _TARIFF_METRIC or not metric.value:
            continue
        try:
            value = Decimal(metric.value)
        except InvalidOperation:
            return None
        return value if is_nonnegative_finite(value) and value > 0 else None
    return None


async def assess_plant_soiling(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    last_complete_day: date,
    today: date | None = None,
) -> SoilingStatus:
    """Estimativa até ``last_complete_day``; limpezas registradas valem até ``today``."""
    cleanings_until = max(last_complete_day, today or last_complete_day)
    start = last_complete_day - timedelta(days=HISTORY_DAYS)
    complete = await load_complete_days(
        session, plant_id=plant_id, start=start, end=last_complete_day
    )
    return estimate_soiling(
        day_yields={day: production / sun for day, (production, sun) in complete.items()},
        daily_production_kwh=await load_complete_production(
            session, plant_id=plant_id, start=start, end=last_complete_day
        ),
        rain_mm=await _rain_by_day(session, plant_id=plant_id, start=start, end=last_complete_day),
        manual_cleanings=await _manual_cleanings(
            session, plant_id=plant_id, start=start, end=cleanings_until
        ),
        last_complete_day=last_complete_day,
        tariff_brl_kwh=await latest_kwh_value(session, plant_id=plant_id),
        cleanings_until=cleanings_until,
        capacity_change_days=await _capacity_change_days(session, plant_id=plant_id),
    )
