"""Segunda opinião do PVGIS (ADR-110)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import mplacas.pvgis.service as pvgis_service
import mplacas.telegram.bot_service as bot_service_module
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.organizations.db_models import OrganizationRecord
from mplacas.pvgis.client import (
    PvgisError,
    PvgisEstimate,
    PvgisSystem,
    fetch_pvcalc,
    parse_pvcalc,
)
from mplacas.pvgis.compare import (
    VERDICT_SLIGHTLY_BELOW,
    VERDICT_WELL_BELOW,
    VERDICT_WITHIN,
    compare_months,
)
from mplacas.pvgis.messages import comparison_message, direction_label, unavailable_message
from mplacas.pvgis.service import (
    STATUS_OK,
    STATUS_SETUP_MISSING,
    STATUS_UNAVAILABLE,
    month_expectation,
    pvgis_comparison,
)
from mplacas.telegram.bot_service import TelegramBotService

TODAY = date(2026, 12, 15)


@pytest.fixture(autouse=True)
def _clear_cache():
    pvgis_service._cache.clear()
    yield
    pvgis_service._cache.clear()


def _payload(**overrides: Any) -> dict[str, Any]:
    monthly = [
        {"month": month, "E_d": 20.0, "E_m": 600.0 + month, "H(i)_d": 5.5, "SD_m": 40.0}
        for month in range(1, 13)
    ]
    payload: dict[str, Any] = {
        "inputs": {
            "meteo_data": {
                "radiation_db": "PVGIS-SARAH3",
                "year_min": 2005,
                "year_max": 2023,
            }
        },
        "outputs": {
            "monthly": {"fixed": monthly},
            "totals": {"fixed": {"E_y": 7278.0}},
        },
    }
    payload.update(overrides)
    return payload


def _estimate(per_month: str = "600") -> PvgisEstimate:
    value = Decimal(per_month)
    return PvgisEstimate(
        monthly_kwh={month: value for month in range(1, 13)},
        yearly_kwh=value * 12,
        radiation_db="PVGIS-SARAH3",
        year_min=2005,
        year_max=2023,
    )


SYSTEM = PvgisSystem(
    latitude=Decimal("-17.76"),
    longitude=Decimal("-48.63"),
    peak_power_kwp=Decimal("4.68"),
    tilt_degrees=Decimal(25),
    azimuth_degrees=Decimal(270),
)


# --- cliente ---------------------------------------------------------------------


def test_system_params_use_the_pvgis_aspect() -> None:
    params = SYSTEM.params()
    assert params["aspect"] == "90"  # oeste
    assert params["angle"] == "25"
    assert params["peakpower"] == "4.68"
    assert params["usehorizon"] == "1"
    assert params["loss"] == "14"
    north = PvgisSystem(
        latitude=Decimal(-17),
        longitude=Decimal(-48),
        peak_power_kwp=Decimal(1),
        tilt_degrees=Decimal(20),
        azimuth_degrees=Decimal(0),
    )
    assert north.pvgis_aspect == Decimal(-180)


def test_parse_pvcalc_reads_months_total_and_source() -> None:
    estimate = parse_pvcalc(_payload())
    assert estimate.monthly_kwh[1] == Decimal("601.0")
    assert estimate.monthly_kwh[12] == Decimal("612.0")
    assert list(estimate.monthly_kwh) == list(range(1, 13))
    assert estimate.yearly_kwh == Decimal("7278.0")
    assert (estimate.radiation_db, estimate.year_min, estimate.year_max) == (
        "PVGIS-SARAH3",
        2005,
        2023,
    )


def test_parse_pvcalc_sums_months_without_total_and_tolerates_missing_inputs() -> None:
    payload = _payload()
    del payload["outputs"]["totals"]
    del payload["inputs"]
    estimate = parse_pvcalc(payload)
    assert estimate.yearly_kwh == sum(Decimal(600 + m) for m in range(1, 13))
    assert estimate.radiation_db is None


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"outputs": {}},
        {"outputs": {"monthly": {"fixed": [{"month": 1, "E_m": 10}]}}},
        {"outputs": {"monthly": {"fixed": [{"month": 13, "E_m": 10}] * 12}}},
        {"outputs": {"monthly": {"fixed": [{"month": 1, "E_m": 10}] * 12}}},
        {"outputs": {"monthly": {"fixed": [{"month": m, "E_m": -1} for m in range(1, 13)]}}},
        {"outputs": {"monthly": {"fixed": [{"month": m, "E_m": "x"} for m in range(1, 13)]}}},
    ],
)
def test_parse_pvcalc_rejects_bad_payloads(payload: Any) -> None:
    with pytest.raises(PvgisError):
        parse_pvcalc(payload)


async def test_fetch_pvcalc_sends_the_system_and_wraps_errors() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_payload())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        estimate = await fetch_pvcalc(SYSTEM, client=client)
    assert estimate.yearly_kwh == Decimal("7278.0")
    assert seen[0].url.params["aspect"] == "90"
    assert seen[0].url.params["outputformat"] == "json"

    def failing(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(529)

    async with httpx.AsyncClient(transport=httpx.MockTransport(failing)) as client:
        with pytest.raises(PvgisError):
            await fetch_pvcalc(SYSTEM, client=client)


# --- comparação ------------------------------------------------------------------


def _days(start: date, end: date, kwh: str) -> dict[date, Decimal]:
    out: dict[date, Decimal] = {}
    day = start
    while day <= end:
        out[day] = Decimal(kwh)
        day += timedelta(days=1)
    return out


def test_compare_months_uses_closed_months_with_enough_days() -> None:
    production = {
        **_days(date(2025, 11, 1), date(2025, 11, 30), "18"),  # 540 de 600: 90%
        **_days(date(2025, 12, 1), date(2025, 12, 20), "20"),  # 20 de 31 dias: fica fora
        **_days(date(2026, 1, 1), date(2026, 1, 25), "20"),  # 25 de 31: proporcional
        **_days(date(2026, 12, 1), date(2026, 12, 14), "20"),  # mês em andamento: fora
    }
    result = compare_months(_estimate(), production, today=TODAY)
    assert [m.month_start for m in result.months] == [date(2025, 11, 1), date(2026, 1, 1)]
    november, january = result.months
    assert november.percent == Decimal(90)
    assert january.days_measured == 25
    assert january.expected_kwh == Decimal(600) * 25 / 31
    # Novembro de 2025 fica fora dos últimos 12 meses fechados (dez/2025 a nov/2026).
    assert result.summary_months == 1
    assert result.summary_measured_kwh == Decimal(500)
    assert result.current_month_expected_kwh == Decimal(600)


def test_compare_months_summary_covers_only_the_last_twelve_months() -> None:
    production = _days(date(2025, 1, 1), date(2026, 11, 30), "20")
    result = compare_months(_estimate(), production, today=TODAY)
    assert len(result.months) == 23
    assert result.summary_months == 12
    assert result.summary_expected_kwh == sum(
        (m.expected_kwh for m in result.months[-12:]), Decimal(0)
    )


@pytest.mark.parametrize(
    ("daily", "verdict"),
    [("20", VERDICT_WITHIN), ("18", VERDICT_SLIGHTLY_BELOW), ("15", VERDICT_WELL_BELOW)],
)
def test_verdict_bands(daily: str, verdict: str) -> None:
    production = _days(date(2026, 11, 1), date(2026, 11, 30), daily)
    assert compare_months(_estimate(), production, today=TODAY).verdict == verdict


def test_no_closed_month_has_no_verdict() -> None:
    result = compare_months(_estimate(), {}, today=TODAY)
    assert result.summary_percent is None
    assert result.verdict is None


# --- frases ----------------------------------------------------------------------


def test_direction_label() -> None:
    assert direction_label(Decimal(270)) == "oeste"
    assert direction_label(Decimal(0)) == "norte"
    assert direction_label(Decimal(350)) == "norte"
    assert direction_label(Decimal(30)) == "nordeste"


def test_comparison_message() -> None:
    production = {
        **_days(date(2026, 10, 1), date(2026, 10, 31), "18"),
        **_days(date(2026, 11, 1), date(2026, 11, 28), "18"),
    }
    text = comparison_message(
        compare_months(_estimate(), production, today=TODAY), SYSTEM, current_month=12
    )
    assert text.startswith(
        "Segunda opinião do PVGIS (Comissão Europeia), pela localização, inclinação de "
        "25° voltada para oeste e sombra do relevo."
    )
    assert "Num ano médio a usina deveria gerar 7.200 kWh." in text
    assert "Nos 2 meses medidos dos últimos 12 gerou 1.062 kWh, 92% do que o PVGIS espera" in text
    assert "Está um pouco abaixo do esperado." in text
    assert "out/2026: 558 / 600 kWh (93%)" in text
    assert "nov/2026: 504 / 560 kWh (90%, 28 de 30 dias medidos)" in text
    assert "Para dezembro o PVGIS espera 600 kWh num ano médio." in text
    assert "(PVGIS-SARAH3, 2005 a 2023)" in text


def test_comparison_message_without_closed_months() -> None:
    empty = compare_months(_estimate(), {}, today=TODAY)
    text = comparison_message(empty, SYSTEM, current_month=12)
    assert "Ainda não há mês fechado com medição suficiente para comparar." in text
    assert "Mês a mês" not in text


def test_unavailable_messages() -> None:
    assert "falta no cadastro" in unavailable_message(STATUS_SETUP_MISSING)
    assert unavailable_message(STATUS_UNAVAILABLE).startswith("O PVGIS não respondeu agora.")


# --- banco e Telegram -----------------------------------------------------------


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


async def _plant(session: AsyncSession, *, configured: bool = True) -> Plant:
    organization_id = uuid.uuid4()
    session.add(
        OrganizationRecord(
            id=organization_id, name="Org", slug=f"org-{organization_id.hex[:8]}", active=True
        )
    )
    await session.flush()
    plant = Plant(
        name="Usina Weliton",
        organization_id=organization_id,
        latitude=Decimal("-17.76"),
        longitude=Decimal("-48.63"),
        installed_power_kwp=Decimal("4.68"),
        array_tilt_degrees=Decimal(25) if configured else None,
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


class _Fetcher:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.systems: list[PvgisSystem] = []

    async def __call__(self, system: PvgisSystem) -> PvgisEstimate:
        self.systems.append(system)
        if self.fail:
            raise PvgisError("down")
        return _estimate()


async def test_pvgis_comparison_reads_the_plant_and_caches_pvgis(session) -> None:
    plant = await _plant(session)
    await _seed(session, plant, start=date(2026, 10, 1), end=date(2026, 12, 14))
    fetcher = _Fetcher()
    result, status = await pvgis_comparison(
        session, plant_id=plant.id, today=TODAY, fetcher=fetcher
    )
    assert status == STATUS_OK
    assert result is not None
    assert [m.month_start for m in result.months] == [date(2026, 10, 1), date(2026, 11, 1)]
    assert result.months[0].measured_kwh == Decimal(620)
    assert fetcher.systems == [SYSTEM]

    expected = await month_expectation(session, plant_id=plant.id, month=12, fetcher=fetcher)
    assert expected == Decimal(600)
    assert len(fetcher.systems) == 1  # veio da memória


async def test_pvgis_comparison_explains_what_is_missing(session) -> None:
    plant = await _plant(session, configured=False)
    assert await pvgis_comparison(
        session, plant_id=plant.id, today=TODAY, fetcher=_Fetcher()
    ) == (None, STATUS_SETUP_MISSING)

    configured = await _plant(session)
    assert await pvgis_comparison(
        session, plant_id=configured.id, today=TODAY, fetcher=_Fetcher(fail=True)
    ) == (None, STATUS_UNAVAILABLE)
    assert await pvgis_comparison(
        session, plant_id=configured.id, today=TODAY, fetcher=None
    ) == (None, STATUS_UNAVAILABLE)
    assert (
        await month_expectation(session, plant_id=configured.id, month=12, fetcher=None)
        is None
    )


async def test_telegram_pvgis_and_mes(session, monkeypatch) -> None:
    plant = await _plant(session)
    await _seed(session, plant, start=date(2026, 10, 1), end=date(2026, 12, 14))
    monkeypatch.setattr(bot_service_module, "plant_local_today", lambda _tz: TODAY)

    bot = TelegramBotService(session, pvgis=_Fetcher())
    text = await bot.handle_command(plant.organization_id, "/pvgis")
    assert text.startswith("Segunda opinião do PVGIS")
    assert "out/2026: 620 / 600 kWh (103%)" in text
    assert "Está dentro do esperado." in text

    month = await bot.handle_command(plant.organization_id, "/mes")
    assert "Num ano médio, o PVGIS espera 600 kWh em dezembro." in month

    plain = TelegramBotService(session)
    assert (await plain.handle_command(plant.organization_id, "/pvgis")).startswith(
        "O PVGIS não respondeu agora."
    )
    assert "PVGIS" not in await plain.handle_command(plant.organization_id, "/mes")
    assert "/pvgis" in await plain.handle_command(plant.organization_id, "/ajuda")


def test_pvgis_fetcher_respects_the_allowlist(monkeypatch) -> None:
    from mplacas.core import config

    settings = config.get_settings()
    assert pvgis_service.pvgis_fetcher() is not None
    monkeypatch.setattr(
        settings, "external_http_allowed_hosts", "api.open-meteo.com", raising=False
    )
    monkeypatch.setattr(pvgis_service, "_egress_warning_logged", True)
    assert pvgis_service.pvgis_fetcher() is None
