"""INT-AUD-2026-12 E-03: dado que chega depois do D-1 refaz PR, base e perdas."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import mplacas.orchestration.daily_pipeline as pipeline_module
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.organizations.db_models import DEFAULT_ORGANIZATION_ID, OrganizationRecord
from mplacas.photovoltaic.db_models import (
    DailyPvLossAssessmentRecord,
    DailyPvPerformanceRecord,
    DailySolarModelResultRecord,
)
from mplacas.photovoltaic.performance_service import (
    calculate_and_persist_daily_performance,
)

TARGET = date(2026, 7, 15)  # D-1 da execução
LATE_DAY = date(2026, 7, 13)  # D-3: a energia se consolidou depois


def _solar(plant_id: uuid.UUID, observation_date: date) -> DailySolarModelResultRecord:
    return DailySolarModelResultRecord(
        plant_id=plant_id,
        observation_date=observation_date,
        climate_source="OPEN_METEO",
        model_version="MPLACAS_POA_DAILY_ERBS_ISOTROPIC_V1",
        latitude_degrees=Decimal("-17.744"),
        array_tilt_degrees=Decimal(20),
        array_azimuth_degrees=Decimal(0),
        module_technology="MONOCRYSTALLINE_SILICON",
        ghi_kwh_m2=Decimal("4.200"),
        poa_irradiation_kwh_m2=Decimal("5.000"),
        beam_horizontal_kwh_m2=Decimal("3.000"),
        diffuse_horizontal_kwh_m2=Decimal("1.200"),
        extraterrestrial_horizontal_kwh_m2=Decimal("7.000"),
        ambient_temperature_c=Decimal("28.00"),
        cell_temperature_c=Decimal("45.00"),
        temperature_coefficient_per_c=Decimal("-0.004"),
        temperature_factor=Decimal("0.9200"),
        temperature_adjusted_poa_equivalent_kwh_m2=Decimal("4.600"),
        quality_flags=["TEST"],
        assumptions_json={"test": "true"},
    )


async def _run_pipeline(session, plant_id: uuid.UUID, **overrides):
    return await pipeline_module.run_daily_energy_pipeline(
        session,
        plant_id=plant_id,
        target_date=TARGET,
        climate_provider=SimpleNamespace(),
        alert_provider=SimpleNamespace(),
        alert_destination_ref="telegram:test",
        expected_daily_production_kwh=None,
        **overrides,
    )


@pytest.mark.asyncio
async def test_late_consolidated_day_becomes_final_on_the_next_run(monkeypatch) -> None:
    async def fake_climate(*args, **kwargs):  # clima já coletado: sem rede
        return SimpleNamespace(
            received=0,
            persistence=SimpleNamespace(inserted=0, updated=0, unchanged=0),
            solar_projection=SimpleNamespace(
                inserted=0, updated=0, unchanged=0, skipped=0, skip_reason=None
            ),
        )

    monkeypatch.setattr(pipeline_module, "collect_and_persist_daily_climate", fake_climate)

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add(
            OrganizationRecord(
                id=DEFAULT_ORGANIZATION_ID,
                name="Default",
                slug=f"d-{uuid.uuid4().hex[:8]}",
                active=True,
            )
        )
        plant = Plant(name="Janela", installed_power_kwp=Decimal("10.000"))
        session.add(plant)
        await session.flush()
        device = Device(
            plant_id=plant.id, serial_number="A", dc_capacity_kwp=Decimal("10.000")
        )
        session.add(device)
        await session.flush()
        late_reading = DailyEnergy(
            device_id=device.id,
            production_date=LATE_DAY,
            energy_kwh=Decimal("12.000"),
            status=DataStatus.INCOMPLETE,
        )
        session.add_all(
            [
                late_reading,
                DailyEnergy(
                    device_id=device.id,
                    production_date=TARGET,
                    energy_kwh=Decimal("40.000"),
                    status=DataStatus.CONSOLIDATED,
                ),
                _solar(plant.id, LATE_DAY),
                _solar(plant.id, TARGET),
            ]
        )
        await session.flush()

        # Execução da noite de D-3: o dia ficou INCOMPLETE.
        await calculate_and_persist_daily_performance(
            session, plant_id=plant.id, observation_date=LATE_DAY
        )
        stored = await session.scalar(
            select(DailyPvPerformanceRecord).where(
                DailyPvPerformanceRecord.observation_date == LATE_DAY
            )
        )
        assert stored is not None
        assert stored.data_quality_status == "INCOMPLETE"

        # A energia do dia se consolida depois (backfill semanal).
        late_reading.energy_kwh = Decimal("40.000")
        late_reading.status = DataStatus.CONSOLIDATED
        await session.flush()

        result = await _run_pipeline(session, plant.id)

        await session.refresh(stored)
        assert stored.data_quality_status == "FINAL"
        assert stored.measured_energy_kwh == Decimal("40.000")
        assert stored.performance_ratio == Decimal("0.8000")
        assert result.recalculated_window.performance.updated == 1
        losses = (
            await session.scalars(
                select(DailyPvLossAssessmentRecord).where(
                    DailyPvLossAssessmentRecord.observation_date == LATE_DAY
                )
            )
        ).all()
        assert losses, "perdas do dia recuperado devem ser classificadas"

        # Rodar de novo sem dado novo não muda nada.
        again = await _run_pipeline(session, plant.id)
        assert again.recalculated_window.performance.updated == 0
        assert again.recalculated_window.performance.unchanged == 1
        assert again.recalculated_window.loss_taxonomy.updated == 0
    await engine.dispose()


@pytest.mark.asyncio
async def test_without_window_the_late_day_stays_incomplete(monkeypatch) -> None:
    """Contraprova: o comportamento antigo (só D-1) deixa o dia velho como estava."""

    async def fake_climate(*args, **kwargs):
        return SimpleNamespace(
            received=0,
            persistence=SimpleNamespace(inserted=0, updated=0, unchanged=0),
            solar_projection=SimpleNamespace(
                inserted=0, updated=0, unchanged=0, skipped=0, skip_reason=None
            ),
        )

    monkeypatch.setattr(pipeline_module, "collect_and_persist_daily_climate", fake_climate)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add(
            OrganizationRecord(
                id=DEFAULT_ORGANIZATION_ID,
                name="Default",
                slug=f"d-{uuid.uuid4().hex[:8]}",
                active=True,
            )
        )
        plant = Plant(name="Sem janela", installed_power_kwp=Decimal("10.000"))
        session.add(plant)
        await session.flush()
        device = Device(
            plant_id=plant.id, serial_number="A", dc_capacity_kwp=Decimal("10.000")
        )
        session.add(device)
        await session.flush()
        late_reading = DailyEnergy(
            device_id=device.id,
            production_date=LATE_DAY,
            energy_kwh=Decimal("12.000"),
            status=DataStatus.INCOMPLETE,
        )
        session.add_all([late_reading, _solar(plant.id, LATE_DAY), _solar(plant.id, TARGET)])
        await session.flush()
        await calculate_and_persist_daily_performance(
            session, plant_id=plant.id, observation_date=LATE_DAY
        )
        late_reading.energy_kwh = Decimal("40.000")
        late_reading.status = DataStatus.CONSOLIDATED
        await session.flush()

        await _run_pipeline(session, plant.id, recalculation_window_days=0)

        stored = await session.scalar(
            select(DailyPvPerformanceRecord).where(
                DailyPvPerformanceRecord.observation_date == LATE_DAY
            )
        )
        assert stored is not None
        assert stored.data_quality_status == "INCOMPLETE"
    await engine.dispose()
