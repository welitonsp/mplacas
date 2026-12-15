"""Totais, comparações e recordes de uma semana ou de um mês. Só aritmética.

Só entram dias com todos os inversores medidos (``load_complete_production``).
Comparações usam a média por dia, para valer entre meses de tamanhos
diferentes e períodos com algum dia sem leitura. Recordes só contam períodos
inteiros: um mês com um dia sem leitura não disputa o melhor mês.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

RECAP_MODEL_VERSION = "recap-v1"


@dataclass(frozen=True, slots=True)
class PeriodStats:
    start: date
    end: date
    days_measured: int
    total_kwh: Decimal
    best_day: date | None
    best_kwh: Decimal | None
    worst_day: date | None
    worst_kwh: Decimal | None

    @property
    def days_in_period(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def complete(self) -> bool:
        return self.days_measured == self.days_in_period

    @property
    def average_kwh(self) -> Decimal | None:
        return self.total_kwh / self.days_measured if self.days_measured else None


def period_stats(production: dict[date, Decimal], start: date, end: date) -> PeriodStats:
    days = {day: kwh for day, kwh in production.items() if start <= day <= end}
    if not days:
        return PeriodStats(start, end, 0, Decimal(0), None, None, None, None)
    best = max(days, key=lambda day: (days[day], -day.toordinal()))
    worst = min(days, key=lambda day: (days[day], day))
    return PeriodStats(
        start=start,
        end=end,
        days_measured=len(days),
        total_kwh=sum(days.values(), Decimal(0)),
        best_day=best,
        best_kwh=days[best],
        worst_day=worst,
        worst_kwh=days[worst],
    )


def month_bounds(month_start: date) -> tuple[date, date]:
    last = calendar.monthrange(month_start.year, month_start.month)[1]
    return month_start, date(month_start.year, month_start.month, last)


def previous_month(month_start: date) -> date:
    if month_start.month == 1:
        return date(month_start.year - 1, 12, 1)
    return date(month_start.year, month_start.month - 1, 1)


def average_change_percent(current: PeriodStats, other: PeriodStats | None) -> Decimal | None:
    """Quanto a média por dia de ``current`` ficou acima (+) ou abaixo (−) de ``other``."""
    if other is None or current.average_kwh is None or not other.average_kwh:
        return None
    return (current.average_kwh / other.average_kwh - 1) * 100


@dataclass(frozen=True, slots=True)
class Records:
    first_day: date
    best_day: date
    best_day_kwh: Decimal
    #: Melhor semana inteira (segunda a domingo), pelo total.
    best_week_start: date | None
    best_week_kwh: Decimal | None
    #: Melhor mês inteiro, pelo total.
    best_month_start: date | None
    best_month_kwh: Decimal | None


def find_records(production: dict[date, Decimal]) -> Records | None:
    if not production:
        return None
    # Empate fica com o primeiro: igualar um recorde não é bater o recorde.
    best_day = max(production, key=lambda day: (production[day], -day.toordinal()))

    weeks: dict[date, list[Decimal]] = {}
    months: dict[date, list[Decimal]] = {}
    for day, kwh in production.items():
        weeks.setdefault(day - timedelta(days=day.weekday()), []).append(kwh)
        months.setdefault(date(day.year, day.month, 1), []).append(kwh)
    full_weeks = {start: sum(v, Decimal(0)) for start, v in weeks.items() if len(v) == 7}
    full_months = {
        start: sum(v, Decimal(0))
        for start, v in months.items()
        if len(v) == calendar.monthrange(start.year, start.month)[1]
    }
    best_week = (
        max(full_weeks, key=lambda s: (full_weeks[s], -s.toordinal())) if full_weeks else None
    )
    best_month = (
        max(full_months, key=lambda s: (full_months[s], -s.toordinal()))
        if full_months
        else None
    )
    return Records(
        first_day=min(production),
        best_day=best_day,
        best_day_kwh=production[best_day],
        best_week_start=best_week,
        best_week_kwh=full_weeks[best_week] if best_week else None,
        best_month_start=best_month,
        best_month_kwh=full_months[best_month] if best_month else None,
    )


@dataclass(frozen=True, slots=True)
class WeeklyRecap:
    week: PeriodStats
    previous_week: PeriodStats
    records: Records
    #: O melhor dia da semana é o melhor dia desde o início das medições.
    day_record: bool
    #: A semana é a melhor semana inteira desde o início.
    week_record: bool


@dataclass(frozen=True, slots=True)
class MonthlyRecap:
    month: PeriodStats
    previous_month: PeriodStats
    same_month_last_year: PeriodStats
    records: Records
    day_record: bool
    month_record: bool
    #: kWh que o PVGIS espera para o mês inteiro num ano médio, se respondeu.
    pvgis_month_kwh: Decimal | None = None

    @property
    def pvgis_percent(self) -> Decimal | None:
        """Medido ÷ PVGIS proporcional aos dias medidos."""
        if self.pvgis_month_kwh is None or self.pvgis_month_kwh <= 0:
            return None
        if self.month.days_measured == 0:
            return None
        expected = self.pvgis_month_kwh * self.month.days_measured / self.month.days_in_period
        return self.month.total_kwh / expected * 100


def _is_record_day(stats: PeriodStats, records: Records) -> bool:
    return (
        stats.best_day is not None
        and stats.best_day == records.best_day
        and records.first_day < stats.start
    )


def weekly_recap(production: dict[date, Decimal], *, week_end: date) -> WeeklyRecap | None:
    """Semana de segunda a ``week_end`` (um domingo). ``None`` sem dia medido."""
    start = week_end - timedelta(days=6)
    week = period_stats(production, start, week_end)
    if week.days_measured == 0:
        return None
    history = {day: kwh for day, kwh in production.items() if day <= week_end}
    records = find_records(history)
    assert records is not None
    return WeeklyRecap(
        week=week,
        previous_week=period_stats(
            production, start - timedelta(days=7), start - timedelta(days=1)
        ),
        records=records,
        day_record=_is_record_day(week, records),
        week_record=(
            week.complete
            and records.best_week_start == start
            and records.first_day < start
        ),
    )


def monthly_recap(
    production: dict[date, Decimal],
    *,
    month_start: date,
    pvgis_month_kwh: Decimal | None = None,
) -> MonthlyRecap | None:
    start, end = month_bounds(month_start)
    month = period_stats(production, start, end)
    if month.days_measured == 0:
        return None
    history = {day: kwh for day, kwh in production.items() if day <= end}
    records = find_records(history)
    assert records is not None
    before = previous_month(start)
    last_year = date(start.year - 1, start.month, 1)
    return MonthlyRecap(
        month=month,
        previous_month=period_stats(production, *month_bounds(before)),
        same_month_last_year=period_stats(production, *month_bounds(last_year)),
        records=records,
        day_record=_is_record_day(month, records),
        month_record=(
            month.complete
            and records.best_month_start == start
            and records.first_day < start
        ),
        pvgis_month_kwh=pvgis_month_kwh,
    )
