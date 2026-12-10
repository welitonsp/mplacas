from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from mplacas.billing.models import UtilityBill
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.intelligence.anomaly_engine import AnomalyLevel
from mplacas.intelligence.anomaly_service import analyze_recent_persisted_anomalies
from mplacas.intelligence.cycle_service import (
    CycleEnergyReading,
    _consolidated_energy_by_day,
    _usable_energy_by_day,
)
from mplacas.intelligence.energy_engine import analyze_energy_cycle
from mplacas.intelligence.integrity import first_observed_days, missing_observed_devices
from mplacas.photovoltaic.performance import (
    DailyPerformanceInput,
    DeviceDailyPerformanceInput,
    calculate_daily_performance,
)


def test_partial_device_day_excluded_from_reference_and_stale_energy_ignored() -> None:
    day = date(2026, 1, 1)
    a, b = uuid4(), uuid4()
    rows = (
        CycleEnergyReading(a, day, Decimal("5"), DataStatus.CONSOLIDATED),
        CycleEnergyReading(b, day, Decimal("5"), DataStatus.CONSOLIDATED),
        CycleEnergyReading(a, day + timedelta(days=1), Decimal("5"), DataStatus.CONSOLIDATED),
        CycleEnergyReading(b, day + timedelta(days=1), Decimal("99"), DataStatus.UNAVAILABLE),
        CycleEnergyReading(a, day + timedelta(days=2), Decimal("5"), DataStatus.CONSOLIDATED),
    )
    assert _usable_energy_by_day(rows)[day + timedelta(days=1)] == 5
    assert _consolidated_energy_by_day(rows) == {day: Decimal("10")}
    assert missing_observed_devices(rows[-1:], first_observed_days(rows), day + timedelta(days=2))


def _bill() -> UtilityBill:
    return UtilityBill(
        distributor="Synthetic",
        reference_month="2026-01",
        cycle_start=date(2026, 1, 1),
        cycle_end=date(2026, 1, 31),
        billed_days=31,
        imported_kwh=Decimal("300"),
        injected_kwh=Decimal("250"),
        compensated_kwh=Decimal("20"),
        credit_balance_kwh=Decimal("0"),
        total_amount_brl=Decimal("150"),
        tariff_with_taxes_brl_kwh=Decimal("0.8"),
    )


def test_impossible_balance_does_not_monetize_clamped_consumption() -> None:
    result = analyze_energy_cycle(bill=_bill(), cycle_production_kwh=Decimal("200"))
    assert not result.energy_balance_consistent
    assert result.estimated_savings_brl is None
    assert result.bill_without_solar_brl is None
    assert result.savings_unavailable_reason == "INCONSISTENT_ENERGY_BALANCE"
    assert any(d.code == "INCONSISTENT_ENERGY_BALANCE" for d in result.diagnostics)


def test_technical_score_is_independent_of_credit_coverage() -> None:
    result = analyze_energy_cycle(
        bill=_bill(), cycle_production_kwh=Decimal("300"), expected_production_kwh=Decimal("300")
    )
    assert result.technical_health_score == 100
    assert result.health_score < 100
    partial = analyze_energy_cycle(
        bill=_bill(), cycle_production_kwh=Decimal("300"), expected_production_kwh=Decimal("300"),
        partial_device_days=1,
    )
    assert partial.technical_health_score is None
    assert partial.estimated_savings_brl is None


def test_unavailable_numeric_energy_excluded_from_pr() -> None:
    result = calculate_daily_performance(DailyPerformanceInput(
        plant_id="synthetic", observation_date=date(2026, 1, 1),
        plant_dc_capacity_kwp=Decimal("4"), poa_irradiation_kwh_m2=Decimal("5"),
        temperature_adjusted_poa_equivalent_kwh_m2=None,
        solar_model_version="synthetic", climate_source="synthetic",
        devices=(
            DeviceDailyPerformanceInput("a", Decimal("2"), Decimal("8"), "CONSOLIDATED"),
            DeviceDailyPerformanceInput("b", Decimal("2"), Decimal("99"), "UNAVAILABLE"),
        ),
    ))
    assert result.measured_energy_kwh == 8
    assert result.performance_ratio == Decimal("0.4")
    assert result.data_quality_status == "INCOMPLETE"
    assert result.reporting_availability_ratio == Decimal("0.5")


def test_all_unavailable_rejects_pr() -> None:
    with pytest.raises(ValueError, match="measured energy"):
        calculate_daily_performance(DailyPerformanceInput(
            plant_id="synthetic", observation_date=date(2026, 1, 1),
            plant_dc_capacity_kwp=Decimal("2"), poa_irradiation_kwh_m2=Decimal("5"),
            temperature_adjusted_poa_equivalent_kwh_m2=None,
            solar_model_version="synthetic", climate_source="synthetic",
            devices=(DeviceDailyPerformanceInput("a", Decimal("2"), Decimal("99"), "UNAVAILABLE"),),
        ))


@pytest.mark.asyncio
async def test_missing_day_breaks_anomaly_streak_without_inventing_energy() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            plant = Plant(name="Synthetic INT-002", timezone="America/Sao_Paulo")
            session.add(plant)
            await session.flush()
            a = Device(plant_id=plant.id, serial_number="INT002-A")
            b = Device(plant_id=plant.id, serial_number="INT002-B")
            session.add_all([a, b])
            await session.flush()
            day = date(2026, 1, 1)
            for device, offset in ((a, 0), (b, 0), (a, 1), (a, 3), (b, 3)):
                session.add(DailyEnergy(
                    device_id=device.id, production_date=day + timedelta(days=offset),
                    energy_kwh=Decimal("1"), status=DataStatus.CONSOLIDATED,
                ))
            await session.commit()
            result = await analyze_recent_persisted_anomalies(
                session, plant_id=plant.id, expected_daily_production_kwh=Decimal("10"),
                days=4, end_date=day + timedelta(days=3),
            )
            assert result.missing_observation_dates == (day + timedelta(days=2),)
            assert result.partial_observation_dates == (day + timedelta(days=1),)
            assert result.days_analyzed == 3
            assert result.current_streak_days == 1
            assessment = result.daily[1].assessment
            assert assessment is not None
            assert assessment.level is AnomalyLevel.ATTENTION
            assert result.daily[1].yield_kwh_per_kwh_m2 is None
    finally:
        await engine.dispose()
