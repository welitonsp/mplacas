from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.climate.models import DailyClimateObservation
from mplacas.data_quality import (
    DataQualityError,
    QualityCode,
    require_source,
    validate_daily_energy,
)
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergyVersion, DataStatus, Device, Plant
from mplacas.db.repositories.daily_energy import DailyEnergyRepository
from mplacas.intelligence.cycle_service import CycleEnergyReading
from mplacas.intelligence.integrity import (
    DeviceDayQuality,
    DeviceOperatingPeriod,
    assess_device_day,
)


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("NaN", QualityCode.NON_FINITE),
        ("sNaN", QualityCode.NON_FINITE),
        ("Infinity", QualityCode.NON_FINITE),
        ("-Infinity", QualityCode.NON_FINITE),
        ("-0.001", QualityCode.BELOW_MINIMUM),
        ("1000000000", QualityCode.ABOVE_MAXIMUM),
    ],
)
def test_invalid_daily_energy(value: str, code: QualityCode) -> None:
    with pytest.raises(DataQualityError) as exc:
        validate_daily_energy(Decimal(value))
    assert exc.value.code == code


def test_valid_zero_and_source_rules() -> None:
    validate_daily_energy(Decimal("0"))
    validate_daily_energy(Decimal("999999999.999"))
    assert require_source(" NEPVIEWER_V2 ") == "NEPVIEWER_V2"
    for source in (" ", "a" * 41):
        with pytest.raises(DataQualityError, match="INVALID_SOURCE"):
            require_source(source)


@pytest.mark.parametrize(
    "field",
    ["irradiation_kwh_m2", "cloud_cover_percent", "precipitation_mm", "temperature_mean_c"],
)
def test_nonfinite_climate(field: str) -> None:
    values = {
        "irradiation_kwh_m2": Decimal("5"),
        "cloud_cover_percent": Decimal("25"),
        "precipitation_mm": Decimal("0"),
        "temperature_mean_c": Decimal("25"),
    }
    values[field] = Decimal("NaN")
    with pytest.raises(DataQualityError, match="NON_FINITE"):
        DailyClimateObservation(date(2026, 1, 1), **values).validate()


def test_completeness_distinguishes_absent_invalid_and_zero() -> None:
    day = date(2026, 1, 2)
    a, b, c, d, e, f, g, h, i = (uuid4() for _ in range(9))
    periods = tuple(DeviceOperatingPeriod(x, day) for x in (a, b, c, d, e, f, g))
    periods += (DeviceOperatingPeriod(h, day - timedelta(days=2), day),)
    rows = (
        CycleEnergyReading(a, day, Decimal(0), DataStatus.CONSOLIDATED),
        CycleEnergyReading(b, day, Decimal("NaN"), DataStatus.CONSOLIDATED),
        CycleEnergyReading(c, day, Decimal(99), DataStatus.UNAVAILABLE),
        CycleEnergyReading(d, day, Decimal(2), DataStatus.PROVISIONAL),
        CycleEnergyReading(e, day, Decimal(2), DataStatus.INCOMPLETE),
        CycleEnergyReading(f, day, Decimal(2), DataStatus.CONSOLIDATED),
        CycleEnergyReading(f, day, Decimal(2), DataStatus.CONSOLIDATED),
        CycleEnergyReading(h, day, Decimal(1), DataStatus.CONSOLIDATED),
        CycleEnergyReading(i, day - timedelta(days=1), Decimal(1), DataStatus.CONSOLIDATED),
    )
    result = assess_device_day(rows, {}, day, periods)
    assert {row.device_id: row.quality for row in result.expected} == {
        a: DeviceDayQuality.CONSOLIDATED,
        b: DeviceDayQuality.INVALID,
        c: DeviceDayQuality.UNAVAILABLE,
        d: DeviceDayQuality.PROVISIONAL,
        e: DeviceDayQuality.INCOMPLETE,
        f: DeviceDayQuality.DUPLICATE,
        g: DeviceDayQuality.MISSING,
    }
    assert result.unexpected == (h,)
    assert result.consolidated_count == 1
    assert not result.fully_consolidated
    assert not assess_device_day((), {}, day).fully_consolidated
    assert assess_device_day(rows[:1], {a: day}, day).fully_consolidated


@pytest.mark.asyncio
async def test_source_only_change_is_versioned_and_invalid_write_is_rejected() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            plant = Plant(name="Synthetic INT-003")
            device = Device(id=uuid4(), plant=plant, serial_number="INT003-SYNTH")
            session.add(plant)
            await session.flush()
            repository = DailyEnergyRepository(session)
            kwargs = dict(
                device_id=device.id, production_date=date(2026, 1, 1),
                energy_kwh=Decimal("5"), status=DataStatus.CONSOLIDATED,
            )
            row, created = await repository.upsert(**kwargs, source="SOURCE_A")
            assert created
            _, changed = await repository.upsert(**kwargs, source="SOURCE_B")
            assert changed
            _, changed = await repository.upsert(**kwargs, source="SOURCE_B")
            assert not changed
            with pytest.raises(DataQualityError):
                await repository.upsert(
                    device_id=device.id, production_date=date(2026, 1, 1),
                    energy_kwh=Decimal("-1"), status=DataStatus.CONSOLIDATED,
                    source="SOURCE_C",
                )
            versions = (await session.scalars(select(DailyEnergyVersion))).all()
            assert len(versions) == 1
            assert versions[0].source == "SOURCE_A"
            assert versions[0].energy_kwh == Decimal("5")
            assert row.source == "SOURCE_B"
            assert row.energy_kwh == Decimal("5")
    finally:
        await engine.dispose()


