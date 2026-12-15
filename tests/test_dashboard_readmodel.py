from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.billing.db_models import BillStatus, UtilityBillRecord
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.core.authorization import PlantScope
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.intelligence.dashboard_readmodel import ExecutiveDashboardReadModel
from mplacas.intelligence.executive_service import (
    EnergyCycleNotFoundError,
    build_executive_dashboard,
)
from mplacas.tariffs.db_models import DistributorTariffRecord
from mplacas.tariffs.service import RESIDENTIAL_B1_CONVENTIONAL

_TEST_ENGINES = []


@pytest.fixture(autouse=True)
async def _dispose_test_engines():
    yield
    while _TEST_ENGINES:
        await _TEST_ENGINES.pop().dispose()


async def _setup() -> async_sessionmaker:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    _TEST_ENGINES.append(engine)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)


async def _seed(factory) -> tuple:
    async with factory() as session:
        plant = Plant(name="Cache plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="CACHE-EXEC-001")
        session.add(device)
        await session.flush()
        bill = UtilityBillRecord(
            plant_id=plant.id,
            distributor="EQUATORIAL_GO",
            reference_month="2026-06",
            cycle_start=date(2026, 6, 1),
            cycle_end=date(2026, 6, 2),
            billed_days=2,
            imported_kwh=Decimal("4"),
            injected_kwh=Decimal("6"),
            compensated_kwh=Decimal("4"),
            credit_balance_kwh=Decimal("12"),
            total_amount_brl=Decimal("45"),
            public_lighting_brl=Decimal("30"),
            status=BillStatus.CONFIRMED,
            source_hash="c" * 64,
        )
        session.add(bill)
        session.add_all(
            [
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 6, 1),
                    energy_kwh=Decimal("5"),
                    status=DataStatus.CONSOLIDATED,
                ),
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 6, 2),
                    energy_kwh=Decimal("5"),
                    status=DataStatus.CONSOLIDATED,
                ),
            ]
        )
        await session.commit()
        return plant.id, device.id


@pytest.mark.asyncio
async def test_second_read_is_a_cache_hit() -> None:
    factory = await _setup()
    plant_id, _ = await _seed(factory)
    read_model = ExecutiveDashboardReadModel()

    async with factory() as session:
        first = await read_model.get(session, plant_id=plant_id)
    async with factory() as session:
        second = await read_model.get(session, plant_id=plant_id)

    assert read_model.hits == 1
    assert read_model.misses == 1
    assert first == second


@pytest.mark.asyncio
async def test_changing_energy_data_invalidates_cache() -> None:
    factory = await _setup()
    plant_id, device_id = await _seed(factory)
    read_model = ExecutiveDashboardReadModel()

    async with factory() as session:
        await read_model.get(session, plant_id=plant_id)

    # dado de energia muda: consolidacao de uma leitura provisoria do ciclo
    async with factory() as session:
        row = (
            await session.scalars(
                select(DailyEnergy).where(
                    DailyEnergy.device_id == device_id,
                    DailyEnergy.production_date == date(2026, 6, 2),
                )
            )
        ).one()
        row.energy_kwh = Decimal("6")
        row.status = DataStatus.CONSOLIDATED
        await session.commit()

    async with factory() as session:
        await read_model.get(session, plant_id=plant_id)

    # ambos foram miss: o cache nao serviu dashboard obsoleto
    assert read_model.hits == 0
    assert read_model.misses == 2


@pytest.mark.asyncio
async def test_updating_existing_reading_invalidates_cache() -> None:
    factory = await _setup()
    plant_id, device_id = await _seed(factory)
    read_model = ExecutiveDashboardReadModel()

    async with factory() as session:
        await read_model.get(session, plant_id=plant_id)

    # correcao de uma leitura existente (muda soma e updated_at)
    async with factory() as session:
        row = (
            await session.scalars(
                select(DailyEnergy).where(
                    DailyEnergy.device_id == device_id,
                    DailyEnergy.production_date == date(2026, 6, 1),
                )
            )
        ).one()
        row.energy_kwh = Decimal("7")
        await session.commit()

    async with factory() as session:
        await read_model.get(session, plant_id=plant_id)

    assert read_model.hits == 0
    assert read_model.misses == 2


@pytest.mark.asyncio
async def test_different_expected_production_is_a_separate_entry() -> None:
    factory = await _setup()
    plant_id, _ = await _seed(factory)
    read_model = ExecutiveDashboardReadModel()

    async with factory() as session:
        await read_model.get(session, plant_id=plant_id, expected_production_kwh=Decimal("10"))
    async with factory() as session:
        await read_model.get(session, plant_id=plant_id, expected_production_kwh=Decimal("20"))
    async with factory() as session:
        await read_model.get(session, plant_id=plant_id, expected_production_kwh=Decimal("10"))

    # dois parametros distintos -> dois miss; repeticao do primeiro -> hit
    assert read_model.misses == 2
    assert read_model.hits == 1


