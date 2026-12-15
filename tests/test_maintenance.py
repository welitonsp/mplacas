"""Diário de manutenção (ADR-107): datas, antes e depois, Telegram, resumo e API."""

from __future__ import annotations

import asyncio
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import mplacas.db.session as db_session
import mplacas.maintenance.router as maintenance_router
import mplacas.telegram.bot_service as bot_service_module
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.core.config import get_settings
from mplacas.core.jwt import encode_access_token
from mplacas.core.security import OperationsRole
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, MaintenanceEvent, Plant
from mplacas.main import app
from mplacas.maintenance.effect import (
    STATUS_IMPROVED,
    STATUS_NOT_ENOUGH_DATA,
    STATUS_WAITING,
    STATUS_WITHIN_NORMAL,
    STATUS_WORSENED,
    MaintenanceEffect,
    assess_maintenance_effect,
)
from mplacas.maintenance.messages import effect_sentence, list_message
from mplacas.maintenance.service import (
    KIND_CLEANING,
    KIND_TECHNICIAN_VISIT,
    SOURCE_TELEGRAM,
    InvalidMaintenanceDateError,
    delete_latest_maintenance,
    list_maintenance,
    load_day_yields,
    parse_occurred_on,
    record_maintenance,
    split_date_and_note,
)
from mplacas.organizations.db_models import OrganizationRecord
from mplacas.reports.daily_digest import (
    DailyDigestMetrics,
    gather_daily_digest_metrics,
    render_daily_digest,
)
from mplacas.telegram.bot_service import TelegramBotService

TODAY = date(2026, 12, 15)
EVENT_DAY = date(2026, 12, 1)


# --- datas ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("hoje", TODAY),
        ("Ontem", TODAY - timedelta(days=1)),
        ("anteontem", TODAY - timedelta(days=2)),
        ("10/12", date(2026, 12, 10)),
        ("20/12", date(2025, 12, 20)),
        ("15/12", TODAY),
        ("10/06/2025", date(2025, 6, 10)),
        ("10-06-25", date(2025, 6, 10)),
        ("1.6.2025", date(2025, 6, 1)),
    ],
)
def test_parse_occurred_on_reads_common_forms(token: str, expected: date) -> None:
    assert parse_occurred_on(token, today=TODAY) == expected


@pytest.mark.parametrize("token", ["31/02", "10/13/2025", "16/12/2026", "01/01/2027"])
def test_parse_occurred_on_rejects_impossible_or_future_dates(token: str) -> None:
    with pytest.raises(InvalidMaintenanceDateError):
        parse_occurred_on(token, today=TODAY)


@pytest.mark.parametrize("token", ["lavou", "12", "água"])
def test_parse_occurred_on_ignores_words(token: str) -> None:
    assert parse_occurred_on(token, today=TODAY) is None


def test_split_date_and_note() -> None:
    assert split_date_and_note("", today=TODAY) == (TODAY, None)
    assert split_date_and_note("10/12 lavou  só com água", today=TODAY) == (
        date(2026, 12, 10),
        "lavou só com água",
    )
    assert split_date_and_note("lavou com água", today=TODAY) == (TODAY, "lavou com água")
    assert split_date_and_note("ontem", today=TODAY) == (TODAY - timedelta(days=1), None)
    long_note = "x" * 400
    assert len(split_date_and_note(long_note, today=TODAY)[1] or "") == 280


# --- antes e depois ----------------------------------------------------------


def _yields(before: str, after: str, *, event_day_value: str = "0.1") -> dict[date, Decimal]:
    values = {EVENT_DAY - timedelta(days=offset): Decimal(before) for offset in range(1, 15)}
    values.update({EVENT_DAY + timedelta(days=offset): Decimal(after) for offset in range(1, 8)})
    values[EVENT_DAY] = Decimal(event_day_value)
    return values


def test_effect_waits_until_the_week_after_is_over() -> None:
    effect = assess_maintenance_effect(
        occurred_on=EVENT_DAY,
        day_yields=_yields("3.0", "3.6"),
        last_complete_day=EVENT_DAY + timedelta(days=6),
    )
    assert effect.status == STATUS_WAITING
    assert effect.complete_on == date(2026, 12, 8)
    assert effect.change_percent is None
    assert effect.after_days_used == 6


