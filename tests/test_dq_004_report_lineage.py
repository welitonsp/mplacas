"""DQ-004: monthly reports record the exact inputs that produced them."""

from __future__ import annotations

import json
import uuid
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import fields, replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mplacas.billing.db_models import BillStatus, UtilityBillRecord
from mplacas.billing.read_repository import ConfirmedBillReadRepository
from mplacas.data_quality import QUALITY_CONTRACT_VERSION
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.core.authorization import PlantScope
from mplacas.intelligence.cycle_service import CycleInputs, load_cycle_inputs
from mplacas.intelligence.dashboard_cache import fingerprint_loaded_cycles
from mplacas.intelligence.executive_service import (
    EnergyCycleNotFoundError,
    build_executive_dashboard_for_bill,
)
from mplacas.reports.db_models import MonthlyReportSnapshotRecord
from mplacas.reports.lineage import LINEAGE_VERSION, UNKNOWN_SOURCE, cycle_lineage
from mplacas.reports.lineage_codec import deserialize_lineage, serialize_lineage
from mplacas.reports.projection import build_monthly_report_for_bill
from mplacas.reports.report_projection import project_executive_dashboard
from mplacas.reports.snapshot import (
    MonthlyReportSnapshotRepository,
    ReportSnapshotIntegrityError,
    _canonical_payload,
    _payload_sha256,
    materialize_monthly_report_snapshot,
)


def _bill(*, plant_id: uuid.UUID, month: str, day: date, source_hash: str) -> UtilityBillRecord:
    return UtilityBillRecord(
        plant_id=plant_id,
        distributor="EQUATORIAL_GO",
        reference_month=month,
        cycle_start=day,
        cycle_end=day,
        billed_days=1,
        imported_kwh=Decimal("20"),
        injected_kwh=Decimal("40"),
        compensated_kwh=Decimal("20"),
        credit_balance_kwh=Decimal("50"),
        total_amount_brl=Decimal("60"),
        public_lighting_brl=Decimal("30"),
        status=BillStatus.CONFIRMED,
        source_hash=source_hash,
        reviewed_at=datetime(2026, 7, 19, tzinfo=UTC),
    )


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as active:
        yield active
    await engine.dispose()


async def _plant_with_two_bills(
    session: AsyncSession,
) -> tuple[Plant, UtilityBillRecord, UtilityBillRecord, DailyEnergy]:
    plant = Plant(name="Lineage plant")
    session.add(plant)
    await session.flush()
    nep = Device(plant_id=plant.id, serial_number="LIN-NEP")
    legacy = Device(plant_id=plant.id, serial_number="LIN-LEGACY")
    session.add_all([nep, legacy])
    await session.flush()
    june = _bill(plant_id=plant.id, month="2026-06", day=date(2026, 6, 30), source_hash="a" * 64)
    july = _bill(plant_id=plant.id, month="2026-07", day=date(2026, 7, 31), source_hash="b" * 64)
    july_nep = DailyEnergy(
        device_id=nep.id,
        production_date=date(2026, 7, 31),
        energy_kwh=Decimal("60"),
        status=DataStatus.CONSOLIDATED,
        source="NEPVIEWER",
    )
    session.add_all(
        [
            june,
            july,
            DailyEnergy(
                device_id=nep.id,
                production_date=date(2026, 6, 30),
                energy_kwh=Decimal("50"),
                status=DataStatus.CONSOLIDATED,
                source="NEPVIEWER",
            ),
            DailyEnergy(
                device_id=legacy.id,
                production_date=date(2026, 6, 30),
                energy_kwh=Decimal("40"),
                status=DataStatus.CONSOLIDATED,
            ),
            july_nep,
            DailyEnergy(
                device_id=legacy.id,
                production_date=date(2026, 7, 31),
                energy_kwh=Decimal("45"),
                status=DataStatus.CONSOLIDATED,
            ),
        ]
    )
    await session.commit()
    return plant, june, july, july_nep


