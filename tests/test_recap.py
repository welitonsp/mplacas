"""Resumo semanal e mensal com recordes (ADR-111)."""

from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import mplacas.pvgis.service as pvgis_service
import mplacas.telegram.bot_service as bot_service_module
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.jobs import notifications
from mplacas.organizations.db_models import OrganizationRecord
from mplacas.pvgis.client import PvgisEstimate, PvgisSystem
from mplacas.recap.estimate import (
    average_change_percent,
    find_records,
    monthly_recap,
    period_stats,
    weekly_recap,
)
from mplacas.recap.messages import monthly_message, records_message, weekly_message
from mplacas.recap.service import last_closed_week_end, send_period_recaps
from mplacas.telegram.bot_service import TelegramBotService


def _flat(start: date, end: date, kwh: str = "20") -> dict[date, Decimal]:
    days: dict[date, Decimal] = {}
    day = start
    while day <= end:
        days[day] = Decimal(kwh)
        day += timedelta(days=1)
    return days


@pytest.fixture(autouse=True)
def _clear_cache():
    pvgis_service._cache.clear()
    yield
    pvgis_service._cache.clear()


# --- aritmética --------------------------------------------------------------------


def test_period_stats_counts_measured_days_best_and_worst() -> None:
    production = _flat(date(2026, 12, 8), date(2026, 12, 14))
    production[date(2026, 12, 10)] = Decimal(25)
    production[date(2026, 12, 13)] = Decimal(12)
    del production[date(2026, 12, 11)]
    stats = period_stats(production, date(2026, 12, 8), date(2026, 12, 14))
    assert stats.days_in_period == 7
    assert stats.days_measured == 6
    assert not stats.complete
    assert stats.total_kwh == Decimal(117)
    assert stats.average_kwh == Decimal("19.5")
    assert (stats.best_day, stats.best_kwh) == (date(2026, 12, 10), Decimal(25))
    assert (stats.worst_day, stats.worst_kwh) == (date(2026, 12, 13), Decimal(12))

    empty = period_stats({}, date(2026, 12, 8), date(2026, 12, 14))
    assert empty.days_measured == 0
    assert empty.average_kwh is None
    assert average_change_percent(stats, empty) is None


def test_records_only_count_whole_weeks_and_months() -> None:
    # 2024-08-15 (quinta) até 2024-10-31: agosto e a semana de 12/08 ficam incompletos.
    production = _flat(date(2024, 8, 15), date(2024, 10, 31))
    production[date(2024, 8, 16)] = Decimal(40)  # dia recorde, mas em semana/mês incompletos
    production[date(2024, 9, 10)] = Decimal(30)  # semana de 09/09 e setembro
    records = find_records(production)
    assert records is not None
    assert records.first_day == date(2024, 8, 15)
    assert (records.best_day, records.best_day_kwh) == (date(2024, 8, 16), Decimal(40))
    assert records.best_week_start == date(2024, 9, 9)
    assert records.best_week_kwh == Decimal(150)
    # setembro (30 dias) 610 kWh x outubro (31 dias) 620 kWh: vence o total.
    assert records.best_month_start == date(2024, 10, 1)
    assert records.best_month_kwh == Decimal(620)
    assert find_records({}) is None


def test_weekly_recap_flags_records_and_compares_daily_average() -> None:
    production = _flat(date(2026, 11, 1), date(2026, 12, 6), "20")
    production.update(_flat(date(2026, 12, 7), date(2026, 12, 13), "22"))
    production[date(2026, 12, 9)] = Decimal(30)
    recap = weekly_recap(production, week_end=date(2026, 12, 13))
    assert recap is not None
    assert recap.day_record
    assert recap.week_record
    change = average_change_percent(recap.week, recap.previous_week)
    assert change is not None
    assert round(change, 1) == Decimal("15.7")  # 23,143 / 20

    text = weekly_message(recap)
    assert text.splitlines()[0] == "Resumo da semana de 07/12 a 13/12/2026"
    assert "Total: 162,0 kWh (23,1 kWh por dia)." in text
    assert "A média por dia ficou 16% acima da semana anterior." in text
    assert "Melhor dia: quarta, 09/12, com 30,0 kWh." in text
    assert "Pior dia: segunda, 07/12, com 22,0 kWh." in text
    assert "Recorde: 30,0 kWh é a maior produção num dia desde novembro de 2026." in text
    assert "Recorde: é a melhor semana desde novembro de 2026." in text


def test_first_and_incomplete_weeks_are_not_records() -> None:
    production = _flat(date(2026, 12, 7), date(2026, 12, 13))
    recap = weekly_recap(production, week_end=date(2026, 12, 13))
    assert recap is not None
    assert not recap.day_record  # não há nada antes para bater
    assert not recap.week_record

    flat = _flat(date(2026, 11, 1), date(2026, 12, 13))
    recap = weekly_recap(flat, week_end=date(2026, 12, 13))
    assert recap is not None
    assert not recap.day_record  # igualar não é bater
    assert not recap.week_record

    production = _flat(date(2026, 11, 1), date(2026, 12, 8), "20")
    production[date(2026, 12, 8)] = Decimal(35)
    recap = weekly_recap(production, week_end=date(2026, 12, 13))
    assert recap is not None
    assert recap.day_record
    assert not recap.week_record  # só 2 dos 7 dias medidos
    text = weekly_message(recap)
    assert "2 de 7 dias medidos" in text
    assert "média por dia ficou" not in text  # menos da metade da semana medida

    assert weekly_recap(production, week_end=date(2026, 12, 20)) is None