def test_effect_measures_improvement_and_ignores_the_event_day() -> None:
    effect = assess_maintenance_effect(
        occurred_on=EVENT_DAY,
        day_yields=_yields("3.0", "3.6"),
        last_complete_day=TODAY,
    )
    assert effect.status == STATUS_IMPROVED
    assert effect.change_percent == Decimal("20.0")
    assert effect.before_yield == Decimal("3.000")
    assert effect.after_yield == Decimal("3.600")
    assert (effect.before_days_used, effect.after_days_used) == (14, 7)


def test_effect_flags_a_drop_after_a_visit() -> None:
    effect = assess_maintenance_effect(
        occurred_on=EVENT_DAY, day_yields=_yields("3.0", "2.4"), last_complete_day=TODAY
    )
    assert effect.status == STATUS_WORSENED
    assert effect.change_percent == Decimal("-20.0")


def test_effect_inside_normal_weather_variation_is_not_attributed() -> None:
    effect = assess_maintenance_effect(
        occurred_on=EVENT_DAY, day_yields=_yields("3.0", "3.3"), last_complete_day=TODAY
    )
    assert effect.status == STATUS_WITHIN_NORMAL
    assert effect.change_percent == Decimal("10.0")


def test_effect_at_the_threshold_counts_as_a_change() -> None:
    effect = assess_maintenance_effect(
        occurred_on=EVENT_DAY, day_yields=_yields("2.0", "2.3"), last_complete_day=TODAY
    )
    assert effect.change_percent == Decimal("15.0")
    assert effect.status == STATUS_IMPROVED


def test_effect_needs_enough_complete_days_on_both_sides() -> None:
    few_before = {
        day: value
        for day, value in _yields("3.0", "3.6").items()
        if day >= EVENT_DAY - timedelta(days=6)
    }
    effect = assess_maintenance_effect(
        occurred_on=EVENT_DAY, day_yields=few_before, last_complete_day=TODAY
    )
    assert effect.status == STATUS_NOT_ENOUGH_DATA
    assert effect.before_days_used == 6

    few_after = {
        day: value
        for day, value in _yields("3.0", "3.6").items()
        if day <= EVENT_DAY + timedelta(days=4)
    }
    effect = assess_maintenance_effect(
        occurred_on=EVENT_DAY, day_yields=few_after, last_complete_day=TODAY
    )
    assert effect.status == STATUS_NOT_ENOUGH_DATA
    assert effect.after_days_used == 4


def test_effect_sentences() -> None:
    waiting = MaintenanceEffect(
        status=STATUS_WAITING,
        before_days_used=14,
        after_days_used=2,
        complete_on=date(2026, 12, 22),
    )
    assert effect_sentence(waiting).startswith("O resultado sai depois de 22/12")
    improved = MaintenanceEffect(
        status=STATUS_IMPROVED,
        before_days_used=14,
        after_days_used=7,
        change_percent=Decimal("18.4"),
    )
    assert effect_sentence(improved) == (
        "Na semana depois, a usina aproveitou o sol 18% melhor que nas duas semanas antes."
    )
    worse = MaintenanceEffect(
        status=STATUS_WORSENED,
        before_days_used=14,
        after_days_used=7,
        change_percent=Decimal("-21"),
    )
    assert "21% pior" in effect_sentence(worse)
    normal = MaintenanceEffect(
        status=STATUS_WITHIN_NORMAL,
        before_days_used=14,
        after_days_used=7,
        change_percent=Decimal("-6.2"),
    )
    assert effect_sentence(normal).startswith("Na semana depois, o aproveitamento do sol caiu 6%.")
    assert "até 15%" in effect_sentence(normal)
    missing = MaintenanceEffect(
        status=STATUS_NOT_ENOUGH_DATA, before_days_used=3, after_days_used=7
    )
    assert effect_sentence(missing) == "Faltaram dias com leitura completa para medir o efeito."


def test_list_message_without_entries_explains_the_commands() -> None:
    text = list_message([])
    assert text.startswith("Nenhuma manutenção registrada ainda.")
    assert "/limpeza" in text


# --- banco --------------------------------------------------------------------


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