async def test_report_numbers_match_the_dashboard_path_and_lineage_names_the_inputs(
    session: AsyncSession,
) -> None:
    plant, june, july, _ = await _plant_with_two_bills(session)

    report = await build_monthly_report_for_bill(session, bill_id=july.id, plant_id=plant.id)
    legacy = project_executive_dashboard(
        await build_executive_dashboard_for_bill(session, bill_id=july.id, plant_id=plant.id)
    )

    # Reading each cycle once must not change a single number.
    assert replace(report, lineage=None) == legacy
    lineage = report.lineage
    assert lineage is not None
    assert lineage.lineage_version == LINEAGE_VERSION
    assert lineage.quality_contract_version == QUALITY_CONTRACT_VERSION
    assert lineage.current_cycle.bill_id == july.id
    assert lineage.previous_cycle is not None
    assert lineage.previous_cycle.bill_id == june.id

    repository = ConfirmedBillReadRepository(session)
    july_bill = await repository.by_id(july.id, plant_id=plant.id)
    june_bill = await repository.by_id(june.id, plant_id=plant.id)
    assert july_bill is not None and june_bill is not None
    july_inputs = await load_cycle_inputs(session, confirmed_bill=july_bill)
    june_inputs = await load_cycle_inputs(session, confirmed_bill=june_bill)
    # Same digest as the dashboard cache key: one identity for "these inputs".
    assert lineage.inputs_sha256 == fingerprint_loaded_cycles((july_inputs, june_inputs))
    assert lineage.current_cycle.inputs_sha256 == fingerprint_loaded_cycles((july_inputs,))
    assert lineage.current_cycle.window_readings == len(july_inputs.readings)
    assert dict(lineage.current_cycle.reading_sources) == dict(
        Counter(r.source for r in july_inputs.readings)
    )
    assert len(lineage.current_cycle.reading_sources) == 2  # two distinct sources

    # Legacy rows with no recorded source are counted, never dropped.
    legacy_inputs = replace(
        july_inputs,
        readings=tuple(replace(r, source=None) for r in july_inputs.readings),
    )
    assert cycle_lineage(legacy_inputs).reading_sources == (
        (UNKNOWN_SOURCE, len(july_inputs.readings)),
    )


async def test_lineage_is_deterministic_and_changes_with_any_input(session: AsyncSession) -> None:
    plant, _, july, july_nep = await _plant_with_two_bills(session)

    first = await build_monthly_report_for_bill(session, bill_id=july.id, plant_id=plant.id)
    again = await build_monthly_report_for_bill(session, bill_id=july.id, plant_id=plant.id)
    assert _canonical_payload(first) == _canonical_payload(again)

    july_nep.energy_kwh = Decimal("61")
    await session.flush()
    changed = await build_monthly_report_for_bill(session, bill_id=july.id, plant_id=plant.id)

    assert first.lineage is not None and changed.lineage is not None
    assert changed.lineage.inputs_sha256 != first.lineage.inputs_sha256
    assert changed.lineage.current_cycle.inputs_sha256 != first.lineage.current_cycle.inputs_sha256


async def test_first_bill_has_no_previous_cycle(session: AsyncSession) -> None:
    plant, june, _, _ = await _plant_with_two_bills(session)

    report = await build_monthly_report_for_bill(session, bill_id=june.id, plant_id=plant.id)

    assert report.trend is None
    assert report.lineage is not None
    assert report.lineage.previous_cycle is None
    assert report.lineage.current_cycle.bill_id == june.id


async def test_materialized_snapshot_persists_and_reloads_its_lineage(
    session: AsyncSession,
) -> None:
    plant, _, july, _ = await _plant_with_two_bills(session)

    snapshot = await materialize_monthly_report_snapshot(
        session, bill_id=july.id, plant_id=plant.id
    )
    reloaded = await MonthlyReportSnapshotRepository(session).by_bill_id(july.id, plant_id=plant.id)

    assert snapshot.report.lineage is not None
    assert reloaded is not None
    assert reloaded.report == snapshot.report
    assert reloaded.payload_sha256 == snapshot.payload_sha256


async def test_snapshot_written_before_lineage_stays_byte_identical(session: AsyncSession) -> None:
    plant, _, july, _ = await _plant_with_two_bills(session)
    report = replace(
        await build_monthly_report_for_bill(session, bill_id=july.id, plant_id=plant.id),
        lineage=None,
    )
    old_payload = _canonical_payload(report)
    assert '"lineage"' not in old_payload
    session.add(
        MonthlyReportSnapshotRecord(
            plant_id=plant.id,
            bill_id=july.id,
            reference_month=report.reference_month,
            schema_version=report.schema_version,
            calculation_version=report.calculation_version,
            payload_json=old_payload,
            payload_sha256=_payload_sha256(old_payload),
        )
    )
    await session.commit()

    stored = await MonthlyReportSnapshotRepository(session).by_bill_id(july.id, plant_id=plant.id)

    assert stored is not None
    assert stored.report.lineage is None
    assert _canonical_payload(stored.report) == old_payload
    # Existing snapshots are never rebuilt just because lineage now exists.
    again = await materialize_monthly_report_snapshot(session, bill_id=july.id, plant_id=plant.id)
    assert again.id == stored.id
    assert again.report.lineage is None