def test_monthly_recap_compares_months_and_pvgis_pro_rata() -> None:
    production = _flat(date(2025, 11, 1), date(2025, 11, 30), "16")
    production.update(_flat(date(2026, 10, 1), date(2026, 10, 31), "20"))
    production.update(_flat(date(2026, 11, 1), date(2026, 11, 30), "18"))
    del production[date(2026, 11, 20)]
    recap = monthly_recap(
        production, month_start=date(2026, 11, 1), pvgis_month_kwh=Decimal(600)
    )
    assert recap is not None
    assert recap.month.days_measured == 29
    # 522 kWh medidos ÷ (600 x 29/30) = 90%
    assert recap.pvgis_percent == Decimal(90)
    assert not recap.month_record  # mês incompleto não disputa

    text = monthly_message(recap)
    assert text.splitlines()[0] == "Resumo de novembro/2026"
    assert "Total: 522,0 kWh (18,0 kWh por dia, 29 de 30 dias medidos)." in text
    assert "A média por dia ficou 10% abaixo de outubro/2026." in text
    assert "A média por dia ficou 13% acima de novembro/2025." in text
    assert "o PVGIS espera 600 kWh em novembro" in text
    assert "a usina fez 90% disso." in text

    without_pvgis = monthly_recap(production, month_start=date(2026, 11, 1))
    assert without_pvgis is not None
    assert "PVGIS" not in monthly_message(without_pvgis)


def test_best_month_record_needs_a_whole_month_and_history() -> None:
    production = _flat(date(2026, 9, 1), date(2026, 10, 31), "20")
    production.update(_flat(date(2026, 11, 1), date(2026, 11, 30), "25"))
    recap = monthly_recap(production, month_start=date(2026, 11, 1))
    assert recap is not None
    assert recap.month_record
    assert "Recorde: é o melhor mês desde setembro de 2026." in monthly_message(recap)


def test_records_message() -> None:
    production = _flat(date(2026, 9, 1), date(2026, 11, 30), "20")
    production[date(2026, 10, 7)] = Decimal(31)
    text = records_message(find_records(production))
    assert text.splitlines()[0] == "Recordes da usina desde setembro de 2026"
    assert "Melhor dia: 31,0 kWh em quarta, 07/10/2026." in text
    assert "Melhor semana: 151,0 kWh, de 05/10 a 11/10/2026." in text
    assert "Melhor mês: 631,0 kWh em outubro/2026." in text
    short = records_message(find_records(_flat(date(2026, 12, 10), date(2026, 12, 12))))
    assert "ainda não há semana com os 7 dias medidos" in short
    assert "ainda não há mês com todos os dias medidos" in short
    assert records_message(None).startswith("Ainda não há dias")


def test_last_closed_week_end() -> None:
    assert last_closed_week_end(date(2026, 12, 15)) == date(2026, 12, 13)  # terça
    assert last_closed_week_end(date(2026, 12, 14)) == date(2026, 12, 13)  # segunda
    assert last_closed_week_end(date(2026, 12, 13)) == date(2026, 12, 6)  # domingo


# --- banco, envio e Telegram -------------------------------------------------------


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


async def _plant(session: AsyncSession) -> Plant:
    organization_id = uuid.uuid4()
    session.add(
        OrganizationRecord(
            id=organization_id, name="Org", slug=f"org-{organization_id.hex[:8]}", active=True
        )
    )
    await session.flush()
    plant = Plant(
        name="Usina",
        organization_id=organization_id,
        latitude=Decimal("-17.76"),
        longitude=Decimal("-48.63"),
        installed_power_kwp=Decimal("4.68"),
        array_tilt_degrees=Decimal(25),
        array_azimuth_degrees=Decimal(270),
    )
    session.add(plant)
    await session.flush()
    return plant


async def _seed(session: AsyncSession, plant: Plant, *, start: date, end: date) -> None:
    devices = []
    for index in range(2):
        device = Device(plant_id=plant.id, serial_number=f"SN-{index}-{plant.id.hex[:6]}")
        session.add(device)
        await session.flush()
        devices.append(device.id)
    day = start
    while day <= end:
        for device_id in devices:
            session.add(
                DailyEnergy(
                    device_id=device_id,
                    production_date=day,
                    energy_kwh=Decimal(10),
                    status=DataStatus.CONSOLIDATED,
                )
            )
        day += timedelta(days=1)
    await session.flush()


