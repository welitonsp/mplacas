from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from mplacas.billing.models import UtilityBill
from mplacas.db.models import DataStatus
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