async def _plant(session: AsyncSession, *, organization_id: uuid.UUID | None = None) -> Plant:
    organization_id = organization_id or uuid.uuid4()
    if await session.get(OrganizationRecord, organization_id) is None:
        session.add(
            OrganizationRecord(
                id=organization_id,
                name="Org",
                slug=f"org-{organization_id.hex[:8]}",
                active=True,
            )
        )
        await session.flush()
    plant = Plant(name="Usina Weliton", organization_id=organization_id)
    session.add(plant)
    await session.flush()
    return plant


async def _devices(session: AsyncSession, plant: Plant, count: int = 2) -> list[uuid.UUID]:
    ids = []
    for index in range(count):
        device = Device(plant_id=plant.id, serial_number=f"SN-{index}")
        session.add(device)
        await session.flush()
        ids.append(device.id)
    return ids


async def _day(
    session: AsyncSession,
    plant: Plant,
    devices: list[uuid.UUID],
    day: date,
    *,
    kwh_each: str,
    irradiation: str | None = "5.0",
    status: DataStatus = DataStatus.CONSOLIDATED,
) -> None:
    for device_id in devices:
        session.add(
            DailyEnergy(
                device_id=device_id,
                production_date=day,
                energy_kwh=Decimal(kwh_each),
                status=status,
            )
        )
    session.add(
        DailyClimateObservationRecord(
            plant_id=plant.id,
            observation_date=day,
            irradiation_kwh_m2=Decimal(irradiation) if irradiation is not None else None,
            precipitation_mm=Decimal("0"),
            source="OPEN_METEO",
        )
    )
    await session.flush()


async def _history(session: AsyncSession, plant: Plant, devices: list[uuid.UUID]) -> None:
    """Duas semanas a 7,5 kWh por inversor e uma semana depois a 9 (sol igual)."""
    for offset in range(1, 15):
        await _day(session, plant, devices, EVENT_DAY - timedelta(days=offset), kwh_each="7.5")
    await _day(session, plant, devices, EVENT_DAY, kwh_each="2")
    for offset in range(1, 8):
        await _day(session, plant, devices, EVENT_DAY + timedelta(days=offset), kwh_each="9")


async def test_day_yields_keep_only_complete_days(session) -> None:
    plant = await _plant(session)
    devices = await _devices(session, plant)
    full = date(2026, 11, 1)
    await _day(session, plant, devices, full, kwh_each="10")
    one_missing = date(2026, 11, 2)
    await _day(session, plant, devices[:1], one_missing, kwh_each="10")
    no_sun = date(2026, 11, 3)
    await _day(session, plant, devices, no_sun, kwh_each="10", irradiation=None)
    provisional = date(2026, 11, 4)
    await _day(session, plant, devices, provisional, kwh_each="10", status=DataStatus.PROVISIONAL)

    yields = await load_day_yields(session, plant_id=plant.id, start=full, end=provisional)

    assert yields == {full: Decimal("4")}


async def test_day_yields_only_expect_devices_active_that_day(session) -> None:
    plant = await _plant(session)
    old, new = await _devices(session, plant)
    old_device = await session.get(Device, old)
    new_device = await session.get(Device, new)
    assert old_device is not None and new_device is not None
    old_device.active_from = date(2026, 1, 1)
    old_device.retired_on = date(2026, 11, 2)
    new_device.active_from = date(2026, 11, 2)
    await session.flush()
    await _day(session, plant, [old], date(2026, 11, 1), kwh_each="10")
    await _day(session, plant, [new], date(2026, 11, 2), kwh_each="15")

    yields = await load_day_yields(
        session, plant_id=plant.id, start=date(2026, 11, 1), end=date(2026, 11, 2)
    )

    assert yields == {date(2026, 11, 1): Decimal("2"), date(2026, 11, 2): Decimal("3")}