def test_lru_eviction_respects_max_entries() -> None:
    read_model = ExecutiveDashboardReadModel(max_entries=1)
    assert read_model._max_entries == 1
    with pytest.raises(ValueError, match="max_entries"):
        ExecutiveDashboardReadModel(max_entries=0)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["status", "equal_sum", "reference", "bill", "climate", "tariff"]
)
async def test_dependency_changes_invalidate_cache(change) -> None:
    factory = await _setup()
    plant_id, device_id = await _seed(factory)
    model = ExecutiveDashboardReadModel()
    fixed = datetime(2026, 6, 3, tzinfo=UTC)
    async with factory() as session:
        await session.execute(update(DailyEnergy).values(updated_at=fixed))
        await session.commit()
        await model.get(session, plant_id=plant_id)

    async with factory() as session:
        if change == "status":
            await session.execute(
                update(DailyEnergy)
                .where(DailyEnergy.production_date == date(2026, 6, 1))
                .values(status=DataStatus.PROVISIONAL, updated_at=fixed)
            )
        elif change == "equal_sum":
            for day, amount in [(1, "4"), (2, "6")]:
                await session.execute(
                    update(DailyEnergy)
                    .where(DailyEnergy.production_date == date(2026, 6, day))
                    .values(energy_kwh=Decimal(amount), updated_at=fixed)
                )
        elif change == "reference":
            session.add(DailyEnergy(
                device_id=device_id, production_date=date(2026, 5, 31),
                energy_kwh=Decimal("7"), status=DataStatus.CONSOLIDATED,
            ))
        elif change == "bill":
            await session.execute(
                update(UtilityBillRecord)
                .where(UtilityBillRecord.plant_id == plant_id)
                .values(imported_kwh=Decimal("9"))
            )
        elif change == "climate":
            session.add(DailyClimateObservationRecord(
                plant_id=plant_id, observation_date=date(2026, 6, 1),
                irradiation_kwh_m2=Decimal("4.5"),
            ))
        else:
            session.add(DistributorTariffRecord(
                distributor="EQUATORIAL_GO", tariff_class=RESIDENTIAL_B1_CONVENTIONAL,
                valid_from=date(2026, 1, 1), valid_to=date(2026, 12, 31),
                full_brl_kwh=Decimal("0.7"), source="test",
            ))
        await session.commit()

    async with factory() as session:
        await model.get(session, plant_id=plant_id)
    async with factory() as session:
        await model.get(session, plant_id=plant_id)
    assert model.misses == 2
    assert model.hits == 1


@pytest.mark.asyncio
async def test_previous_bill_insertion_and_correction_invalidate_cache() -> None:
    factory = await _setup()
    plant_id, _ = await _seed(factory)
    model = ExecutiveDashboardReadModel()
    async with factory() as session:
        initial = await model.get(session, plant_id=plant_id)
        assert initial.trend is None
        session.add(UtilityBillRecord(
            plant_id=plant_id, distributor="EQUATORIAL_GO", reference_month="2026-04",
            cycle_start=date(2026, 4, 1), cycle_end=date(2026, 4, 2), billed_days=2,
            imported_kwh=Decimal("4"), injected_kwh=Decimal("6"),
            compensated_kwh=Decimal("4"), credit_balance_kwh=Decimal("12"),
            total_amount_brl=Decimal("45"), public_lighting_brl=Decimal("30"),
            status=BillStatus.CONFIRMED, source_hash="d" * 64,
        ))
        await session.commit()
    async with factory() as session:
        second = await model.get(session, plant_id=plant_id)
        assert second.trend is not None
        await session.execute(
            update(UtilityBillRecord)
            .where(UtilityBillRecord.reference_month == "2026-04")
            .values(imported_kwh=Decimal("9"))
        )
        await session.commit()
    async with factory() as session:
        third = await model.get(session, plant_id=plant_id)
        assert third.trend is not None and third.trend != second.trend
    assert model.misses == 3
    assert model.hits == 0


@pytest.mark.asyncio
async def test_unrelated_energy_and_unauthorized_scope_do_not_reuse_wrong_cache() -> None:
    factory = await _setup()
    plant_id, device_id = await _seed(factory)
    model = ExecutiveDashboardReadModel()
    async with factory() as session:
        await model.get(session, plant_id=plant_id)
        session.add(DailyEnergy(
            device_id=device_id, production_date=date(2026, 1, 1),
            energy_kwh=Decimal("7"), status=DataStatus.CONSOLIDATED,
        ))
        await session.commit()
    async with factory() as session:
        await model.get(session, plant_id=plant_id)
        with pytest.raises(EnergyCycleNotFoundError):
            await model.get(session, plant_id=plant_id, plant_scope=PlantScope.empty())
    assert model.misses == 1
    assert model.hits == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("with_history, budget", [(False, 4), (True, 7)])
