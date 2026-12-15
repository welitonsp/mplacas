"""Produção medida de cada mês contra o esperado do PVGIS. Só aritmética."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from mplacas.pvgis.client import PvgisEstimate

PVGIS_COMPARE_VERSION = "pvgis-monthly-v1"
#: Um mês entra na conta com pelo menos 80% dos dias medidos por inteiro; o
#: esperado do PVGIS é então proporcional aos dias medidos.
MIN_MONTH_COVERAGE = Decimal("0.8")
SUMMARY_MONTHS = 12
#: Faixas da frase-resumo (medido ÷ PVGIS nos últimos 12 meses).
WITHIN_PERCENT = Decimal(95)
SLIGHTLY_BELOW_PERCENT = Decimal(85)

VERDICT_WITHIN = "WITHIN"
VERDICT_SLIGHTLY_BELOW = "SLIGHTLY_BELOW"
VERDICT_WELL_BELOW = "WELL_BELOW"


@dataclass(frozen=True, slots=True)
class MonthComparison:
    month_start: date
    days_measured: int
    days_in_month: int
    measured_kwh: Decimal
    expected_kwh: Decimal

    @property
    def percent(self) -> Decimal:
        return self.measured_kwh / self.expected_kwh * 100


@dataclass(frozen=True, slots=True)
class PvgisComparison:
    estimate: PvgisEstimate
    #: Meses completos que entraram na conta, do mais antigo ao mais recente.
    months: list[MonthComparison]
    #: Soma dos meses dos últimos 12 meses fechados que entraram na conta.
    summary_months: int
    summary_measured_kwh: Decimal
    summary_expected_kwh: Decimal
    #: Esperado do PVGIS para o mês em andamento, inteiro.
    current_month_expected_kwh: Decimal

    @property
    def summary_percent(self) -> Decimal | None:
        if self.summary_months == 0 or self.summary_expected_kwh <= 0:
            return None
        return self.summary_measured_kwh / self.summary_expected_kwh * 100

    @property
    def verdict(self) -> str | None:
        percent = self.summary_percent
        if percent is None:
            return None
        if percent >= WITHIN_PERCENT:
            return VERDICT_WITHIN
        if percent >= SLIGHTLY_BELOW_PERCENT:
            return VERDICT_SLIGHTLY_BELOW
        return VERDICT_WELL_BELOW


def _previous_month(month_start: date) -> date:
    if month_start.month == 1:
        return date(month_start.year - 1, 12, 1)
    return date(month_start.year, month_start.month - 1, 1)


def compare_months(
    estimate: PvgisEstimate, production: dict[date, Decimal], *, today: date
) -> PvgisComparison:
    """Compara cada mês fechado (antes do mês de ``today``) com o PVGIS.

    ``production`` traz só os dias com todos os inversores medidos.
    """
    current = date(today.year, today.month, 1)
    by_month: dict[date, tuple[int, Decimal]] = {}
    for day, kwh in production.items():
        start = date(day.year, day.month, 1)
        if start >= current:
            continue
        count, total = by_month.get(start, (0, Decimal(0)))
        by_month[start] = (count + 1, total + kwh)

    months: list[MonthComparison] = []
    for start in sorted(by_month):
        count, total = by_month[start]
        days_in_month = calendar.monthrange(start.year, start.month)[1]
        if Decimal(count) < MIN_MONTH_COVERAGE * days_in_month:
            continue
        expected = estimate.monthly_kwh[start.month] * count / days_in_month
        if expected <= 0:
            continue
        months.append(
            MonthComparison(
                month_start=start,
                days_measured=count,
                days_in_month=days_in_month,
                measured_kwh=total,
                expected_kwh=expected,
            )
        )

    window: set[date] = set()
    cursor = current
    for _ in range(SUMMARY_MONTHS):
        cursor = _previous_month(cursor)
        window.add(cursor)
    recent = [month for month in months if month.month_start in window]
    return PvgisComparison(
        estimate=estimate,
        months=months,
        summary_months=len(recent),
        summary_measured_kwh=sum((m.measured_kwh for m in recent), Decimal(0)),
        summary_expected_kwh=sum((m.expected_kwh for m in recent), Decimal(0)),
        current_month_expected_kwh=estimate.monthly_kwh[today.month],
    )