def test_consumers_exclude_invalid_duplicates_and_out_of_period_values() -> None:
    from mplacas.intelligence.cycle_service import (
        _consolidated_energy_by_day,
        _usable_energy_by_day,
    )

    day = date(2026, 1, 2)
    a, b, c, d = (uuid4() for _ in range(4))
    periods = (
        DeviceOperatingPeriod(a, day),
        DeviceOperatingPeriod(b, day),
        DeviceOperatingPeriod(c, day),
        DeviceOperatingPeriod(d, day - timedelta(days=1), day),
    )
    rows = (
        CycleEnergyReading(a, day, Decimal(5), DataStatus.CONSOLIDATED),
        CycleEnergyReading(b, day, Decimal("NaN"), DataStatus.CONSOLIDATED),
        CycleEnergyReading(c, day, Decimal(7), DataStatus.CONSOLIDATED),
        CycleEnergyReading(c, day, Decimal(7), DataStatus.CONSOLIDATED),
        CycleEnergyReading(d, day, Decimal(100), DataStatus.CONSOLIDATED),
    )
    assert _usable_energy_by_day(rows, periods) == {day: Decimal(5)}
    assert _consolidated_energy_by_day(rows, periods) == {}


def test_existing_quality_engine_handles_nonfinite_observations() -> None:
    from mplacas.quality.engine import DataQualityEngine, QualityCode as LegacyCode

    day = date(2026, 1, 2)
    result = DataQualityEngine().assess_daily_energy(
        production_date=day, energy_kwh=Decimal("NaN"),
        installed_power_kwp=Decimal(5), today=day,
    )
    assert not result.accepted
    assert LegacyCode.INVALID_ENERGY in result.codes


def test_reference_yield_rejects_nonfinite_climate_and_energy() -> None:
    from mplacas.intelligence.production_estimate import reference_yield

    day = date(2026, 1, 1)
    measured = {day + timedelta(days=i): Decimal(10) for i in range(5)}
    irradiation = {key: Decimal(5) for key in measured}
    assert reference_yield(measured, irradiation) == Decimal(2)
    irradiation[day] = Decimal("NaN")
    assert reference_yield(measured, irradiation) is None
    irradiation[day] = Decimal(5)
    measured[day] = Decimal("Infinity")
    assert reference_yield(measured, irradiation) is None


@pytest.mark.asyncio
async def test_sql_consumers_exclude_unavailable_negative_and_retired_energy() -> None:
    from mplacas.alerts.production_alert import _sum_energy as alert_sum
    from mplacas.db.models import DailyEnergy
    from mplacas.devices.metrics import gather_device_metrics
    from mplacas.reports.daily_digest import _sum_energy as digest_sum

    day = date(2026, 1, 2)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            plant = Plant(name="Synthetic SQL quality")
            devices = [Device(id=uuid4(), plant=plant, serial_number=f"D{i}") for i in range(4)]
            devices[3].active_from = day - timedelta(days=1)
            devices[3].retired_on = day
            session.add(plant)
            await session.flush()
            for device, value, status in zip(
                devices, (Decimal(5), Decimal(99), Decimal(-3), Decimal(50)),
                (DataStatus.CONSOLIDATED, DataStatus.UNAVAILABLE,
                 DataStatus.CONSOLIDATED, DataStatus.CONSOLIDATED), strict=True,
            ):
                session.add(DailyEnergy(device_id=device.id, production_date=day,
                                        energy_kwh=value, status=status))
            await session.flush()
            assert await alert_sum(session, plant_id=plant.id, start=day, end=day) == 5
            assert await digest_sum(session, plant_id=plant.id, start=day, end=day) == 5
            metrics = await gather_device_metrics(
                session, plant_id=plant.id, target_date=day, irradiation=Decimal(5)
            )
            assert {row.device_id: row.production_kwh for row in metrics} == {
                devices[0].id: Decimal(5), devices[1].id: None, devices[2].id: None,
            }
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_operating_periods_keep_devices_seen_before_requested_window() -> None:
    from mplacas.intelligence.integrity import load_operating_periods

    day = date(2026, 8, 1)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            plant = Plant(name="Synthetic roster history")
            old = Device(plant=plant, serial_number="OLD-ROSTER")
            future = Device(plant=plant, serial_number="FUTURE-ROSTER")
            session.add(plant)
            await session.flush()
            repository = DailyEnergyRepository(session)
            await repository.upsert(
                device_id=old.id, production_date=day - timedelta(days=100),
                energy_kwh=Decimal(1), status=DataStatus.CONSOLIDATED,
            )
            await repository.upsert(
                device_id=future.id, production_date=day + timedelta(days=1),
                energy_kwh=Decimal(1), status=DataStatus.CONSOLIDATED,
            )
            periods = await load_operating_periods(session, plant.id)
            result = assess_device_day((), {}, day, periods)
            assert {row.device_id: row.quality for row in result.expected} == {
                old.id: DeviceDayQuality.MISSING,
            }
            assert not result.fully_consolidated
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    ("field", "maximum", "overflow"),
    [
        ("irradiation_kwh_m2", "9999999.999", "10000000"),
        ("precipitation_mm", "99999999.99", "100000000"),
    ],
)
def test_climate_storage_bounds(field: str, maximum: str, overflow: str) -> None:
    values = {"irradiation_kwh_m2": Decimal("5"), "precipitation_mm": Decimal("0")}
    values[field] = Decimal(maximum)
    DailyClimateObservation(date(2026, 1, 1), **values).validate()
    values[field] = Decimal(overflow)
    with pytest.raises(DataQualityError) as exc:
        DailyClimateObservation(date(2026, 1, 1), **values).validate()
    assert exc.value.code == QualityCode.ABOVE_MAXIMUM