async def test_cache_query_budget_and_result_parity(with_history, budget) -> None:
    factory = await _setup()
    plant_id, _ = await _seed(factory)
    if with_history:
        async with factory() as session:
            session.add(UtilityBillRecord(
                plant_id=plant_id, distributor="EQUATORIAL_GO", reference_month="2026-04",
                cycle_start=date(2026, 4, 1), cycle_end=date(2026, 4, 2), billed_days=2,
                imported_kwh=Decimal("4"), injected_kwh=Decimal("6"),
                compensated_kwh=Decimal("4"), credit_balance_kwh=Decimal("12"),
                total_amount_brl=Decimal("45"), public_lighting_brl=Decimal("30"),
                status=BillStatus.CONFIRMED, source_hash="e" * 64,
            ))
            await session.commit()

    model = ExecutiveDashboardReadModel()
    expected = Decimal("18")
    queries = []

    def track(_conn, _cursor, statement, _params, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    engine = _TEST_ENGINES[-1].sync_engine
    event.listen(engine, "before_cursor_execute", track)
    try:
        async with factory() as session:
            baseline = await build_executive_dashboard(
                session, plant_id=plant_id, expected_production_kwh=expected
            )
        queries.clear()
        async with factory() as session:
            miss = await model.get(
                session, plant_id=plant_id, expected_production_kwh=expected
            )
        assert len(queries) <= budget
        assert miss == baseline
        queries.clear()
        async with factory() as session:
            hit = await model.get(
                session, plant_id=plant_id, expected_production_kwh=expected
            )
        assert len(queries) <= budget
        assert hit == baseline
        assert model.hits == 1 and model.misses == 1
    finally:
        event.remove(engine, "before_cursor_execute", track)


@pytest.mark.asyncio
async def test_old_observation_changes_cache_only_if_it_changes_expected_roster() -> None:
    factory = await _setup()
    plant_id, _ = await _seed(factory)
    model = ExecutiveDashboardReadModel()
    async with factory() as session:
        silent = Device(plant_id=plant_id, serial_number="CACHE-SILENT")
        session.add(silent)
        await session.flush()
        silent_id = silent.id
        await session.commit()
        first = await model.get(session, plant_id=plant_id)
        assert first.current_cycle.quality.partial_device_days == 0
        session.add(DailyEnergy(
            device_id=silent_id, production_date=date(2026, 1, 1),
            energy_kwh=Decimal("7"), status=DataStatus.CONSOLIDATED,
        ))
        await session.commit()
        second = await model.get(session, plant_id=plant_id)
        assert second.current_cycle.quality.partial_device_days == 2
        session.add(DailyEnergy(
            device_id=silent_id, production_date=date(2025, 12, 1),
            energy_kwh=Decimal("8"), status=DataStatus.CONSOLIDATED,
        ))
        await session.commit()
        third = await model.get(session, plant_id=plant_id)
        assert third == second
    assert model.misses == 2
    assert model.hits == 1


@pytest.mark.asyncio
async def test_selected_climate_sources_invalidate_cache_without_numeric_change() -> None:
    from mplacas.billing.read_repository import ConfirmedBillReadRepository
    from mplacas.intelligence.cycle_service import load_cycle_inputs

    factory = await _setup()
    plant_id, _ = await _seed(factory)
    model = ExecutiveDashboardReadModel()
    day = date(2026, 6, 1)
    async with factory() as session:
        session.add(DailyClimateObservationRecord(
            plant_id=plant_id, observation_date=day,
            irradiation_kwh_m2=Decimal("5"), source="SOURCE_B",
        ))
        await session.commit()
        initial = await model.get(session, plant_id=plant_id)
        session.add(DailyClimateObservationRecord(
            plant_id=plant_id, observation_date=day,
            irradiation_kwh_m2=Decimal("4"), source="LOWER",
        ))
        await session.commit()
        assert await model.get(session, plant_id=plant_id) == initial
        assert model.hits == 1
        session.add(DailyClimateObservationRecord(
            plant_id=plant_id, observation_date=day,
            irradiation_kwh_m2=Decimal("5"), source="SOURCE_A",
        ))
        await session.commit()
        assert await model.get(session, plant_id=plant_id) == initial
        assert model.misses == 2
        bill = await ConfirmedBillReadRepository(session).latest(plant_id=plant_id)
        assert bill is not None
        inputs = await load_cycle_inputs(session, confirmed_bill=bill)
        assert dict(inputs.irradiation) == {day: Decimal("5")}
        assert dict(inputs.irradiation_sources) == {day: ("SOURCE_A", "SOURCE_B")}
        await session.execute(
            update(DailyClimateObservationRecord)
            .where(DailyClimateObservationRecord.source == "SOURCE_B")
            .values(source="SOURCE_C")
        )
        await session.commit()
        assert await model.get(session, plant_id=plant_id) == initial
        assert model.misses == 3
        inputs = await load_cycle_inputs(session, confirmed_bill=bill)
        assert dict(inputs.irradiation_sources) == {day: ("SOURCE_A", "SOURCE_C")}
        # Item 4: a linhagem nomeia a origem do número do sol quando a linha diz.
        await session.execute(
            update(DailyClimateObservationRecord)
            .where(DailyClimateObservationRecord.source == "SOURCE_C")
            .values(irradiation_source="OPEN_METEO_SATELLITE")
        )
        await session.commit()
        inputs = await load_cycle_inputs(session, confirmed_bill=bill)
        assert dict(inputs.irradiation_sources) == {
            day: ("OPEN_METEO_SATELLITE", "SOURCE_A")
        }
