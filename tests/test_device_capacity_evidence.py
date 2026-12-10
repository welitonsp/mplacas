from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.data_quality import DataQualityError, QualityCode
from mplacas.db.base import Base
from mplacas.db.capacity_evidence import physical_daily_limit, record_capacity_evidence
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.db.repositories.daily_energy import DailyEnergyRepository


def test_physical_daily_limit_long_day() -> None:
    assert physical_daily_limit(Decimal(2), date(2026, 11, 1), "America/New_York") == 50
    assert physical_daily_limit(Decimal(2), date(2026, 6, 1), "America/Sao_Paulo") == 48


@pytest.mark.asyncio
async def test_capacity_evidence_only_governs_verified_dates() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            plant = Plant(name="Synthetic capacity evidence")
            device = Device(plant=plant, serial_number="SYNTH-CAPACITY", ac_capacity_kw=Decimal(1))
            session.add(plant)
            await session.flush()
            repository = DailyEnergyRepository(session)
            start, end = date(2026, 7, 1), date(2026, 8, 1)
            payload = dict(device_id=device.id, timezone="America/Sao_Paulo",
                           valid_from=start, valid_until=end, max_ac_output_kw=Decimal(2),
                           evidence_ref="Synthetic maximum output specification")
            # Historical data remains unchanged when evidence is later introduced.
            previous, _ = await repository.upsert(
                device_id=device.id, production_date=start, energy_kwh=Decimal(60),
                status=DataStatus.CONSOLIDATED,
            )
            await record_capacity_evidence(session, **payload)
            with pytest.raises(ValueError, match="overlapping"):
                await record_capacity_evidence(session, **payload)
            assert previous.energy_kwh == 60
            same, changed = await repository.upsert(
                device_id=device.id, production_date=start, energy_kwh=Decimal(60),
                status=DataStatus.CONSOLIDATED,
            )
            assert same.id == previous.id and not changed
            with pytest.raises(DataQualityError) as error:
                await repository.upsert(
                    device_id=device.id, production_date=start, energy_kwh=Decimal(49),
                    status=DataStatus.CONSOLIDATED,
                )
            assert error.value.code == QualityCode.PHYSICAL_LIMIT_EXCEEDED
            assert previous.energy_kwh == 60
            for day, energy in ((date(2026, 7, 2), 48), (end, 60), (date(2026, 6, 30), 60)):
                await repository.upsert(
                    device_id=device.id, production_date=day, energy_kwh=Decimal(energy),
                    status=DataStatus.CONSOLIDATED,
                )
            assert len((await session.scalars(select(DailyEnergy))).all()) == 4
    finally:
        await engine.dispose()