async def test_list_maintenance_reads_effect_newest_first(session) -> None:
    plant = await _plant(session)
    devices = await _devices(session, plant)
    await _history(session, plant, devices)
    await record_maintenance(
        session,
        plant_id=plant.id,
        occurred_on=EVENT_DAY,
        kind=KIND_CLEANING,
        note="lavou com água",
        source=SOURCE_TELEGRAM,
    )
    await record_maintenance(
        session,
        plant_id=plant.id,
        occurred_on=TODAY - timedelta(days=2),
        kind=KIND_TECHNICIAN_VISIT,
        note=None,
        source=SOURCE_TELEGRAM,
    )
    other = await _plant(session)
    await record_maintenance(
        session,
        plant_id=other.id,
        occurred_on=EVENT_DAY,
        kind=KIND_CLEANING,
        note=None,
        source=SOURCE_TELEGRAM,
    )

    entries = await list_maintenance(
        session, plant_id=plant.id, last_complete_day=TODAY - timedelta(days=1)
    )

    assert [entry.kind for entry in entries] == [KIND_TECHNICIAN_VISIT, KIND_CLEANING]
    assert entries[0].effect.status == STATUS_WAITING
    cleaning = entries[1]
    assert cleaning.note == "lavou com água"
    assert cleaning.effect.status == STATUS_IMPROVED
    assert cleaning.effect.change_percent == Decimal("20.0")

    limited = await list_maintenance(session, plant_id=plant.id, last_complete_day=TODAY, limit=1)
    assert [entry.kind for entry in limited] == [KIND_TECHNICIAN_VISIT]


async def test_record_rejects_unknown_kind(session) -> None:
    plant = await _plant(session)
    with pytest.raises(ValueError):
        await record_maintenance(
            session,
            plant_id=plant.id,
            occurred_on=TODAY,
            kind="PAINTING",
            note=None,
            source=SOURCE_TELEGRAM,
        )


async def test_delete_latest_removes_only_the_last_recorded(session) -> None:
    plant = await _plant(session)
    assert await delete_latest_maintenance(session, plant_id=plant.id) is None
    first = await record_maintenance(
        session,
        plant_id=plant.id,
        occurred_on=EVENT_DAY,
        kind=KIND_CLEANING,
        note=None,
        source=SOURCE_TELEGRAM,
    )
    await session.commit()
    await asyncio.sleep(1.1)  # recorded_at do SQLite tem resolução de segundo
    second = await record_maintenance(
        session,
        plant_id=plant.id,
        occurred_on=date(2026, 6, 1),
        kind=KIND_CLEANING,
        note=None,
        source=SOURCE_TELEGRAM,
    )
    await session.commit()

    removed = await delete_latest_maintenance(session, plant_id=plant.id)

    assert removed is not None and removed.id == second.id
    remaining = list((await session.scalars(select(MaintenanceEvent.id))).all())
    assert remaining == [first.id]


# --- Telegram -------------------------------------------------------------------


@pytest.fixture
def fixed_today(monkeypatch):
    monkeypatch.setattr(bot_service_module, "plant_local_today", lambda _tz: TODAY)


async def test_telegram_limpeza_records_and_reports_the_result(session, fixed_today) -> None:
    plant = await _plant(session)
    devices = await _devices(session, plant)
    await _history(session, plant, devices)

    reply = await TelegramBotService(session).handle_command(
        plant.organization_id, "/limpeza 01/12 lavou com água"
    )

    assert reply == (
        "Limpeza de 01/12/2026 (lavou com água) registrada.\n\n"
        "Na semana depois, a usina aproveitou o sol 20% melhor que nas duas semanas antes."
    )
    stored = (await session.scalars(select(MaintenanceEvent))).one()
    assert (stored.occurred_on, stored.kind, stored.source) == (
        EVENT_DAY,
        KIND_CLEANING,
        SOURCE_TELEGRAM,
    )


async def test_telegram_visita_without_date_is_today_and_waits(session, fixed_today) -> None:
    plant = await _plant(session)

    reply = await TelegramBotService(session).handle_command(plant.organization_id, "/visita")

    assert reply.startswith(
        "Visita técnica de 15/12/2026 registrada.\n\nO resultado sai depois de 22/12"
    )


async def test_telegram_rejects_a_future_date(session, fixed_today) -> None:
    plant = await _plant(session)

    reply = await TelegramBotService(session).handle_command(
        plant.organization_id, "/manutencao 20/12/2026 troca de cabo"
    )

    assert reply.startswith("Não entendi a data.")
    assert (await session.scalars(select(MaintenanceEvent))).first() is None


