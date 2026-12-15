"""Leituras e envio do resumo semanal e mensal (ADR-111)."""

from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.alerts.production_alert_dispatch import ProductionAlertProvider
from mplacas.maintenance.service import load_complete_production
from mplacas.pvgis.service import PvgisFetcher, month_expectation
from mplacas.recap.estimate import (
    MonthlyRecap,
    Records,
    WeeklyRecap,
    find_records,
    month_bounds,
    monthly_recap,
    weekly_recap,
)
from mplacas.recap.messages import monthly_message, weekly_message

logger = logging.getLogger(__name__)

#: Começo da leitura do histórico; antes disso não há usina com dado.
HISTORY_START = date(2015, 1, 1)


def last_closed_week_end(today: date) -> date:
    """O domingo da última semana inteira antes de ``today``."""
    return today - timedelta(days=today.weekday() + 1)


async def _history(
    session: AsyncSession, *, plant_id: uuid.UUID, end: date
) -> dict[date, Decimal]:
    return await load_complete_production(
        session, plant_id=plant_id, start=HISTORY_START, end=end
    )


async def build_weekly_recap(
    session: AsyncSession, *, plant_id: uuid.UUID, week_end: date
) -> WeeklyRecap | None:
    production = await _history(session, plant_id=plant_id, end=week_end)
    return weekly_recap(production, week_end=week_end)


async def build_monthly_recap(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    month_start: date,
    pvgis: PvgisFetcher | None,
) -> MonthlyRecap | None:
    _, end = month_bounds(month_start)
    production = await _history(session, plant_id=plant_id, end=end)
    expected = await month_expectation(
        session, plant_id=plant_id, month=month_start.month, fetcher=pvgis
    )
    return monthly_recap(production, month_start=month_start, pvgis_month_kwh=expected)


async def build_records(
    session: AsyncSession, *, plant_id: uuid.UUID, end: date
) -> Records | None:
    production = await _history(session, plant_id=plant_id, end=end)
    return find_records(production)


async def send_period_recaps(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    target_date: date,
    provider: ProductionAlertProvider,
    pvgis: PvgisFetcher | None = None,
) -> tuple[bool, bool]:
    """Manda o semanal quando ``target_date`` é domingo e o mensal no último dia do mês.

    Roda junto com o resumo diário, que trata ``target_date`` como ontem: o
    semanal chega na segunda e o mensal no dia 1. Devolve (semanal, mensal).
    """
    weekly_sent = False
    monthly_sent = False
    if target_date.weekday() == 6:
        weekly = await build_weekly_recap(session, plant_id=plant_id, week_end=target_date)
        if weekly is not None:
            await provider.send_message(weekly_message(weekly))
            weekly_sent = True
    if (target_date + timedelta(days=1)).day == 1:
        monthly = await build_monthly_recap(
            session,
            plant_id=plant_id,
            month_start=target_date.replace(day=1),
            pvgis=pvgis,
        )
        if monthly is not None:
            await provider.send_message(monthly_message(monthly))
            monthly_sent = True
    return weekly_sent, monthly_sent
