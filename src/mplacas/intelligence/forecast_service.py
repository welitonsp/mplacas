"""Montagem da previsão da próxima fatura (INT-014, ADR-104).

Só leitura: banco (faturas, leituras do inversor, clima gravado) e a previsão
do tempo do Open-Meteo, que não é gravada. A conta fica em ``forecast``.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.read_repository import ConfirmedBill, ConfirmedBillReadRepository
from mplacas.climate.open_meteo import OpenMeteoProviderError
from mplacas.core.authorization import UNRESTRICTED_PLANT_SCOPE, PlantScope
from mplacas.db.models import Plant
from mplacas.intelligence.cycle_service import (
    CycleEnergyReading,
    CycleInputs,
    _consolidated_energy_by_day,
    _irradiation_by_day,
    analyze_cycle_inputs,
    load_cycle_inputs,
    load_window_readings,
)
from mplacas.intelligence.forecast import (
    YIELD_LOOKBACK_DAYS,
    BillingContext,
    ForecastInputs,
    NextBillForecast,
    PastCycle,
    forecast_horizon,
    forecast_next_bill,
)
from mplacas.intelligence.integrity import (
    DeviceDayQuality,
    DeviceOperatingPeriod,
    assess_device_day,
    expected_devices,
    first_observed_days,
    usable_day_readings,
)

logger = logging.getLogger(__name__)

# Faturas lidas: dois anos cobrem o mesmo mês do ano anterior e a tendência.
MAX_BILLS = 26
# Ciclos analisados para saber se a produção foi inteiramente medida.
ANALYZED_CYCLES = 6
# O horizonte de 12 meses precisa do mesmo mês do ano anterior medido: os 12
# últimos ciclos. A próxima fatura continua usando só os 6 mais recentes.
HORIZON_ANALYZED_CYCLES = 12
# Anos de irradiação observada para o "normal" do período (climatologia).
CLIMATOLOGY_YEARS = 3
# A previsão do tempo muda poucas vezes por dia: guardar em memória evita
# repetir a chamada a cada abertura da tela (limites do plano gratuito).
FORECAST_CACHE_SECONDS = 3 * 60 * 60
_MEASURED_QUALITIES = frozenset({DeviceDayQuality.CONSOLIDATED, DeviceDayQuality.PROVISIONAL})

WeatherFetcher = Callable[[float, float], Awaitable[dict[date, Decimal]]]
_forecast_cache: dict[tuple[str, str, date], tuple[float, dict[date, Decimal]]] = {}


class ForecastPlantNotFoundError(LookupError):
    pass


def clear_forecast_cache() -> None:
    _forecast_cache.clear()


def fully_measured_by_day(
    readings: Sequence[CycleEnergyReading], periods: Sequence[DeviceOperatingPeriod]
) -> dict[date, Decimal]:
    """kWh dos dias em que todo aparelho esperado mandou leitura válida.

    Dia com aparelho faltando fica de fora: o motor o estima pelo sol, em vez
    de somar só uma parte da usina.
    """
    by_day: dict[date, list[CycleEnergyReading]] = {}
    for row in readings:
        by_day.setdefault(row.production_date, []).append(row)
    first = first_observed_days(readings)
    result: dict[date, Decimal] = {}
    for day, rows in by_day.items():
        matrix = assess_device_day(rows, first, day, periods)
        if (
            not matrix.expected
            or matrix.unexpected
            or any(entry.quality not in _MEASURED_QUALITIES for entry in matrix.expected)
        ):
            continue
        usable = usable_day_readings(rows, day=day, roster=expected_devices(first, day, periods))
        result[day] = sum((row.energy_kwh for row in usable), Decimal("0"))
    return result


def billing_context(bill: ConfirmedBill, savings_tariff: Decimal | None) -> BillingContext:
    data = bill.bill
    return BillingContext(
        reference_month=data.reference_month,
        credit_balance_kwh=data.credit_balance_kwh,
        credits_expiring_30d_kwh=data.credits_expiring_30d_kwh,
        savings_tariff_brl_kwh=savings_tariff,
        wire_b_tariff_brl_kwh=data.wire_b_tariff_brl_kwh,
        public_lighting_brl=data.public_lighting_brl,
        generation_share_percent=data.generation_share_percent,
    )


async def _weather_forecast(
    fetcher: WeatherFetcher | None, plant: Plant, today: date
) -> tuple[dict[date, Decimal], str | None]:
    if fetcher is None:
        return {}, "WEATHER_FORECAST_DISABLED"
    if plant.latitude is None or plant.longitude is None:
        return {}, "PLANT_LOCATION_MISSING"
    key = (str(plant.latitude), str(plant.longitude), today)
    cached = _forecast_cache.get(key)
    now = time.monotonic()
    if cached is not None and now - cached[0] < FORECAST_CACHE_SECONDS:
        return cached[1], None
    try:
        values = await fetcher(float(plant.latitude), float(plant.longitude))
    except (OpenMeteoProviderError, ValueError):
        logger.warning("weather_forecast_unavailable", extra={"plant_id": str(plant.id)})
        return {}, "WEATHER_FORECAST_UNAVAILABLE"
    for stale in [k for k in _forecast_cache if k[2] != today]:
        del _forecast_cache[stale]
    _forecast_cache[key] = (now, values)
    return values, None


async def get_next_bill_forecast(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    today: date,
    weather: WeatherFetcher | None,
    plant_scope: PlantScope = UNRESTRICTED_PLANT_SCOPE,
) -> NextBillForecast:
    if not plant_scope.allows(plant_id):
        raise ForecastPlantNotFoundError("plant not found")
    plant = await session.get(Plant, plant_id)
    if plant is None:
        raise ForecastPlantNotFoundError("plant not found")

    # Um ciclo por mês: num refaturamento vale a fatura que entrou por último.
    bills = (
        await ConfirmedBillReadRepository(session, plant_scope=plant_scope).effective_for_plant(
            plant_id=plant_id
        )
    )[-MAX_BILLS:]
    if not bills:
        empty = ForecastInputs(
            today=today,
            cycles=(),
            billing=None,
            measured_production={},
            consolidated_production={},
            observed_irradiation={},
            forecast_irradiation={},
        )
        next_bill = forecast_next_bill(empty)
        return dataclasses.replace(next_bill, horizon=forecast_horizon(empty, next_bill))

    analyzed = [
        await load_cycle_inputs(session, confirmed_bill=bill)
        for bill in bills[-HORIZON_ANALYZED_CYCLES:]
    ]
    last = bills[-1].bill
    window_start = min(last.cycle_end + timedelta(days=1), today) - timedelta(
        days=YIELD_LOOKBACK_DAYS
    )
    readings, periods = await load_window_readings(
        session, plant_id=plant_id, start=window_start, end=today
    )
    observed = await _irradiation_by_day(
        session,
        plant_id=plant_id,
        start=date(today.year - CLIMATOLOGY_YEARS, 1, 1),
        end=today,
    )
    forecast, forecast_reason = await _weather_forecast(weather, plant, today)

    # Leituras feitas; o resto é CPU. Fora do laço de eventos (ADR-103, custo).
    return await asyncio.to_thread(
        _assemble, today, bills, analyzed, readings, periods, observed, forecast, forecast_reason
    )


def _assemble(
    today: date,
    bills: Sequence[ConfirmedBill],
    analyzed_inputs: list[CycleInputs],
    readings: tuple[CycleEnergyReading, ...],
    periods: tuple[DeviceOperatingPeriod, ...],
    observed: dict[date, Decimal],
    forecast: dict[date, Decimal],
    forecast_reason: str | None,
) -> NextBillForecast:
    measured_by_bill: dict[uuid.UUID, Decimal | None] = {}
    savings_tariff: Decimal | None = None
    for cycle_inputs in analyzed_inputs:
        result = analyze_cycle_inputs(cycle_inputs)
        quality = result.quality
        fully_measured = (
            quality.missing_days == 0
            and quality.estimated_days == 0
            and quality.unavailable_days == 0
            and quality.incomplete_days == 0
            and quality.partial_device_days == 0
            and quality.meter_floor_kwh == 0
        )
        reconciliation = result.intelligence.reconciliation
        measured_by_bill[result.bill_id] = (
            reconciliation.cycle_production_kwh if fully_measured else None
        )
        savings_tariff = result.intelligence.savings_tariff_brl_kwh

    recent_ids = {bill.id for bill in bills[-ANALYZED_CYCLES:]}
    history = tuple(
        PastCycle(
            reference_month=bill.bill.reference_month,
            cycle_start=bill.bill.cycle_start,
            cycle_end=bill.bill.cycle_end,
            imported_kwh=bill.bill.imported_kwh,
            meter_export_kwh=bill.bill.generation_cycle_kwh,
            production_kwh=measured_by_bill.get(bill.id),
            generation_share_percent=bill.bill.generation_share_percent,
            next_reading_date=bill.bill.next_reading_date,
        )
        for bill in bills
    )
    # A próxima fatura vê a produção medida só dos 6 ciclos recentes, como antes
    # do horizonte.
    cycles = tuple(
        cycle if bill.id in recent_ids else dataclasses.replace(cycle, production_kwh=None)
        for bill, cycle in zip(bills, history, strict=True)
    )
    inputs = ForecastInputs(
        today=today,
        cycles=cycles,
        billing=billing_context(bills[-1], savings_tariff),
        measured_production=fully_measured_by_day(readings, periods),
        consolidated_production=_consolidated_energy_by_day(readings, periods),
        observed_irradiation=observed,
        forecast_irradiation=forecast,
        forecast_unavailable_reason=forecast_reason,
    )
    next_bill = forecast_next_bill(inputs)
    return dataclasses.replace(
        next_bill, horizon=forecast_horizon(inputs, next_bill, cycles=history)
    )