async def test_telegram_list_and_undo(session, fixed_today) -> None:
    plant = await _plant(session)
    service = TelegramBotService(session)

    assert (await service.handle_command(plant.organization_id, "/manutencoes")).startswith(
        "Nenhuma manutenção registrada ainda."
    )
    assert (await service.handle_command(plant.organization_id, "/desfazer")) == (
        "Não há manutenção registrada para apagar."
    )
    await service.handle_command(plant.organization_id, "/limpeza ontem")

    listed = await service.handle_command(plant.organization_id, "/manutencoes")
    assert listed.startswith("Últimas manutenções:\n\nLimpeza de 14/12/2026: O resultado sai")

    assert (await service.handle_command(plant.organization_id, "/desfazer")) == (
        "Apaguei a limpeza de 14/12/2026."
    )


async def test_telegram_maintenance_needs_a_single_plant(session, fixed_today) -> None:
    organization_id = uuid.uuid4()
    await _plant(session, organization_id=organization_id)
    await _plant(session, organization_id=organization_id)

    reply = await TelegramBotService(session).handle_command(organization_id, "/limpeza")

    assert reply.startswith("Não sei de qual usina é essa manutenção.")


# --- resumo diário -----------------------------------------------------------------


async def test_digest_tells_the_result_on_the_day_the_week_after_ends(session) -> None:
    plant = await _plant(session)
    devices = await _devices(session, plant)
    await _history(session, plant, devices)
    await record_maintenance(
        session,
        plant_id=plant.id,
        occurred_on=EVENT_DAY,
        kind=KIND_CLEANING,
        note=None,
        source=SOURCE_TELEGRAM,
    )

    target = EVENT_DAY + timedelta(days=7)
    metrics = await gather_daily_digest_metrics(
        session, plant_id=plant.id, target_date=target, expected_daily_production_kwh=None
    )
    assert [entry.effect.status for entry in metrics.maintenance_results] == [STATUS_IMPROVED]
    text = render_daily_digest(metrics).text
    assert (
        "Limpeza de 01/12/2026: Na semana depois, a usina aproveitou o sol 20% melhor "
        "que nas duas semanas antes."
    ) in text

    next_day = await gather_daily_digest_metrics(
        session,
        plant_id=plant.id,
        target_date=target - timedelta(days=1),
        expected_daily_production_kwh=None,
    )
    assert next_day.maintenance_results == ()


def test_digest_without_maintenance_has_no_extra_block() -> None:
    metrics = DailyDigestMetrics(
        plant_id=uuid.uuid4(),
        target_date=TODAY,
        production_kwh=Decimal("20"),
        expected_daily_production_kwh=None,
        irradiation_kwh_m2=None,
        cloud_cover_percent=None,
        rendimento=None,
        rendimento_median=None,
        month_total_kwh=None,
        month_days=None,
        credit_balance_kwh=None,
    )
    assert "Limpeza" not in render_daily_digest(metrics).text


# --- API ----------------------------------------------------------------------------


async def _seed_api(factory) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    async with factory() as db:
        plant = await _plant(db)
        devices = await _devices(db, plant)
        await _history(db, plant, devices)
        await record_maintenance(
            db,
            plant_id=plant.id,
            occurred_on=EVENT_DAY,
            kind=KIND_CLEANING,
            note="lavou com água",
            source=SOURCE_TELEGRAM,
        )
        other_org = uuid.uuid4()
        await _plant(db, organization_id=other_org)
        await db.commit()
        return plant.organization_id, other_org, plant.id


@pytest.fixture
def api_setup(monkeypatch):
    monkeypatch.setenv("MPLACAS_JWT_SECRET", "test-jwt-secret-at-least-32-bytes-long")
    get_settings.cache_clear()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    async def _create() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "SessionFactory", factory)
    monkeypatch.setattr(maintenance_router, "SessionFactory", factory)
    monkeypatch.setattr(maintenance_router, "plant_local_today", lambda _tz: TODAY)
    org_a, org_b, plant_id = asyncio.run(_seed_api(factory))
    yield org_a, org_b, plant_id
    asyncio.run(engine.dispose())
    get_settings.cache_clear()


