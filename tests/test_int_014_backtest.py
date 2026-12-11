"""INT-014: retrospective validation engine and plant-level service."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mplacas.billing.db_models import BillStatus, UtilityBillRecord
from mplacas.billing.models import UtilityBill
from mplacas.billing.read_repository import ConfirmedBill
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.core.authorization import PlantScope
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.intelligence.backtest import (
    BacktestPeriod,
    ExclusionReason,
    RealizedSaving,
    SeriesNature,
    Tendency,
    accuracy,
    complete_daily_production,
    simulate_cycle_production,
    simulate_savings,
)
from mplacas.intelligence.backtest_router import serialize_backtest
from mplacas.intelligence.backtest_service import (
    NO_FORECAST_METHOD,
    BacktestPlantNotFoundError,
    get_plant_backtest,
)
from mplacas.intelligence.cycle_service import CycleEnergyReading, CycleInputs
from mplacas.reports.db_models import MonthlyReportSnapshotRecord
from mplacas.reports.snapshot import materialize_monthly_report_snapshot

DEVICE_A = uuid.UUID(int=1)
DEVICE_B = uuid.UUID(int=2)


def _period(predicted: str, actual: str) -> BacktestPeriod:
    return BacktestPeriod(
        reference_month="2026-01",
        bill_id=None,
        predicted=Decimal(predicted),
        actual=Decimal(actual),
        included=True,
        exclusion_reason=None,
    )


def test_accuracy_metrics_match_hand_calculation() -> None:
    # errors: +10, -10, +100 (the last actual is zero)
    periods = (_period("110", "100"), _period("90", "100"), _period("100", "0"))

    metrics = accuracy(periods, quantum=Decimal("0.001"))

    assert metrics.valid_periods == 3
    assert metrics.mae == Decimal("40.000")
    assert metrics.rmse == Decimal("58.310")  # sqrt(10200 / 3)
    assert metrics.mape_percent == Decimal("10.00")  # zero actual skipped, not divided
    assert metrics.mape_zero_actual_excluded == 1
    assert metrics.wape_percent == Decimal("60.00")  # 120 / 200
    assert metrics.bias == Decimal("33.333")
    assert metrics.bias_percent == Decimal("50.00")
    assert metrics.tendency is Tendency.OVERESTIMATES


@pytest.mark.parametrize(
    ("periods", "tendency"),
    [
        ((_period("99", "100"), _period("101", "100"), _period("100.5", "100")), Tendency.BALANCED),
        (
            (_period("80", "100"), _period("90", "100"), _period("95", "100")),
            Tendency.UNDERESTIMATES,
        ),
        ((_period("150", "100"), _period("140", "100")), Tendency.INSUFFICIENT_DATA),
        ((), Tendency.INSUFFICIENT_DATA),
    ],
)
def test_tendency(periods: tuple[BacktestPeriod, ...], tendency: Tendency) -> None:
    assert accuracy(periods, quantum=Decimal("0.01")).tendency is tendency


def test_excluded_periods_never_enter_the_statistics() -> None:
    excluded = replace(
        _period("1000", "1"), included=False, exclusion_reason=ExclusionReason.NO_ACTUAL
    )

    metrics = accuracy((_period("110", "100"), excluded), quantum=Decimal("0.01"))

    assert metrics.valid_periods == 1
    assert metrics.mae == Decimal("10.00")


def test_all_zero_actuals_have_no_percent_metrics() -> None:
    metrics = accuracy((_period("5", "0"),), quantum=Decimal("0.01"))

    assert metrics.mape_percent is None
    assert metrics.wape_percent is None
    assert metrics.bias_percent is None


def _inputs(
    *,
    cycle_start: date,
    cycle_end: date,
    readings: list[CycleEnergyReading],
    irradiation: dict[date, Decimal],
) -> CycleInputs:
    bill = UtilityBill(
        distributor="EQUATORIAL_GO",
        reference_month=cycle_end.strftime("%Y-%m"),
        cycle_start=cycle_start,
        cycle_end=cycle_end,
        billed_days=(cycle_end - cycle_start).days + 1,
        imported_kwh=Decimal("100"),
        injected_kwh=Decimal("50"),
        compensated_kwh=Decimal("50"),
        credit_balance_kwh=Decimal("0"),
        total_amount_brl=Decimal("80"),
        public_lighting_brl=Decimal("10"),
    )
    return CycleInputs(
        confirmed_bill=ConfirmedBill(id=uuid.UUID(int=99), plant_id=uuid.UUID(int=98), bill=bill),
        readings=tuple(readings),
        irradiation=tuple(sorted(irradiation.items())),
        full_tariff=None,
    )


def _daily(start: date, days: int, kwh_per_irradiation: Decimal = Decimal("4")):
    readings = []
    irradiation = {}
    for offset in range(days):
        day = start + timedelta(days=offset)
        sun = Decimal("5") + Decimal(offset % 3)
        irradiation[day] = sun
        readings.append(
            CycleEnergyReading(DEVICE_A, day, sun * kwh_per_irradiation, DataStatus.CONSOLIDATED)
        )
    return readings, irradiation


def test_production_prediction_uses_only_earlier_days() -> None:
    target = date(2026, 3, 1)
    readings, irradiation = _daily(target - timedelta(days=30), 31)
    base = _inputs(cycle_start=target, cycle_end=target, readings=readings, irradiation=irradiation)

    # Days after the cycle exist in the input window: they must not matter.
    future, future_sun = _daily(target + timedelta(days=1), 10, kwh_per_irradiation=Decimal("40"))
    with_future = _inputs(
        cycle_start=target,
        cycle_end=target,
        readings=readings + future,
        irradiation={**irradiation, **future_sun},
    )
    # The day itself changes the actual, never the prediction.
    changed_day = [
        replace(r, energy_kwh=Decimal("1")) if r.production_date == target else r for r in readings
    ]
    with_changed_day = _inputs(
        cycle_start=target, cycle_end=target, readings=changed_day, irradiation=irradiation
    )

    original = simulate_cycle_production(base)
    assert original.predicted == original.actual  # constant yield is reproduced exactly
    assert simulate_cycle_production(with_future).predicted == original.predicted
    changed = simulate_cycle_production(with_changed_day)
    assert changed.predicted == original.predicted
    assert changed.actual == Decimal("1.000")
    assert original.reference_count == 30


def test_partial_and_duplicate_days_are_not_measurements() -> None:
    day = date(2026, 3, 1)
    readings = [
        # both devices observed before, so both are expected on `day`
        CycleEnergyReading(
            DEVICE_A, day - timedelta(days=1), Decimal("10"), DataStatus.CONSOLIDATED
        ),
        CycleEnergyReading(
            DEVICE_B, day - timedelta(days=1), Decimal("10"), DataStatus.CONSOLIDATED
        ),
        CycleEnergyReading(DEVICE_A, day, Decimal("10"), DataStatus.CONSOLIDATED),  # B missing
        CycleEnergyReading(
            DEVICE_A, day + timedelta(days=1), Decimal("10"), DataStatus.CONSOLIDATED
        ),
        CycleEnergyReading(
            DEVICE_B, day + timedelta(days=1), Decimal("10"), DataStatus.PROVISIONAL
        ),
    ]
    inputs = _inputs(cycle_start=day, cycle_end=day, readings=readings, irradiation={})

    complete = complete_daily_production(inputs)

    assert complete == {day - timedelta(days=1): Decimal("20")}


def test_cycle_without_enough_history_has_no_prediction() -> None:
    target = date(2026, 3, 1)
    readings, irradiation = _daily(target - timedelta(days=3), 4)  # only 3 earlier days
    inputs = _inputs(
        cycle_start=target, cycle_end=target, readings=readings, irradiation=irradiation
    )

    period = simulate_cycle_production(inputs)

    assert period.included is False
    assert period.exclusion_reason is ExclusionReason.NO_PREDICTION
    assert period.predicted is None


def test_low_day_coverage_is_reported_but_excluded() -> None:
    start = date(2026, 3, 1)
    readings, irradiation = _daily(start - timedelta(days=30), 31)  # history + only day 1
    inputs = _inputs(
        cycle_start=start,
        cycle_end=start + timedelta(days=9),
        readings=readings,
        irradiation=irradiation,
    )

    period = simulate_cycle_production(inputs)

    assert period.evaluated_days == 1
    assert period.cycle_days == 10
    assert period.included is False
    assert period.exclusion_reason is ExclusionReason.LOW_DAY_COVERAGE


def _saving(month: str, value: str | None, *, counts: bool = True) -> RealizedSaving:
    return RealizedSaving(
        reference_month=month,
        bill_id=uuid.uuid4(),
        value=None if value is None else Decimal(value),
        counts=counts,
    )


def test_savings_prediction_is_the_prior_recent_average() -> None:
    realized = (
        _saving("2025-01", "999", counts=False),  # commissioning month
        _saving("2025-02", "100"),
        _saving("2025-03", "200"),
        _saving("2025-04", None),  # report without savings
        _saving("2025-05", "150"),
    )

    periods = {p.reference_month: p for p in simulate_savings(realized)}

    assert periods["2025-01"].exclusion_reason is ExclusionReason.COMMISSIONING_MONTH
    assert periods["2025-02"].exclusion_reason is ExclusionReason.NO_PREDICTION
    assert periods["2025-03"].predicted == Decimal("100.00")
    assert periods["2025-04"].exclusion_reason is ExclusionReason.NO_ACTUAL
    assert periods["2025-05"].predicted == Decimal("150.00")  # (100 + 200) / 2, never 999
    assert periods["2025-05"].reference_count == 2
    assert periods["2025-05"].error == Decimal("0.00")


def test_savings_prediction_ignores_later_cycles_and_old_ones() -> None:
    history = [_saving(f"2024-{month:02d}", "100") for month in range(1, 13)]
    base = (*history, _saving("2025-01", "300"), _saving("2025-02", "500"))
    changed_future = (*history, _saving("2025-01", "300"), _saving("2025-02", "9000"))

    january = next(p for p in simulate_savings(base) if p.reference_month == "2025-01")
    february = next(p for p in simulate_savings(base) if p.reference_month == "2025-02")

    assert january.predicted == Decimal("100.00")
    assert (
        next(
            p for p in simulate_savings(changed_future) if p.reference_month == "2025-01"
        ).predicted
        == january.predicted
    )
    # 12-month window ending at 2025-01: 2024-02..2025-01 (2024-01 drops out).
    assert february.reference_count == 12
    assert february.predicted == Decimal("116.67")


# --------------------------------------------------------------------------
# Service: real tables, canonical filters, immutable reports, scope.
# --------------------------------------------------------------------------


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as active:
        yield active
    await engine.dispose()


def _record(plant_id: uuid.UUID, month: str, start: date, end: date, n: int) -> UtilityBillRecord:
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
        credit_balance_kwh=Decimal("10"),
        total_amount_brl=Decimal("90.00"),
        public_lighting_brl=Decimal("30.21"),
        tariff_with_taxes_brl_kwh=Decimal("0.950000"),
        tariff_without_taxes_brl_kwh=Decimal("0.700000"),
        wire_b_tariff_brl_kwh=Decimal("0.120000"),
        status=BillStatus.CONFIRMED,
        source_hash=str(n) * 64,
        reviewed_at=datetime(2026, 6, 1, tzinfo=UTC),
    )


async def _plant(session: AsyncSession) -> tuple[Plant, list[UtilityBillRecord]]:
    plant = Plant(name="Backtest plant", commissioned_on=date(2026, 1, 15))
    session.add(plant)
    await session.flush()
    device = Device(plant_id=plant.id, serial_number="BT-001")
    session.add(device)
    await session.flush()
    first = date(2026, 1, 1)
    for offset in range(150):
        day = first + timedelta(days=offset)
        sun = Decimal("5") + Decimal(offset % 4)
        session.add(
            DailyClimateObservationRecord(
                plant_id=plant.id, observation_date=day, irradiation_kwh_m2=sun, source="OPEN_METEO"
            )
        )
        session.add(
            DailyEnergy(
                device_id=device.id,
                production_date=day,
                energy_kwh=sun * Decimal("3"),
                status=DataStatus.CONSOLIDATED,
            )
        )
    bills = [
        _record(plant.id, "2026-02", date(2026, 2, 1), date(2026, 2, 28), 1),
        _record(plant.id, "2026-03", date(2026, 3, 1), date(2026, 3, 31), 2),
        _record(plant.id, "2026-04", date(2026, 4, 1), date(2026, 4, 30), 3),
        _record(plant.id, "2026-05", date(2026, 5, 1), date(2026, 5, 31), 4),
    ]
    session.add_all(bills)
    await session.commit()
    for bill in bills:
        await materialize_monthly_report_snapshot(session, bill_id=bill.id, plant_id=plant.id)
    await session.commit()
    return plant, bills


async def test_plant_backtest_series_are_honest_about_what_exists(session: AsyncSession) -> None:
    plant, bills = await _plant(session)
    snapshots_before = (
        await session.scalars(select(MonthlyReportSnapshotRecord.payload_json))
    ).all()

    backtest = await get_plant_backtest(session, plant_id=plant.id)

    series = {s.key: s for s in backtest.series}
    assert list(series) == [
        "production_kwh",
        "injected_kwh",
        "consumption_kwh",
        "savings_brl",
        "bill_amount_brl",
    ]
    # Never invented: no method in MPlacas predicts injection or consumption.
    for key in ("injected_kwh", "consumption_kwh"):
        assert series[key].nature is SeriesNature.UNAVAILABLE
        assert series[key].unavailable_reason == NO_FORECAST_METHOD
        assert series[key].periods == ()

    production = series["production_kwh"]
    assert production.nature is SeriesNature.RETROSPECTIVE_SIMULATION
    assert production.actual_nature == "MEASURED"
    assert [p.reference_month for p in production.periods] == [
        "2026-02",
        "2026-03",
        "2026-04",
        "2026-05",
    ]
    assert all(p.included for p in production.periods)
    # Constant measured yield: the estimator is reproduced without error.
    assert production.metrics is not None
    assert production.metrics.valid_periods == 4
    assert production.metrics.mae == Decimal("0.000")
    assert production.metrics.tendency is Tendency.BALANCED

    savings = series["savings_brl"]
    assert savings.actual_nature == "ESTIMATED"
    assert savings.periods[0].exclusion_reason is ExclusionReason.NO_PREDICTION
    # DQ-004: the actual is traceable to the report inputs it came from.
    assert all(p.lineage_inputs_sha256 for p in savings.periods)

    bill_model = series["bill_amount_brl"]
    assert bill_model.nature is SeriesNature.MODEL_RECONCILIATION
    assert [p.actual for p in bill_model.periods] == [Decimal("90.00")] * 4

    # Read only: historical reports untouched, nothing added.
    snapshots_after = (
        await session.scalars(select(MonthlyReportSnapshotRecord.payload_json))
    ).all()
    assert snapshots_after == snapshots_before
    assert await session.scalar(select(func.count(MonthlyReportSnapshotRecord.id))) == len(bills)

    payload = serialize_backtest(backtest)
    assert payload["model_version"] == "INT_014_V1"
    assert payload["series"][0]["metrics"]["tendency"] == "BALANCED"


async def test_plant_outside_scope_is_not_found(session: AsyncSession) -> None:
    plant, _ = await _plant(session)

    with pytest.raises(BacktestPlantNotFoundError):
        await get_plant_backtest(
            session, plant_id=plant.id, plant_scope=PlantScope.restricted([uuid.uuid4()])
        )
    with pytest.raises(BacktestPlantNotFoundError):
        await get_plant_backtest(session, plant_id=uuid.uuid4())


async def test_plant_without_bills_has_empty_series(session: AsyncSession) -> None:
    plant = Plant(name="Sem faturas")
    session.add(plant)
    await session.commit()

    backtest = await get_plant_backtest(session, plant_id=plant.id)

    assert backtest.cycles_evaluated == 0
    production = backtest.series[0]
    assert production.periods == ()
    assert production.metrics is not None
    assert production.metrics.tendency is Tendency.INSUFFICIENT_DATA


def test_route_is_tenant_scoped_read_only_and_not_cached(monkeypatch) -> None:
    import asyncio

    from fastapi.testclient import TestClient

    import mplacas.db.session as db_session
    import mplacas.intelligence.backtest_router as backtest_router
    from mplacas.core.config import get_settings
    from mplacas.core.jwt import encode_access_token
    from mplacas.core.security import OperationsRole
    from mplacas.main import app
    from mplacas.organizations.db_models import OrganizationRecord

    monkeypatch.setenv("MPLACAS_JWT_SECRET", "test-jwt-secret-at-least-32-bytes-long")
    get_settings.cache_clear()
    plant_id = uuid.UUID("00000000-0000-0000-0000-0000000000b7")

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
    monkeypatch.setattr(backtest_router, "SessionFactory", factory)
    token_a = encode_access_token(uuid.uuid4(), org_a, OperationsRole.READ.value)
    token_b = encode_access_token(uuid.uuid4(), org_b, OperationsRole.ADMIN.value)

    with TestClient(app) as client:
        own = client.get(
            f"/energy/backtest/latest?plant_id={plant_id}",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        foreign = client.get(
            f"/energy/backtest/latest?plant_id={plant_id}",
            headers={"Authorization": f"Bearer {token_b}"},
        )
        anonymous = client.get(f"/energy/backtest/latest?plant_id={plant_id}")

    asyncio.run(engine.dispose())
    get_settings.cache_clear()
    assert own.status_code == 200
    assert own.headers["cache-control"] == "no-store"
    body = own.json()
    assert body["model_version"] == "INT_014_V1"
    assert [s["key"] for s in body["series"]] == [
        "production_kwh",
        "injected_kwh",
        "consumption_kwh",
        "savings_brl",
        "bill_amount_brl",
    ]
    assert body["series"][1]["unavailable_reason"] == "NO_FORECAST_METHOD"
    assert foreign.status_code == 404
    assert anonymous.status_code == 401


def test_a_device_first_seen_later_does_not_change_earlier_days() -> None:
    """Roster look-ahead: a device that only appears in the future must not
    make an earlier day partial (nor complete)."""
    day = date(2026, 3, 1)
    base = [CycleEnergyReading(DEVICE_A, day, Decimal("10"), DataStatus.CONSOLIDATED)]
    later = [
        CycleEnergyReading(
            DEVICE_B, day + timedelta(days=5), Decimal("7"), DataStatus.CONSOLIDATED
        ),
        CycleEnergyReading(
            DEVICE_A, day + timedelta(days=5), Decimal("9"), DataStatus.CONSOLIDATED
        ),
    ]
    alone = _inputs(cycle_start=day, cycle_end=day, readings=base, irradiation={})
    with_future = _inputs(cycle_start=day, cycle_end=day, readings=base + later, irradiation={})

    assert complete_daily_production(alone)[day] == Decimal("10")
    assert complete_daily_production(with_future)[day] == Decimal("10")


def test_a_month_with_two_reports_never_predicts_itself() -> None:
    realized = (
        _saving("2025-02", "100"),
        _saving("2025-03", "200"),
        _saving("2025-03", "260"),  # second bill of the same month: later one wins
        _saving("2025-04", "150"),
    )

    periods = simulate_savings(realized)

    march = [p for p in periods if p.reference_month == "2025-03"]
    assert [p.predicted for p in march] == [Decimal("100.00"), Decimal("100.00")]
    april = next(p for p in periods if p.reference_month == "2025-04")
    assert april.predicted == Decimal("180.00")  # (100 + 260) / 2, March counted once
    assert april.reference_count == 2


def test_bill_without_a_modeled_value_is_excluded_not_zero() -> None:
    from mplacas.intelligence.backtest_service import _assemble

    target = date(2026, 3, 1)
    readings, irradiation = _daily(target - timedelta(days=30), 31)
    cycle = _inputs(
        cycle_start=target, cycle_end=target, readings=readings, irradiation=irradiation
    )
    no_import = replace(
        cycle,
        confirmed_bill=replace(
            cycle.confirmed_bill,
            bill=replace(cycle.confirmed_bill.bill, imported_kwh=Decimal("0")),
        ),
    )

    backtest = _assemble(uuid.uuid4(), (no_import,), ())

    bill_series = next(s for s in backtest.series if s.key == "bill_amount_brl")
    assert bill_series.periods[0].included is False
    assert bill_series.periods[0].exclusion_reason is ExclusionReason.NO_PREDICTION
    assert bill_series.periods[0].error is None
    assert bill_series.metrics is not None and bill_series.metrics.valid_periods == 0


async def test_a_yield_drop_shows_up_as_overestimation_end_to_end(session: AsyncSession) -> None:
    plant, _ = await _plant(session)
    device = await session.scalar(select(Device).where(Device.plant_id == plant.id))
    assert device is not None
    # From 2026-04-01 on, the plant yields 20% less (dirt, shading...).
    rows = (
        await session.scalars(
            select(DailyEnergy).where(
                DailyEnergy.device_id == device.id,
                DailyEnergy.production_date >= date(2026, 4, 1),
            )
        )
    ).all()
    for row in rows:
        row.energy_kwh = (row.energy_kwh * Decimal("0.8")).quantize(Decimal("0.001"))
    await session.commit()

    backtest = await get_plant_backtest(session, plant_id=plant.id)

    production = next(s for s in backtest.series if s.key == "production_kwh")
    april = next(p for p in production.periods if p.reference_month == "2026-04")
    may = next(p for p in production.periods if p.reference_month == "2026-05")
    # April still leans on March's yield; by May the 30-day window caught up.
    assert april.error is not None and april.error > 0
    assert april.error_percent is not None and april.error_percent > Decimal("5")
    assert may.error == Decimal("0.000")
    assert production.metrics is not None and production.metrics.mae is not None
    assert production.metrics.mae > 0

    bill_model = next(s for s in backtest.series if s.key == "bill_amount_brl")
    assert all(p.included and p.predicted is not None for p in bill_model.periods)
