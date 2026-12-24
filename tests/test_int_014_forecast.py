"""Previsão da próxima fatura (INT-014, ADR-104): motor puro e leitura da previsão."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from mplacas.billing.db_models import BillStatus, UtilityBillRecord
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.core.authorization import PlantScope
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.intelligence.cycle_service import CycleEnergyReading
from mplacas.intelligence.forecast_router import serialize_forecast
from mplacas.intelligence.forecast_service import (
    ForecastPlantNotFoundError,
    clear_forecast_cache,
    fully_measured_by_day,
    get_next_bill_forecast,
)
from datetime import date, timedelta
from decimal import Decimal

import pytest

from mplacas.climate.open_meteo import OpenMeteoProviderError
from mplacas.climate.open_meteo_forecast import (
    OpenMeteoForecastProvider,
    parse_forecast_irradiation,
)
from mplacas.intelligence.forecast import (
    BillingContext,
    ConsumptionMethod,
    ForecastInputs,
    PastCycle,
    climatology,
    expected_cycle_end,
    export_fraction,
    forecast_horizon,
    forecast_next_bill,
    grid_consumption_rates,
    quantile,
)
from mplacas.intelligence.investor_metrics import add_months

D = Decimal
SUN = D("5")  # kWh/m² por dia, constante
YIELD = D("6")  # kWh por kWh/m²


def _cycles(
    count: int, *, last_end: date = date(2026, 11, 20), days: int = 30
) -> tuple[PastCycle, ...]:
    cycles: list[PastCycle] = []
    end = last_end
    month = "2026-11"
    for _ in range(count):
        start = end - timedelta(days=days - 1)
        cycles.append(
            PastCycle(
                reference_month=month,
                cycle_start=start,
                cycle_end=end,
                imported_kwh=D("300"),
                meter_export_kwh=D("540"),
                production_kwh=D("900"),
            )
        )
        end = start - timedelta(days=1)
        month = add_months(month, -1)
    return tuple(reversed(cycles))


def _billing(**overrides: object) -> BillingContext:
    values: dict[str, object] = {
        "reference_month": "2026-11",
        "credit_balance_kwh": D("1000"),
        "credits_expiring_30d_kwh": D("0"),
        "savings_tariff_brl_kwh": D("1.00"),
        "wire_b_tariff_brl_kwh": D("0.20"),
        "public_lighting_brl": D("30.00"),
        "generation_share_percent": D("100"),
    }
    values.update(overrides)
    return BillingContext(**values)  # type: ignore[arg-type]


def _inputs(today: date = date(2026, 12, 12), **overrides: object) -> ForecastInputs:
    observed = {
        date(2024, 1, 1) + timedelta(days=i): SUN
        for i in range((today - date(2024, 1, 1)).days)
    }
    produced = {day: SUN * YIELD for day in observed if day >= date(2026, 10, 1)}
    values: dict[str, object] = {
        "today": today,
        "cycles": _cycles(14),
        "billing": _billing(),
        "measured_production": produced,
        "consolidated_production": produced,
        "observed_irradiation": observed,
        "forecast_irradiation": {},
    }
    values.update(overrides)
    return ForecastInputs(**values)  # type: ignore[arg-type]


def test_quantile_interpolates_linearly() -> None:
    values = [D(1), D(2), D(3), D(4)]
    assert quantile(values, D("0.5")) == D("2.5")
    assert quantile(values, D("0.25")) == D("1.75")
    assert quantile([D(7)], D("0.75")) == D(7)
    with pytest.raises(ValueError):
        quantile([], D("0.5"))


def test_expected_cycle_end_uses_median_interval() -> None:
    cycles = _cycles(7)
    assert expected_cycle_end(cycles) == date(2026, 11, 20) + timedelta(days=30)


def test_expected_reading_is_the_day_after_the_cycle_end() -> None:
    # Leituras de 17/06 a 16/10; a fatura fecha cada ciclo na véspera da leitura.
    readings = [
        date(2026, 6, 17),
        date(2026, 7, 17),
        date(2026, 8, 17),
        date(2026, 9, 15),
        date(2026, 10, 16),
    ]
    template = _cycles(4)
    cycles = tuple(
        replace(
            item,
            reference_month=f"{end:%Y-%m}",
            cycle_start=start,
            cycle_end=end - timedelta(days=1),
        )
        for item, start, end in zip(template, readings, readings[1:], strict=False)
    )
    result = forecast_next_bill(_inputs(cycles=cycles, today=date(2026, 10, 20)))
    # Ciclos de 31, 29 e 31 dias: 31 dias depois da leitura de 16/10.
    assert result.available, result.unavailable_reasons
    assert result.cycle_start == date(2026, 10, 16)
    assert result.cycle_days == 31
    assert result.expected_reading_date == date(2026, 11, 16)


def test_printed_next_reading_wins_over_the_median() -> None:
    cycles = _cycles(14)
    median_reading = expected_cycle_end(cycles) + timedelta(days=1)
    printed = median_reading + timedelta(days=2)
    result = forecast_next_bill(
        _inputs(cycles=(*cycles[:-1], replace(cycles[-1], next_reading_date=printed)))
    )
    assert result.available, result.unavailable_reasons
    assert result.expected_reading_date == printed
    assert result.cycle_days == (printed - cycles[-1].cycle_end).days - 1

    # Só a última fatura conta, e uma data que não vem depois do ciclo é ignorada.
    for ignored in (
        (replace(cycles[0], next_reading_date=printed), *cycles[1:]),
        (*cycles[:-1], replace(cycles[-1], next_reading_date=cycles[-1].cycle_end)),
    ):
        assert forecast_next_bill(_inputs(cycles=ignored)).expected_reading_date == median_reading


def test_printed_next_reading_does_not_stretch_the_whole_horizon() -> None:
    cycles = _cycles(14)
    interval = (expected_cycle_end(cycles) - cycles[-1].cycle_end).days
    printed = expected_cycle_end(cycles) + timedelta(days=4)
    inputs = _inputs(cycles=(*cycles[:-1], replace(cycles[-1], next_reading_date=printed)))
    horizon = forecast_horizon(inputs, forecast_next_bill(inputs))
    assert horizon.available, horizon.unavailable_reasons
    assert horizon.cycles[0].cycle_days == interval + 3
    assert {cycle.cycle_days for cycle in horizon.cycles[1:]} == {interval}


def test_export_fraction_from_recent_measured_cycles() -> None:
    fraction, count = export_fraction(_cycles(5))
    assert fraction == D("0.6000")
    assert count == 3


def test_export_fraction_skips_estimated_cycles() -> None:
    cycles = tuple(
        replace(c, production_kwh=None) for c in _cycles(4)
    )
    assert export_fraction(cycles) == (None, 0)


def _real_cycles() -> tuple[PastCycle, ...]:
    """Datas e consumo das faturas de set/2025 a nov/2026 da usina de referência."""
    bills = (
        ("2025-09", date(2025, 8, 15), date(2025, 9, 14), "99"),
        ("2025-10", date(2025, 9, 15), date(2025, 10, 14), "296"),
        ("2025-11", date(2025, 10, 15), date(2025, 11, 16), "334"),
        ("2025-12", date(2025, 11, 17), date(2025, 12, 16), "279"),
        ("2026-06", date(2026, 5, 18), date(2026, 6, 16), "278"),
        ("2026-07", date(2026, 6, 17), date(2026, 7, 16), "265"),
        ("2026-08", date(2026, 7, 17), date(2026, 8, 16), "241"),
        ("2026-09", date(2026, 8, 17), date(2026, 9, 14), "221"),
        ("2026-10", date(2026, 9, 15), date(2026, 10, 15), "338"),
        ("2026-11", date(2026, 10, 16), date(2026, 11, 15), "221"),
    )
    return tuple(
        PastCycle(month, start, end, D(kwh), None, None) for month, start, end, kwh in bills
    )


def test_consumption_is_the_average_of_the_last_six_bills() -> None:
    method, low, likely, high = grid_consumption_rates(_real_cycles())
    assert method is ConsumptionMethod.RECENT_AVERAGE
    # 1.564 kWh em 182 dias. A regra V1 dava 10,28 kWh/dia (319 no ciclo) e a
    # fatura de dez/2026 veio com 187.
    assert likely == D("1564") / D("182")
    assert low == D("221") / D("31")
    assert high == D("338") / D("31")


def test_consumption_ignores_bills_older_than_six_cycles() -> None:
    cycles = _cycles(15)
    noisy = tuple(replace(c, imported_kwh=D("9000")) for c in cycles[:-6]) + cycles[-6:]
    assert grid_consumption_rates(noisy) == grid_consumption_rates(cycles)


def test_consumption_with_few_bills_uses_what_exists() -> None:
    method, low, likely, high = grid_consumption_rates(_cycles(4))
    assert method is ConsumptionMethod.RECENT_AVERAGE
    assert low == likely == high == D("10")


def test_climatology_needs_enough_samples() -> None:
    observed = {date(2025, 12, 10) + timedelta(days=i): D(i) for i in range(5)}
    assert climatology(observed, date(2026, 12, 12)) is None
    full = {date(2025, 12, 1) + timedelta(days=i): SUN for i in range(30)}
    assert climatology(full, date(2026, 12, 12)) == (SUN, SUN, SUN)


def test_forecast_happy_path_balances_credits() -> None:
    result = forecast_next_bill(_inputs())
    assert result.available
    assert result.reference_month == "2026-12"
    assert result.cycle_start == date(2026, 11, 21)
    assert result.expected_reading_date == date(2026, 12, 21)
    assert result.cycle_days == 30
    assert result.yield_kwh_per_kwh_m2 == D("6.0000")
    assert result.export_fraction == D("0.6000")
    sources = dict(result.days_by_source)
    assert sources["MEASURED"] == 21
    assert sources["CLIMATOLOGY"] == 9
    likely = result.likely
    assert likely is not None
    # 30 dias × 5 × 6 = 900 kWh produzidos; 540 enviados; 300 puxados.
    assert likely.production_kwh == D("900.000")
    assert likely.injected_kwh == D("540.000")
    assert likely.grid_consumption_kwh == D("300.000")
    assert likely.compensated_kwh == D("300.000")
    assert likely.credit_balance_end_kwh == D("1240.000")
    assert likely.shortfall_kwh == D("0.000")
    # Fio B sobre o compensado + iluminação: 300 × 0,20 + 30.
    assert likely.bill_estimate_brl == D("90.00")
    assert result.bill_estimate_unavailable_reason is None
    assert result.warnings == ()


def test_forecast_shortfall_charges_full_tariff() -> None:
    result = forecast_next_bill(_inputs(billing=_billing(credit_balance_kwh=D("0"))))
    likely = result.likely
    assert likely is not None
    # 540 compensados (o que entrou), 300 puxados: sem falta.
    assert likely.shortfall_kwh == D("0.000")
    heavy = list(_cycles(14))
    heavy = [replace(c, imported_kwh=D("900")) for c in heavy]
    result = forecast_next_bill(
        _inputs(cycles=tuple(heavy), billing=_billing(credit_balance_kwh=D("0")))
    )
    likely = result.likely
    assert likely is not None
    assert likely.compensated_kwh == D("540.000")
    assert likely.shortfall_kwh == D("360.000")
    assert likely.credit_balance_end_kwh == D("0.000")
    # 360 × 1,00 + 540 × 0,20 + 30.
    assert likely.bill_estimate_brl == D("498.00")


def test_forecast_uses_weather_forecast_for_future_days() -> None:
    forecast = {date(2026, 12, 12) + timedelta(days=i): D("4") for i in range(16)}
    result = forecast_next_bill(_inputs(forecast_irradiation=forecast))
    sources = dict(result.days_by_source)
    assert sources["FORECAST_WEATHER"] == 9
    assert sources["CLIMATOLOGY"] == 0
    likely = result.likely
    assert likely is not None
    # 21 dias medidos (30 kWh) + 9 dias × 4 × 6.
    assert likely.production_kwh == D("846.000")


def test_scenarios_are_ordered() -> None:
    observed = {
        date(2024, 1, 1) + timedelta(days=i): D(3 + (i % 5))
        for i in range((date(2026, 12, 12) - date(2024, 1, 1)).days)
    }
    produced = {
        day: value * (YIELD + D(day.day % 3) / 10)
        for day, value in observed.items()
        if day >= date(2026, 10, 1)
    }
    result = forecast_next_bill(
        _inputs(
            observed_irradiation=observed,
            measured_production=produced,
            consolidated_production=produced,
        )
    )
    assert result.pessimistic and result.likely and result.optimistic
    assert result.pessimistic.production_kwh <= result.likely.production_kwh
    assert result.likely.production_kwh <= result.optimistic.production_kwh
    assert (
        result.pessimistic.credit_balance_end_kwh
        <= result.likely.credit_balance_end_kwh
        <= result.optimistic.credit_balance_end_kwh
    )


def test_forecast_unavailable_without_enough_bills() -> None:
    result = forecast_next_bill(_inputs(cycles=_cycles(2)))
    assert not result.available
    assert result.unavailable_reasons == ("INSUFFICIENT_BILLS",)
    assert forecast_next_bill(_inputs(billing=None)).unavailable_reasons == (
        "INSUFFICIENT_BILLS",
    )


def test_forecast_unavailable_when_latest_bill_missing() -> None:
    result = forecast_next_bill(_inputs(today=date(2027, 1, 10)))
    assert result.unavailable_reasons == ("LATEST_BILL_MISSING",)


def test_forecast_warns_when_reading_passed() -> None:
    result = forecast_next_bill(_inputs(today=date(2026, 12, 25)))
    assert result.available
    assert "EXPECTED_READING_PASSED" in result.warnings


def test_forecast_does_not_warn_on_the_reading_day() -> None:
    assert "EXPECTED_READING_PASSED" not in forecast_next_bill(
        _inputs(today=date(2026, 12, 21))
    ).warnings
    assert "EXPECTED_READING_PASSED" in forecast_next_bill(
        _inputs(today=date(2026, 12, 22))
    ).warnings


def test_forecast_unavailable_without_yield_reference() -> None:
    result = forecast_next_bill(_inputs(consolidated_production={}))
    assert result.unavailable_reasons == ("INSUFFICIENT_YIELD_REFERENCE",)


def test_forecast_unavailable_without_weather() -> None:
    observed = {date(2026, 11, 1) + timedelta(days=i): SUN for i in range(3)}
    result = forecast_next_bill(
        _inputs(observed_irradiation=observed, consolidated_production={}, measured_production={})
    )
    assert not result.available


def test_bill_estimate_needs_tariff() -> None:
    result = forecast_next_bill(_inputs(billing=_billing(savings_tariff_brl_kwh=None)))
    assert result.available
    assert result.bill_estimate_unavailable_reason == "TARIFF_MISSING"
    assert result.likely is not None
    assert result.likely.bill_estimate_brl is None


def test_wire_b_adjusts_on_year_change() -> None:
    cycles = _cycles(14, last_end=date(2026, 12, 18))
    cycles = tuple(
        replace(c, reference_month=add_months(c.reference_month, 1)) for c in cycles
    )
    result = forecast_next_bill(
        _inputs(
            today=date(2026, 12, 30), cycles=cycles, billing=_billing(reference_month="2026-12")
        )
    )
    assert result.available
    assert "WIRE_B_SHARE_ADJUSTED" in result.warnings
    # 0,20 ÷ 60 % × 75 %.
    assert result.wire_b_tariff_used_brl_kwh == D("0.250000")


@pytest.mark.parametrize("share", [None, D("60")])
def test_credits_need_confirmed_full_share(share: Decimal | None) -> None:
    result = forecast_next_bill(_inputs(billing=_billing(generation_share_percent=share)))
    assert not result.available
    assert result.unavailable_reasons == ("SHARE_NOT_CONFIRMED",)


def test_recent_rateio_blocks_credit_forecast() -> None:
    cycles = list(_cycles(14))
    cycles[-2] = replace(cycles[-2], generation_share_percent=D("50"))
    result = forecast_next_bill(_inputs(cycles=tuple(cycles)))
    assert result.unavailable_reasons == ("SHARE_NOT_CONFIRMED",)


def test_credits_expiring_warning() -> None:
    result = forecast_next_bill(_inputs(billing=_billing(credits_expiring_30d_kwh=D("50"))))
    assert "CREDITS_EXPIRING" in result.warnings


def _payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "daily_units": {"time": "iso8601", "shortwave_radiation_sum": "MJ/m²"},
        "daily": {
            "time": ["2026-12-12", "2026-12-13", "2026-12-14"],
            "shortwave_radiation_sum": [18.0, None, 21.6],
        },
    }
    payload.update(overrides)
    return payload


def test_parse_forecast_converts_to_kwh_and_skips_null() -> None:
    result = parse_forecast_irradiation(_payload())
    assert result == {date(2026, 12, 12): D("5"), date(2026, 12, 14): D("6")}


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"error": True, "reason": "x"},
        {"daily": {}},
        _payload(daily_units={"shortwave_radiation_sum": "W/m²"}),
        _payload(daily={"time": ["2026-12-12"], "shortwave_radiation_sum": [1, 2]}),
        _payload(daily={"time": ["2026-12-12"], "shortwave_radiation_sum": [-1]}),
        _payload(daily={"time": ["ontem"], "shortwave_radiation_sum": [1]}),
    ],
)
def test_parse_forecast_rejects_bad_payloads(payload: object) -> None:
    with pytest.raises(OpenMeteoProviderError):
        parse_forecast_irradiation(payload)


async def test_provider_requests_only_radiation() -> None:
    import httpx

    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        seen["host"] = request.url.host
        return httpx.Response(200, json=_payload())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoForecastProvider(client=client)
        result = await provider.daily_irradiation(latitude=-16.0, longitude=-49.0)
    assert seen["host"] == "api.open-meteo.com"
    assert seen["daily"] == "shortwave_radiation_sum"
    assert seen["forecast_days"] == "16"
    assert seen["past_days"] == "7"
    assert len(result) == 2


async def test_provider_validates_ranges() -> None:
    provider = OpenMeteoForecastProvider()
    with pytest.raises(ValueError):
        await provider.daily_irradiation(latitude=0, longitude=0, forecast_days=17)
    with pytest.raises(ValueError):
        await provider.daily_irradiation(latitude=0, longitude=0, past_days=93)


# --- Montagem a partir do banco e rota ------------------------------------
TODAY = date(2026, 7, 12)


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    clear_forecast_cache()


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as active:
        yield active
    await engine.dispose()


def _bill(plant_id: uuid.UUID, month: str, n: int) -> UtilityBillRecord:
    year, m = (int(x) for x in month.split("-"))
    start = date(year, m, 1)
    end = date(year + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return UtilityBillRecord(
        plant_id=plant_id,
        distributor="EQUATORIAL_GO",
        reference_month=month,
        cycle_start=start,
        cycle_end=end,
        billed_days=(end - start).days + 1,
        imported_kwh=Decimal("200"),
        injected_kwh=Decimal("150"),
        compensated_kwh=Decimal("150"),
        credit_balance_kwh=Decimal("500"),
        total_amount_brl=Decimal("90.00"),
        public_lighting_brl=Decimal("30.21"),
        tariff_with_taxes_brl_kwh=Decimal("0.950000"),
        tariff_without_taxes_brl_kwh=Decimal("0.700000"),
        wire_b_tariff_brl_kwh=Decimal("0.120000"),
        generation_cycle_kwh=Decimal("300"),
        generation_share_percent=Decimal("100"),
        status=BillStatus.CONFIRMED,
        source_hash=str(n % 10) * 63 + chr(97 + n),
        reviewed_at=datetime(2026, 7, 1, tzinfo=UTC),
    )


async def _plant(session: AsyncSession) -> Plant:
    plant = Plant(
        name="Previsão",
        commissioned_on=date(2025, 1, 1),
        latitude=Decimal("-16.680000"),
        longitude=Decimal("-49.250000"),
    )
    session.add(plant)
    await session.flush()
    device = Device(plant_id=plant.id, serial_number="FC-001")
    session.add(device)
    await session.flush()
    day = date(2025, 1, 1)
    while day <= TODAY - timedelta(days=2):
        session.add(
            DailyClimateObservationRecord(
                plant_id=plant.id, observation_date=day, irradiation_kwh_m2=SUN, source="OPEN_METEO"
            )
        )
        if day >= date(2026, 1, 1):
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=day,
                    energy_kwh=SUN * Decimal("3"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
        day += timedelta(days=1)
    months = [add_months("2025-08", i) for i in range(11)]
    session.add_all([_bill(plant.id, month, i) for i, month in enumerate(months)])
    await session.commit()
    return plant


async def _weather(latitude: float, longitude: float) -> dict[date, Decimal]:
    assert latitude == pytest.approx(-16.68)
    return {TODAY - timedelta(days=1) + timedelta(days=i): D("4") for i in range(16)}


async def test_forecast_from_database_is_read_only(session: AsyncSession) -> None:
    plant = await _plant(session)
    bills_before = await session.scalar(select(func.count(UtilityBillRecord.id)))

    forecast = await get_next_bill_forecast(
        session, plant_id=plant.id, today=TODAY, weather=_weather
    )

    assert forecast.available, forecast.unavailable_reasons
    assert forecast.reference_month == "2026-07"
    assert forecast.cycle_start == date(2026, 7, 1)
    assert forecast.expected_reading_date == date(2026, 8, 1)
    sources = dict(forecast.days_by_source)
    assert sources["MEASURED"] == 10
    assert sources["FORECAST_WEATHER"] == 16
    assert sources["CLIMATOLOGY"] == 5
    assert forecast.yield_kwh_per_kwh_m2 == D("3.0000")
    # Fração enviada: 300 do medidor ÷ 465 ou 450 produzidos por mês.
    assert forecast.export_fraction is not None
    assert D("0.6") < forecast.export_fraction < D("0.7")
    assert forecast.consumption_method == "RECENT_AVERAGE"
    likely = forecast.likely
    assert likely is not None
    # 10 × 15 + 16 × 4 × 3 + 5 × 5 × 3.
    assert likely.production_kwh == D("417.000")
    assert likely.bill_estimate_brl is not None
    assert forecast.credit_balance_start_kwh == D("500")
    assert await session.scalar(select(func.count(UtilityBillRecord.id))) == bills_before

    payload = serialize_forecast(forecast)
    assert payload["nature"] == "ESTIMATED"
    assert payload["weather_attribution"]["name"] == "Open-Meteo"
    assert payload["scenarios"]["likely"]["production_kwh"] == "417.000"


async def test_forecast_from_database_carries_the_twelve_month_horizon(
    session: AsyncSession,
) -> None:
    plant = await _plant(session)

    forecast = await get_next_bill_forecast(
        session, plant_id=plant.id, today=TODAY, weather=_weather
    )

    horizon = forecast.horizon
    assert horizon is not None
    assert horizon.available, horizon.unavailable_reasons
    assert len(horizon.cycles) == 12
    first = horizon.cycles[0]
    assert first.is_next_bill
    assert first.likely == forecast.likely
    assert [c.reference_month for c in horizon.cycles][-1] == "2027-06"
    by_month = {cycle.reference_month: cycle for cycle in horizon.cycles}
    # Ciclos de 2026 inteiramente medidos dão a fração do mesmo mês em 2027;
    # os de 2025 não têm leitura do inversor no banco.
    assert by_month["2027-03"].export_method == "SAME_MONTH_LAST_YEAR"
    assert by_month["2026-09"].export_method == "RECENT_CYCLES"
    # Depois da próxima fatura, só o normal: 5 kWh/m² × 3 por dia.
    october = by_month["2026-10"]
    assert october.likely.production_kwh == D(15 * october.cycle_days)
    payload = serialize_forecast(forecast)
    assert payload["horizon"]["available"] is True
    assert len(payload["horizon"]["cycles"]) == 12


async def test_forecast_survives_weather_failure(session: AsyncSession) -> None:
    plant = await _plant(session)

    async def broken(latitude: float, longitude: float) -> dict[date, Decimal]:
        raise OpenMeteoProviderError("down")

    forecast = await get_next_bill_forecast(session, plant_id=plant.id, today=TODAY, weather=broken)
    assert forecast.available
    assert "WEATHER_FORECAST_UNAVAILABLE" in forecast.warnings
    assert dict(forecast.days_by_source)["CLIMATOLOGY"] == 21

    forecast = await get_next_bill_forecast(session, plant_id=plant.id, today=TODAY, weather=None)
    assert "WEATHER_FORECAST_UNAVAILABLE" in forecast.warnings


async def test_weather_forecast_is_cached(session: AsyncSession) -> None:
    plant = await _plant(session)
    calls = 0

    async def counting(latitude: float, longitude: float) -> dict[date, Decimal]:
        nonlocal calls
        calls += 1
        return await _weather(latitude, longitude)

    for _ in range(3):
        await get_next_bill_forecast(session, plant_id=plant.id, today=TODAY, weather=counting)
    assert calls == 1


async def test_forecast_scope_and_empty_plant(session: AsyncSession) -> None:
    plant = await _plant(session)
    with pytest.raises(ForecastPlantNotFoundError):
        await get_next_bill_forecast(
            session,
            plant_id=plant.id,
            today=TODAY,
            weather=None,
            plant_scope=PlantScope.restricted([uuid.uuid4()]),
        )
    with pytest.raises(ForecastPlantNotFoundError):
        await get_next_bill_forecast(session, plant_id=uuid.uuid4(), today=TODAY, weather=None)
    empty = Plant(name="Sem faturas")
    session.add(empty)
    await session.commit()
    forecast = await get_next_bill_forecast(session, plant_id=empty.id, today=TODAY, weather=None)
    assert forecast.unavailable_reasons == ("INSUFFICIENT_BILLS",)


async def test_rebilled_month_counts_once_and_the_newest_bill_wins(
    session: AsyncSession,
) -> None:
    plant = await _plant(session)
    original = (
        await session.scalars(
            select(UtilityBillRecord).where(UtilityBillRecord.reference_month == "2026-06")
        )
    ).one()
    original.created_at = datetime(2026, 7, 1, tzinfo=UTC)
    # Refaturamento de junho: ciclo mais curto e saldo diferente, entrou depois.
    rebill = _bill(plant.id, "2026-06", 20)
    rebill.cycle_end = date(2026, 6, 28)
    rebill.billed_days = 28
    rebill.credit_balance_kwh = Decimal("700")
    rebill.created_at = datetime(2026, 7, 5, tzinfo=UTC)
    session.add(rebill)
    await session.commit()

    forecast = await get_next_bill_forecast(
        session, plant_id=plant.id, today=TODAY, weather=_weather
    )

    assert forecast.available
    assert forecast.reference_month == "2026-07"
    assert forecast.cycle_start == date(2026, 6, 29)
    assert forecast.credit_balance_start_kwh == D("700")


def test_partial_device_day_is_not_measured() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    day = date(2026, 7, 1)
    rows = [
        CycleEnergyReading(first, day - timedelta(days=1), D("10"), DataStatus.CONSOLIDATED),
        CycleEnergyReading(second, day - timedelta(days=1), D("10"), DataStatus.CONSOLIDATED),
        CycleEnergyReading(first, day, D("10"), DataStatus.CONSOLIDATED),
        CycleEnergyReading(first, day + timedelta(days=1), D("10"), DataStatus.PROVISIONAL),
        CycleEnergyReading(second, day + timedelta(days=1), D("10"), DataStatus.PROVISIONAL),
    ]
    result = fully_measured_by_day(rows, ())
    assert result == {day - timedelta(days=1): D("20"), day + timedelta(days=1): D("20")}


def test_forecast_route_is_tenant_scoped_and_not_cached(monkeypatch) -> None:
    import asyncio

    from fastapi.testclient import TestClient

    import mplacas.db.session as db_session
    import mplacas.intelligence.forecast_router as forecast_router
    from mplacas.core.config import get_settings
    from mplacas.core.jwt import encode_access_token
    from mplacas.core.security import OperationsRole
    from mplacas.main import app
    from mplacas.organizations.db_models import OrganizationRecord

    monkeypatch.setenv("MPLACAS_JWT_SECRET", "test-jwt-secret-at-least-32-bytes-long")
    get_settings.cache_clear()
    plant_id = uuid.UUID("00000000-0000-0000-0000-0000000000f1")

    async def seed():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        org_a, org_b = uuid.uuid4(), uuid.uuid4()
        async with factory() as db:
            db.add_all(
                [
                    OrganizationRecord(id=org_a, name="A", slug=f"a-{org_a.hex[:8]}", active=True),
                    OrganizationRecord(id=org_b, name="B", slug=f"b-{org_b.hex[:8]}", active=True),
                    Plant(id=plant_id, organization_id=org_a, name="Casa"),
                ]
            )
            await db.commit()
        return factory, engine, org_a, org_b

    factory, engine, org_a, org_b = asyncio.run(seed())
    monkeypatch.setattr(db_session, "SessionFactory", factory)
    monkeypatch.setattr(forecast_router, "SessionFactory", factory)
    # Nenhuma chamada de rede em teste.
    monkeypatch.setattr(forecast_router, "weather_fetcher", lambda: None)
    token_a = encode_access_token(uuid.uuid4(), org_a, OperationsRole.READ.value)
    token_b = encode_access_token(uuid.uuid4(), org_b, OperationsRole.ADMIN.value)

    with TestClient(app) as client:
        own = client.get(
            f"/energy/forecast/latest?plant_id={plant_id}",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        foreign = client.get(
            f"/energy/forecast/latest?plant_id={plant_id}",
            headers={"Authorization": f"Bearer {token_b}"},
        )
        anonymous = client.get(f"/energy/forecast/latest?plant_id={plant_id}")

    asyncio.run(engine.dispose())
    get_settings.cache_clear()
    assert own.status_code == 200
    assert own.headers["cache-control"] == "no-store"
    body = own.json()
    assert body["model_version"] == "INT_014_FORECAST_V3"
    assert body["available"] is False
    assert body["unavailable_reasons"] == ["INSUFFICIENT_BILLS"]
    assert body["weather_attribution"]["license"] == "CC BY 4.0"
    assert foreign.status_code == 404
    assert anonymous.status_code == 401


def test_weather_fetcher_respects_egress_allowlist(monkeypatch) -> None:
    import mplacas.intelligence.forecast_router as forecast_router
    from mplacas.core.config import get_settings

    get_settings.cache_clear()
    assert forecast_router.weather_fetcher() is not None
    monkeypatch.setenv("MPLACAS_EXTERNAL_HTTP_ALLOWED_HOSTS", "api.nepviewer.net")
    get_settings.cache_clear()
    assert forecast_router.weather_fetcher() is None
    get_settings.cache_clear()


# --- Etapa 6: previsão guardada pelo job diário --------------------------------


async def test_snapshot_is_recorded_once_per_day(session: AsyncSession) -> None:
    from mplacas.db.models import NextBillForecastSnapshot
    from mplacas.intelligence.forecast_snapshot import record_next_bill_forecast

    plant = await _plant(session)

    assert await record_next_bill_forecast(
        session, plant_id=plant.id, today=TODAY, weather=_weather
    )
    await session.commit()
    row = (await session.scalars(select(NextBillForecastSnapshot))).one()
    assert row.plant_id == plant.id
    assert row.forecast_date == TODAY
    assert row.available is True
    assert row.reference_month == "2026-07"
    assert row.expected_reading_date == date(2026, 8, 1)
    assert row.likely_production_kwh == D("417.000")
    assert row.likely_bill_estimate_brl is not None
    assert row.payload["scenarios"]["likely"]["production_kwh"] == "417.000"
    assert row.payload["nature"] == "ESTIMATED"
    assert row.payload["horizon"]["model_version"] == "INT_014_HORIZON_V2"

    # Segunda gravação no mesmo dia não reescreve a primeira.
    async def other(latitude: float, longitude: float) -> dict[date, Decimal]:
        return {TODAY + timedelta(days=i): D("1") for i in range(16)}

    clear_forecast_cache()
    assert not await record_next_bill_forecast(
        session, plant_id=plant.id, today=TODAY, weather=other
    )
    await session.commit()
    rows = (await session.scalars(select(NextBillForecastSnapshot))).all()
    assert len(rows) == 1
    assert rows[0].likely_production_kwh == D("417.000")

    # Outro dia vira outra linha.
    assert await record_next_bill_forecast(
        session, plant_id=plant.id, today=TODAY + timedelta(days=1), weather=_weather
    )
    await session.commit()
    assert await session.scalar(select(func.count(NextBillForecastSnapshot.id))) == 2


async def test_snapshot_keeps_unavailable_forecast(session: AsyncSession) -> None:
    from mplacas.db.models import NextBillForecastSnapshot
    from mplacas.intelligence.forecast_snapshot import record_next_bill_forecast

    empty = Plant(name="Sem faturas")
    session.add(empty)
    await session.commit()

    assert await record_next_bill_forecast(
        session, plant_id=empty.id, today=TODAY, weather=None
    )
    await session.commit()
    row = (await session.scalars(select(NextBillForecastSnapshot))).one()
    assert row.available is False
    assert row.likely_production_kwh is None
    assert row.payload["unavailable_reasons"] == ["INSUFFICIENT_BILLS"]