def test_api_lists_events_with_effect(api_setup) -> None:
    org_a, _org_b, plant_id = api_setup
    token = encode_access_token(uuid.uuid4(), org_a, OperationsRole.READ.value)

    response = TestClient(app).get(
        "/maintenance/events",
        headers={"Authorization": f"Bearer {token}"},
        params={"plant_id": str(plant_id)},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["plant_id"] == str(plant_id)
    assert (body["before_days"], body["after_days"], body["normal_variation_percent"]) == (
        14,
        7,
        "15",
    )
    assert body["events"] == [
        {
            "id": body["events"][0]["id"],
            "occurred_on": "2026-12-01",
            "kind": "CLEANING",
            "note": "lavou com água",
            "source": "TELEGRAM",
            "effect": {
                "status": "IMPROVED",
                "before_days_used": 14,
                "after_days_used": 7,
                "before_yield": "3.000",
                "after_yield": "3.600",
                "change_percent": "20.0",
                "complete_on": "2026-12-08",
            },
        }
    ]


def test_api_does_not_show_another_organization_plant(api_setup) -> None:
    _org_a, org_b, plant_id = api_setup
    token = encode_access_token(uuid.uuid4(), org_b, OperationsRole.ADMIN.value)

    response = TestClient(app).get(
        "/maintenance/events",
        headers={"Authorization": f"Bearer {token}"},
        params={"plant_id": str(plant_id)},
    )

    assert response.status_code in (403, 404)


def _auth(org: uuid.UUID, role: OperationsRole = OperationsRole.ADMIN) -> dict[str, str]:
    return {"Authorization": f"Bearer {encode_access_token(uuid.uuid4(), org, role.value)}"}


def test_api_records_and_deletes_from_the_panel(api_setup) -> None:
    org_a, _org_b, plant_id = api_setup
    client = TestClient(app)
    params = {"plant_id": str(plant_id)}

    created = client.post(
        "/maintenance/events",
        headers=_auth(org_a),
        params=params,
        json={
            "occurred_on": "2026-12-10",
            "kind": "TECHNICIAN_VISIT",
            "note": "  troca   de cabo ",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["occurred_on"], body["kind"], body["note"], body["source"]) == (
        "2026-12-10",
        "TECHNICIAN_VISIT",
        "troca de cabo",
        "API",
    )

    listed = client.get("/maintenance/events", headers=_auth(org_a), params=params).json()
    assert [event["occurred_on"] for event in listed["events"]] == ["2026-12-10", "2026-12-01"]
    assert listed["events"][0]["effect"]["status"] == "WAITING"

    deleted = client.delete(
        f"/maintenance/events/{body['id']}", headers=_auth(org_a), params=params
    )
    assert deleted.status_code == 204
    listed = client.get("/maintenance/events", headers=_auth(org_a), params=params).json()
    assert [event["occurred_on"] for event in listed["events"]] == ["2026-12-01"]
    again = client.delete(
        f"/maintenance/events/{body['id']}", headers=_auth(org_a), params=params
    )
    assert again.status_code == 404


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        ({"occurred_on": "2026-12-16", "kind": "CLEANING"}, "maintenance_date_in_future"),
        ({"occurred_on": "2020-01-01", "kind": "CLEANING"}, "maintenance_date_too_old"),
        ({"occurred_on": "2026-12-10", "kind": "PAINTING"}, None),
        ({"occurred_on": "2026-12-10", "kind": "CLEANING", "note": "x" * 281}, None),
    ],
)
def test_api_rejects_bad_maintenance(api_setup, payload, detail) -> None:
    org_a, _org_b, plant_id = api_setup
    response = TestClient(app).post(
        "/maintenance/events",
        headers=_auth(org_a),
        params={"plant_id": str(plant_id)},
        json=payload,
    )
    assert response.status_code == 422
    if detail is not None:
        assert response.json()["detail"] == detail


def test_api_write_needs_admin_of_the_plant(api_setup) -> None:
    org_a, org_b, plant_id = api_setup
    client = TestClient(app)
    payload = {"occurred_on": "2026-12-10", "kind": "CLEANING"}
    params = {"plant_id": str(plant_id)}
    reader = client.post(
        "/maintenance/events",
        headers=_auth(org_a, OperationsRole.READ),
        params=params,
        json=payload,
    )
    assert reader.status_code == 403
    outsider = client.post(
        "/maintenance/events", headers=_auth(org_b), params=params, json=payload
    )
    assert outsider.status_code in (403, 404)
    event_id = client.get(
        "/maintenance/events", headers=_auth(org_a), params=params
    ).json()["events"][0]["id"]
    assert client.delete(
        f"/maintenance/events/{event_id}", headers=_auth(org_b), params=params
    ).status_code in (403, 404)