class _Provider:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send_message(
        self, text: str, *, parse_mode: str | None = None, reply_markup: Any = None
    ) -> None:
        assert parse_mode is None
        self.sent.append(text)


async def _pvgis(_system: PvgisSystem) -> PvgisEstimate:
    return PvgisEstimate(
        monthly_kwh={month: Decimal(600) for month in range(1, 13)},
        yearly_kwh=Decimal(7200),
        radiation_db="PVGIS-SARAH3",
        year_min=2005,
        year_max=2023,
    )


async def test_send_period_recaps_on_sunday_and_month_end(session) -> None:
    plant = await _plant(session)
    await _seed(session, plant, start=date(2026, 10, 1), end=date(2026, 11, 30))
    provider = _Provider()

    # terça: nada a mandar
    assert await send_period_recaps(
        session, plant_id=plant.id, target_date=date(2026, 11, 24), provider=provider
    ) == (False, False)
    assert provider.sent == []

    # domingo 29/11: só o semanal
    assert await send_period_recaps(
        session, plant_id=plant.id, target_date=date(2026, 11, 29), provider=provider
    ) == (True, False)
    assert provider.sent[0].startswith("Resumo da semana de 23/11 a 29/11/2026")

    # segunda 30/11, último dia do mês: só o mensal, com o PVGIS
    assert await send_period_recaps(
        session,
        plant_id=plant.id,
        target_date=date(2026, 11, 30),
        provider=provider,
        pvgis=_pvgis,
    ) == (False, True)
    assert provider.sent[1].startswith("Resumo de novembro/2026")
    assert "Total: 600,0 kWh (20,0 kWh por dia)." in provider.sent[1]
    assert "a usina fez 100% disso." in provider.sent[1]

    # sem nenhum dia medido, nada sai
    assert await send_period_recaps(
        session, plant_id=plant.id, target_date=date(2027, 1, 31), provider=provider
    ) == (False, False)


async def test_telegram_semana_and_recordes(session, monkeypatch) -> None:
    plant = await _plant(session)
    await _seed(session, plant, start=date(2026, 11, 1), end=date(2026, 12, 13))
    monkeypatch.setattr(bot_service_module, "plant_local_today", lambda _tz: date(2026, 12, 15))
    bot = TelegramBotService(session)

    week = await bot.handle_command(plant.organization_id, "/semana")
    assert week.startswith("Resumo da semana de 07/12 a 13/12/2026")
    assert "A média por dia ficou igual à da semana anterior." in week
    assert "Recorde" not in week

    records = await bot.handle_command(plant.organization_id, "/recordes")
    assert records.startswith("Recordes da usina desde novembro de 2026")
    assert "Melhor mês: 600,0 kWh em novembro/2026." in records

    help_text = await bot.handle_command(plant.organization_id, "/ajuda")
    assert "/semana" in help_text
    assert "/recordes" in help_text


# --- job diário --------------------------------------------------------------------


class _Session:
    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


async def _run_digest(send_period_recaps: Any) -> None:
    settings = SimpleNamespace(
        cloud_job_plant_name="Usina",
        telegram_bot_token=SecretStr("token"),
        telegram_alert_chat_id="1",
        timezone="America/Sao_Paulo",
        request_timeout_seconds=5,
    )

    async def _plant_id(_name: str) -> uuid.UUID:
        return uuid.UUID(int=1)

    async def _expected(*_: Any, **__: Any) -> Any:
        return SimpleNamespace(expected=None)

    async def _digest(*_: Any, **__: Any) -> bool:
        return True

    async def _context(_session: Any) -> None:
        return None

    await notifications.run_daily_digest(
        target_date=None,
        get_settings=lambda: settings,  # type: ignore[arg-type,return-value]
        _resolve_plant_id=_plant_id,
        resolve_expected_daily_production=_expected,
        _resolve_target_date=lambda **_: date(2026, 12, 13),
        TelegramAlertProvider=lambda **_: _Provider(),  # type: ignore[arg-type]
        SessionFactory=_Session,  # type: ignore[arg-type]
        set_platform_context=_context,
        send_daily_digest=_digest,
        logger=logging.getLogger("test_recap"),
        send_period_recaps=send_period_recaps,
        pvgis_fetcher=lambda: None,
    )


async def test_daily_job_sends_recaps_and_survives_their_failure(caplog) -> None:
    calls: list[date] = []

    async def _recaps(_session: Any, *, target_date: date, **_: Any) -> tuple[bool, bool]:
        calls.append(target_date)
        return True, False

    await _run_digest(_recaps)
    assert calls == [date(2026, 12, 13)]

    async def _broken(*_: Any, **__: Any) -> tuple[bool, bool]:
        raise RuntimeError("kWh 123 não pode aparecer no log")

    with caplog.at_level(logging.WARNING, logger="test_recap"):
        await _run_digest(_broken)
    failures = [r for r in caplog.records if r.message == "cloud_job_period_recap_failed"]
    assert len(failures) == 1
    assert failures[0].error_type == "RuntimeError"  # type: ignore[attr-defined]
    assert "123" not in caplog.text