@pytest.mark.parametrize(
    "tamper",
    [
        lambda lineage: lineage["current_cycle"].update(window_readings="3"),
        lambda lineage: lineage["current_cycle"].update(window_readings=True),
        lambda lineage: lineage["current_cycle"].update(reading_sources=[["NEPVIEWER"]]),
        lambda lineage: lineage.update(current_cycle="x"),
        lambda lineage: lineage.pop("inputs_sha256"),
        lambda lineage: lineage["current_cycle"].update(full_tariff_brl_kwh=1.2),
        lambda lineage: lineage["current_cycle"].update(irradiation_sources="OPEN_METEO"),
        lambda lineage: lineage.clear() or lineage.update(x=1),
    ],
)
async def test_malformed_lineage_is_an_integrity_error(session: AsyncSession, tamper) -> None:
    plant, _, july, _ = await _plant_with_two_bills(session)
    report = await build_monthly_report_for_bill(session, bill_id=july.id, plant_id=plant.id)
    payload = json.loads(_canonical_payload(report))
    tamper(payload["lineage"])
    # Checksum recomputed, so only the structure check can catch it.
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    session.add(
        MonthlyReportSnapshotRecord(
            plant_id=plant.id,
            bill_id=july.id,
            reference_month=report.reference_month,
            schema_version=report.schema_version,
            calculation_version=report.calculation_version,
            payload_json=payload_json,
            payload_sha256=_payload_sha256(payload_json),
        )
    )
    await session.commit()

    with pytest.raises(ReportSnapshotIntegrityError):
        await MonthlyReportSnapshotRepository(session).by_bill_id(july.id, plant_id=plant.id)


async def test_codec_round_trips(session: AsyncSession) -> None:
    plant, _, july, _ = await _plant_with_two_bills(session)
    report = await build_monthly_report_for_bill(session, bill_id=july.id, plant_id=plant.id)
    assert report.lineage is not None

    encoded = json.loads(json.dumps(serialize_lineage(report.lineage)))

    assert deserialize_lineage(encoded) == report.lineage
    assert deserialize_lineage(None) is None


async def test_unknown_bill_still_raises_not_found(session: AsyncSession) -> None:
    plant, _, _, _ = await _plant_with_two_bills(session)

    with pytest.raises(EnergyCycleNotFoundError):
        await build_monthly_report_for_bill(session, bill_id=uuid.uuid4(), plant_id=plant.id)


def test_lineage_that_is_not_an_object_is_rejected() -> None:
    with pytest.raises(TypeError):
        deserialize_lineage(["not", "an", "object"])


async def test_plant_scope_is_enforced_on_the_new_path(session: AsyncSession) -> None:
    plant, june, july, _ = await _plant_with_two_bills(session)

    allowed = await build_monthly_report_for_bill(
        session, bill_id=july.id, plant_id=plant.id, plant_scope=PlantScope.restricted([plant.id])
    )
    assert allowed.lineage is not None
    assert allowed.lineage.previous_cycle is not None
    assert allowed.lineage.previous_cycle.bill_id == june.id

    with pytest.raises(EnergyCycleNotFoundError):
        await build_monthly_report_for_bill(
            session,
            bill_id=july.id,
            plant_id=plant.id,
            plant_scope=PlantScope.restricted([uuid.uuid4()]),
        )


def test_digested_input_shape_is_pinned_to_the_lineage_version() -> None:
    """The digest hashes every CycleInputs field. Adding, removing or renaming
    one changes the digest of identical data, so digests of different
    versions are not comparable: bump LINEAGE_VERSION together with this list."""
    assert LINEAGE_VERSION == "DQ_004_V1"
    assert [item.name for item in fields(CycleInputs)] == [
        "confirmed_bill",
        "readings",
        "irradiation",
        "full_tariff",
        "operating_periods",
        "irradiation_sources",
    ]
