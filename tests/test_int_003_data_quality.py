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
