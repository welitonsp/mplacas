"""Contas puras da previsão de produção (ADR-109).

Previsão de um dia = sol previsto (Open-Meteo, kWh/m² no plano horizontal)
× aproveitamento do sol da usina (kWh produzidos por kWh/m²) nos dias
completos recentes. A faixa usa os aproveitamentos de 10% e 90% desses dias:
mostra quanto a usina varia com o mesmo sol, não o erro da previsão do tempo.

Nos dados reais da usina de referência, com o sol medido no lugar do previsto,
essa conta erra 6,7% no dia típico (mediana) e a faixa acerta 77% dos dias
(jul/2025 a dez/2026). O erro da previsão do tempo vem por cima.
"""

from __future__ import annotations

import calendar
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from statistics import median, quantiles

from mplacas.climate.open_meteo_forecast import DayWeather

DAYAHEAD_MODEL_VERSION = "MPLACAS_DAYAHEAD_YIELD_V1"

YIELD_LOOKBACK_DAYS = 30
MIN_YIELD_DAYS = 10


@dataclass(frozen=True, slots=True)
class DayForecast:
    day: date
    kwh: Decimal
    low_kwh: Decimal
    high_kwh: Decimal
    weather: DayWeather


@dataclass(frozen=True, slots=True)
class LiveToday:
    """Leitura de agora na NEPViewer: energia de hoje e potência somadas."""

    today_kwh: Decimal
    power_kw: Decimal
    #: Leitura mais antiga entre os inversores (fuso que a NEPViewer mandou).
    last_update: datetime | None = None


@dataclass(frozen=True, slots=True)
class MonthProjection:
    month_start: date
    days_in_month: int
    #: Dias completos do mês até ontem com produção registrada.
    days_measured: int
    total_kwh: Decimal
    #: Previsão dos dias de hoje até o fim do mês que o tempo cobre.
    forecast_kwh: Decimal
    forecast_days: int
    #: Dias sem previsão do tempo, contados pela média do mês.
    average_days: int
    projected_kwh: Decimal
    #: Mesmo mês do ano anterior, só quando todos os dias têm produção.
    last_year_kwh: Decimal | None


def forecast_day(
    day: date, weather: DayWeather, yield_ratios: Sequence[Decimal]
) -> DayForecast | None:
    """Produção prevista do dia; ``None`` sem dias recentes suficientes."""
    ratios = [ratio for ratio in yield_ratios if ratio > 0]
    if len(ratios) < MIN_YIELD_DAYS:
        return None
    deciles = quantiles(ratios, n=10)
    sun = weather.irradiation_kwh_m2
    return DayForecast(
        day=day,
        kwh=sun * Decimal(median(ratios)),
        low_kwh=sun * deciles[0],
        high_kwh=sun * deciles[-1],
        weather=weather,
    )


def project_month(
    *,
    today: date,
    measured_kwh_by_day: Mapping[date, Decimal],
    forecasts: Mapping[date, DayForecast],
    last_year_kwh_by_day: Mapping[date, Decimal],
) -> MonthProjection | None:
    """Total do mês até ontem e quanto deve fechar.

    Os dias de hoje em diante usam a previsão do tempo quando existe; o resto
    usa a média por dia dos dias já medidos no mês.
    """
    month_start = today.replace(day=1)
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    month_end = month_start + timedelta(days=days_in_month - 1)
    measured = {
        day: value
        for day, value in measured_kwh_by_day.items()
        if month_start <= day < today and value >= 0
    }
    if not measured:
        return None
    total = sum(measured.values(), Decimal(0))
    average = total / len(measured)

    forecast_total = Decimal(0)
    forecast_days = 0
    average_days = 0
    day = today
    while day <= month_end:
        forecast = forecasts.get(day)
        if forecast is not None:
            forecast_total += forecast.kwh
            forecast_days += 1
        else:
            average_days += 1
        day += timedelta(days=1)
    # Dia passado sem produção registrada também entra pela média.
    missing_past = (today - month_start).days - len(measured)
    average_days += missing_past

    last_year_month = (
        month_start.replace(year=month_start.year - 1)
        if not (month_start.month == 2 and month_start.day == 29)
        else None
    )
    last_year: Decimal | None = None
    if last_year_month is not None:
        last_year_days = calendar.monthrange(last_year_month.year, last_year_month.month)[1]
        values = [
            value
            for day_, value in last_year_kwh_by_day.items()
            if day_.year == last_year_month.year and day_.month == last_year_month.month
        ]
        if len(values) == last_year_days:
            last_year = sum(values, Decimal(0))

    return MonthProjection(
        month_start=month_start,
        days_in_month=days_in_month,
        days_measured=len(measured),
        total_kwh=total,
        forecast_kwh=forecast_total,
        forecast_days=forecast_days,
        average_days=average_days,
        projected_kwh=total + forecast_total + average * average_days,
        last_year_kwh=last_year,
    )
