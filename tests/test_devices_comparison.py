"""Testes da comparação entre inversores (ADR-106, ``devices/comparison.py``).

O ponto central: a razão entre dois inversores muda com o sol (o fraco chega
ao teto antes em dia claro), então só uma mudança contra dias de sol parecido
pode virar aviso. Os cenários abaixo reproduzem isso com números pequenos.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.devices.comparison import (
    BASELINE_DAYS,
    CHANGE_IMPROVED,
    CHANGE_STABLE,
    CHANGE_UNKNOWN,
    CHANGE_WORSENED,
    INSUFFICIENT_HISTORY_REASON,
    MISSING_DC_CAPACITY_REASON,
    RECENT_DAYS,
    SINGLE_DEVICE_REASON,
    assess_inverter_comparison,
    gather_inverter_comparison,
)
from mplacas.organizations.db_models import DEFAULT_ORGANIZATION_ID, OrganizationRecord

END = date(2026, 12, 14)
STRONG = uuid.UUID("00000000-0000-0000-0000-00000000000a")
WEAK = uuid.UUID("00000000-0000-0000-0000-00000000000b")
DEVICES = [(STRONG, "86c41950"), (WEAK, "86c41d70")]

#: Dia claro e dia nublado do inversor forte, em kWh/kWp.
SUNNY = Decimal("6.0")
CLOUDY = Decimal("2.0")


def _days() -> list[date]:
    start = END - timedelta(days=RECENT_DAYS - 1 + BASELINE_DAYS)
    return [start + timedelta(days=offset) for offset in range(RECENT_DAYS + BASELINE_DAYS)]


def _production(
    weak_share: Callable[[date, Decimal], Decimal],
    sun: Callable[[date], Decimal] = lambda day: SUNNY if day.toordinal() % 2 else CLOUDY,
) -> dict[uuid.UUID, dict[date, Decimal]]:
    strong: dict[date, Decimal] = {}
    weak: dict[date, Decimal] = {}
    for day in _days():
        reference = sun(day)
        strong[day] = reference
        weak[day] = reference * weak_share(day, reference)
    return {STRONG: strong, WEAK: weak}


def _weather_dependent(day: date, reference: Decimal) -> Decimal:
    """O fraco faz 55% em dia claro e 90% em dia nublado, sempre."""
    return Decimal("0.55") if reference == SUNNY else Decimal("0.90")


def _recent(day: date) -> bool:
    return day > END - timedelta(days=RECENT_DAYS)


def test_sunny_recent_week_alone_does_not_raise_a_false_alarm() -> None:
    # Semana recente toda de sol, histórico misturado: a média simples cairia
    # de ~72% para 55%, mas contra dias de sol parecido nada mudou.
    production = _production(
        _weather_dependent,
        sun=lambda day: SUNNY if _recent(day) or day.toordinal() % 2 else CLOUDY,
    )

    result = assess_inverter_comparison(devices=DEVICES, production=production, end_date=END)

    assert result.available
    assert result.reference_serial_number == "86c41950"
    [item] = result.comparisons
    assert item.serial_number == "86c41d70"
    assert item.recent_ratio_percent == Decimal("55.0")
    assert item.usual_ratio_percent == Decimal("55.0")
    assert item.change_status == CHANGE_STABLE
    assert result.changed() == ()


def test_drop_against_similar_sun_is_reported_as_worsened() -> None:
    def share(day: date, reference: Decimal) -> Decimal:
        return Decimal("0.75") if not _recent(day) else Decimal("0.55")

    result = assess_inverter_comparison(
        devices=DEVICES, production=_production(share), end_date=END
    )

    [item] = result.comparisons
    assert item.recent_ratio_percent == Decimal("55.0")
    assert item.usual_ratio_percent == Decimal("75.0")
    assert item.change_points == Decimal("-20.0")
    assert item.change_status == CHANGE_WORSENED
    assert result.changed() == (item,)


def test_recovery_is_reported_as_improved() -> None:
    def share(day: date, reference: Decimal) -> Decimal:
        return Decimal("0.45") if not _recent(day) else Decimal("0.75")

    result = assess_inverter_comparison(
        devices=DEVICES, production=_production(share), end_date=END
    )

    [item] = result.comparisons
    assert item.change_points == Decimal("30.0")
    assert item.change_status == CHANGE_IMPROVED


def test_change_below_threshold_stays_stable() -> None:
    def share(day: date, reference: Decimal) -> Decimal:
        return Decimal("0.70") if not _recent(day) else Decimal("0.62")

    result = assess_inverter_comparison(
        devices=DEVICES, production=_production(share), end_date=END
    )

    [item] = result.comparisons
    assert item.change_points == Decimal("-8.0")
    assert item.change_status == CHANGE_STABLE


def test_reference_is_the_stronger_inverter_whatever_the_serial_order() -> None:
    # O fraco vem primeiro pelo número de série; a referência continua sendo
    # o que produz mais, e a lista de comparações traz só o outro.
    devices = [(WEAK, "00aaaaaa"), (STRONG, "ffffffff")]
    result = assess_inverter_comparison(
        devices=devices, production=_production(_weather_dependent), end_date=END
    )

    assert result.reference_device_id == STRONG
    assert [item.device_id for item in result.comparisons] == [WEAK]


def test_single_device_has_nothing_to_compare() -> None:
    result = assess_inverter_comparison(
        devices=DEVICES[:1], production=_production(_weather_dependent), end_date=END
    )

    assert result.unavailable_reason == SINGLE_DEVICE_REASON
    assert result.comparisons == ()


def test_too_few_recent_days_is_unknown_not_stable() -> None:
    production = _production(_weather_dependent)
    for day in list(production[WEAK]):
        if _recent(day) and day.day % 3:
            del production[WEAK][day]

    result = assess_inverter_comparison(devices=DEVICES, production=production, end_date=END)

    [item] = result.comparisons
    assert item.change_status == CHANGE_UNKNOWN
    assert item.unavailable_reason == INSUFFICIENT_HISTORY_REASON
    assert item.recent_ratio_percent is None
    assert result.changed() == ()


def test_rainy_days_are_left_out() -> None:
    # Dias em que a referência fez menos de 0,5 kWh/kWp não entram: num dia
    # de chuva a razão vira ruído.
    def sun(day: date) -> Decimal:
        if _recent(day) and day.day % 2:
            return Decimal("0.2")
        return SUNNY if day.toordinal() % 2 else CLOUDY

    production = _production(_weather_dependent, sun=sun)
    result = assess_inverter_comparison(devices=DEVICES, production=production, end_date=END)

    [item] = result.comparisons
    assert item.recent_days_used < RECENT_DAYS


# --- Leitura do banco ----------------------------------------------------------


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def _set_fk_pragma(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db_session_instance:
        yield db_session_instance
    await engine.dispose()


async def _make_plant(session: AsyncSession) -> uuid.UUID:
    if await session.get(OrganizationRecord, DEFAULT_ORGANIZATION_ID) is None:
        session.add(
            OrganizationRecord(
                id=DEFAULT_ORGANIZATION_ID, name="Default", slug="default", active=True
            )
        )
        await session.flush()
    plant = Plant(name="Usina", organization_id=DEFAULT_ORGANIZATION_ID)
    session.add(plant)
    await session.flush()
    return plant.id


async def _make_device(
    session: AsyncSession, plant_id: uuid.UUID, serial: str, dc: str | None
) -> uuid.UUID:
    device = Device(
        plant_id=plant_id,
        serial_number=serial,
        dc_capacity_kwp=Decimal(dc) if dc is not None else None,
    )
    session.add(device)
    await session.flush()
    return device.id


async def _seed(
    session: AsyncSession,
    strong_id: uuid.UUID,
    weak_id: uuid.UUID,
    *,
    weak_share: Callable[[date], Decimal],
    status: DataStatus = DataStatus.CONSOLIDATED,
) -> None:
    for day in _days():
        strong_kwh = Decimal("14.0") if day.toordinal() % 2 else Decimal("5.0")
        session.add_all(
            [
                DailyEnergy(
                    device_id=strong_id, production_date=day, energy_kwh=strong_kwh, status=status
                ),
                DailyEnergy(
                    device_id=weak_id,
                    production_date=day,
                    energy_kwh=strong_kwh * weak_share(day),
                    status=status,
                ),
            ]
        )
    await session.flush()


async def test_gather_reads_consolidated_production_per_kwp(session: AsyncSession) -> None:
    plant_id = await _make_plant(session)
    weak_id = await _make_device(session, plant_id, "86c41d70", "2.340")
    strong_id = await _make_device(session, plant_id, "86c41950", "2.340")
    await _seed(
        session,
        strong_id,
        weak_id,
        weak_share=lambda day: Decimal("0.55") if _recent(day) else Decimal("0.75"),
    )

    result = await gather_inverter_comparison(session, plant_id=plant_id, end_date=END)

    assert result.reference_device_id == strong_id
    [item] = result.comparisons
    assert item.device_id == weak_id
    assert item.recent_ratio_percent == Decimal("55.0")
    assert item.usual_ratio_percent == Decimal("75.0")
    assert item.change_status == CHANGE_WORSENED


async def test_gather_ignores_provisional_readings(session: AsyncSession) -> None:
    plant_id = await _make_plant(session)
    strong_id = await _make_device(session, plant_id, "86c41950", "2.340")
    weak_id = await _make_device(session, plant_id, "86c41d70", "2.340")
    await _seed(
        session,
        strong_id,
        weak_id,
        weak_share=lambda day: Decimal("0.75"),
        status=DataStatus.PROVISIONAL,
    )

    result = await gather_inverter_comparison(session, plant_id=plant_id, end_date=END)

    assert result.unavailable_reason == INSUFFICIENT_HISTORY_REASON


async def test_gather_refuses_to_mix_known_and_missing_dc_capacity(
    session: AsyncSession,
) -> None:
    plant_id = await _make_plant(session)
    strong_id = await _make_device(session, plant_id, "86c41950", "2.340")
    weak_id = await _make_device(session, plant_id, "86c41d70", None)
    await _seed(session, strong_id, weak_id, weak_share=lambda day: Decimal("0.75"))

    result = await gather_inverter_comparison(session, plant_id=plant_id, end_date=END)

    assert result.unavailable_reason == MISSING_DC_CAPACITY_REASON


async def test_gather_compares_kwh_when_no_inverter_has_dc_capacity(
    session: AsyncSession,
) -> None:
    plant_id = await _make_plant(session)
    strong_id = await _make_device(session, plant_id, "86c41950", None)
    weak_id = await _make_device(session, plant_id, "86c41d70", None)
    await _seed(session, strong_id, weak_id, weak_share=lambda day: Decimal("0.75"))

    result = await gather_inverter_comparison(session, plant_id=plant_id, end_date=END)

    [item] = result.comparisons
    assert item.recent_ratio_percent == Decimal("75.0")
    assert item.change_status == CHANGE_STABLE


async def test_gather_with_one_device_is_unavailable(session: AsyncSession) -> None:
    plant_id = await _make_plant(session)
    await _make_device(session, plant_id, "86c41950", "2.340")

    result = await gather_inverter_comparison(session, plant_id=plant_id, end_date=END)

    assert result.unavailable_reason == SINGLE_DEVICE_REASON
