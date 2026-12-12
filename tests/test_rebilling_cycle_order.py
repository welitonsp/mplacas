"""INT-AUD-2026-12 F-10: o refaturamento que vale é a fatura que entrou por último.

A hora em que o snapshot foi gravado não decide: refazer o relatório de uma
fatura antiga não a torna mais nova que a fatura que a substituiu. Empate na
entrada da fatura se resolve pelo id, sempre do mesmo jeito.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mplacas.billing.db_models import BillStatus, UtilityBillRecord
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.intelligence.investor_service import effective_cycle_savings
from mplacas.reports.db_models import MonthlyReportSnapshotRecord
from mplacas.reports.snapshot import (
    MonthlyReportSnapshotRepository,
    materialize_monthly_report_snapshot,
)


def _bill(
    *,
    plant_id: uuid.UUID,
    source_hash: str,
    created_at: datetime,
    cycle_end: date,
    bill_id: uuid.UUID | None = None,
) -> UtilityBillRecord:
    record = UtilityBillRecord(
        plant_id=plant_id,
        distributor="EQUATORIAL_GO",
        reference_month="2026-07",
        cycle_start=date(2026, 7, 1),
        cycle_end=cycle_end,
        billed_days=(cycle_end - date(2026, 7, 1)).days + 1,
        imported_kwh=Decimal("20"),
        injected_kwh=Decimal("40"),
        compensated_kwh=Decimal("20"),
        credit_balance_kwh=Decimal("50"),
        total_amount_brl=Decimal("60"),
        public_lighting_brl=Decimal("30"),
        status=BillStatus.CONFIRMED,
        source_hash=source_hash,
        reviewed_at=datetime(2026, 8, 5, tzinfo=UTC),
        created_at=created_at,
    )
    if bill_id is not None:
        record.id = bill_id
    return record


async def _plant(session: AsyncSession) -> Plant:
    plant = Plant(name="Refaturamento")
    session.add(plant)
    await session.flush()
    device = Device(plant_id=plant.id, serial_number="REBILL-001")
    session.add(device)
    await session.flush()
    session.add(
        DailyEnergy(
            device_id=device.id,
            production_date=date(2026, 7, 31),
            energy_kwh=Decimal("120"),
            status=DataStatus.CONSOLIDATED,
        )
    )
    return plant


async def _snapshot_written_at(
    session: AsyncSession, *, bill_id: uuid.UUID, plant_id: uuid.UUID, written_at: datetime
) -> None:
    snapshot = await materialize_monthly_report_snapshot(
        session, bill_id=bill_id, plant_id=plant_id
    )
    await session.execute(
        update(MonthlyReportSnapshotRecord)
        .where(MonthlyReportSnapshotRecord.id == snapshot.id)
        .values(created_at=written_at)
    )
    await session.flush()


@pytest.mark.asyncio
async def test_rebilled_bill_wins_even_if_the_old_bill_snapshot_was_written_later() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = await _plant(session)
        original = _bill(
            plant_id=plant.id,
            source_hash="1" * 64,
            created_at=datetime(2026, 8, 1, tzinfo=UTC),
            # A fatura refeita pode trazer um fim de ciclo diferente, até
            # anterior: não é o fim do ciclo que decide.
            cycle_end=date(2026, 7, 31),
        )
        rebilled = _bill(
            plant_id=plant.id,
            source_hash="2" * 64,
            created_at=datetime(2026, 8, 20, tzinfo=UTC),
            cycle_end=date(2026, 7, 30),
        )
        session.add_all([original, rebilled])
        await session.commit()

        # O relatório da fatura nova foi gravado antes; o da fatura antiga foi
        # refeito depois. A gravação mais recente não pode ganhar.
        await _snapshot_written_at(
            session,
            bill_id=rebilled.id,
            plant_id=plant.id,
            written_at=datetime(2026, 8, 21, tzinfo=UTC),
        )
        await _snapshot_written_at(
            session,
            bill_id=original.id,
            plant_id=plant.id,
            written_at=datetime(2026, 9, 10, tzinfo=UTC),
        )
        await session.commit()

        repository = MonthlyReportSnapshotRepository(session)
        listed = await repository.list_for_plant(plant_id=plant.id)
        assert [snapshot.report.bill_id for snapshot in listed] == [original.id, rebilled.id]

        latest = await repository.latest(plant_id=plant.id)
        assert latest is not None
        assert latest.report.bill_id == rebilled.id

        recent = await repository.list_recent_for_plant(plant_id=plant.id, limit=1)
        assert [snapshot.report.bill_id for snapshot in recent] == [rebilled.id]

        cycles = effective_cycle_savings(listed, None)
        assert [cycle.report.bill_id for cycle in cycles] == [rebilled.id]

    await engine.dispose()


@pytest.mark.asyncio
async def test_bills_that_entered_at_the_same_time_are_ordered_by_id() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    same_time = datetime(2026, 8, 1, tzinfo=UTC)
    low_id = uuid.UUID("00000000-0000-4000-8000-000000000001")
    high_id = uuid.UUID("ffffffff-ffff-4fff-bfff-ffffffffffff")

    async with factory() as session:
        plant = await _plant(session)
        session.add_all(
            [
                _bill(
                    plant_id=plant.id,
                    source_hash="3" * 64,
                    created_at=same_time,
                    cycle_end=date(2026, 7, 30),
                    bill_id=high_id,
                ),
                _bill(
                    plant_id=plant.id,
                    source_hash="4" * 64,
                    created_at=same_time,
                    cycle_end=date(2026, 7, 31),
                    bill_id=low_id,
                ),
            ]
        )
        await session.commit()

        # O snapshot da fatura de id maior é gravado primeiro, o de id menor
        # depois: a ordem segue o id da fatura, não a gravação.
        await _snapshot_written_at(
            session, bill_id=high_id, plant_id=plant.id, written_at=same_time
        )
        await _snapshot_written_at(
            session,
            bill_id=low_id,
            plant_id=plant.id,
            written_at=datetime(2026, 9, 1, tzinfo=UTC),
        )
        await session.commit()

        listed = await MonthlyReportSnapshotRepository(session).list_for_plant(plant_id=plant.id)
        assert [snapshot.report.bill_id for snapshot in listed] == [low_id, high_id]
        cycles = effective_cycle_savings(listed, None)
        assert [cycle.report.bill_id for cycle in cycles] == [high_id]

    await engine.dispose()


@pytest.mark.asyncio
async def test_same_month_rebill_is_not_the_previous_cycle_of_a_report() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = await _plant(session)
        june = _bill(
            plant_id=plant.id,
            source_hash="5" * 64,
            created_at=datetime(2026, 7, 2, tzinfo=UTC),
            cycle_end=date(2026, 7, 20),
        )
        june.reference_month = "2026-06"
        june.cycle_start = date(2026, 6, 20)
        june.billed_days = (date(2026, 7, 20) - date(2026, 6, 20)).days + 1
        july_original = _bill(
            plant_id=plant.id,
            source_hash="6" * 64,
            created_at=datetime(2026, 8, 1, tzinfo=UTC),
            cycle_end=date(2026, 7, 30),
        )
        july_rebilled = _bill(
            plant_id=plant.id,
            source_hash="7" * 64,
            created_at=datetime(2026, 8, 20, tzinfo=UTC),
            cycle_end=date(2026, 7, 31),
        )
        session.add_all([june, july_original, july_rebilled])
        await session.commit()

        # Antes, o ciclo anterior era a fatura de fim de ciclo imediatamente
        # anterior: a própria fatura de julho substituída, e o relatório
        # falhava ("current cycle must be newer than previous cycle").
        snapshot = await materialize_monthly_report_snapshot(
            session, bill_id=july_rebilled.id, plant_id=plant.id
        )
        assert snapshot.report.trend is not None
        assert snapshot.report.trend.previous_reference_month == "2026-06"

    await engine.dispose()
