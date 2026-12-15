"""Previsão de produção para hoje, amanhã e o mês (ADR-109)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import mplacas.core.secret_box as secret_box_module
import mplacas.dayahead.service as dayahead_service
import mplacas.providers.accounts as accounts_module
import mplacas.telegram.bot_service as bot_service_module
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.climate.open_meteo import OpenMeteoProviderError
from mplacas.climate.open_meteo_forecast import DayWeather, parse_daily_outlook
from mplacas.dayahead.estimate import (
    MIN_YIELD_DAYS,
    DayForecast,
    LiveToday,
    forecast_day,
    project_month,
)
from mplacas.dayahead.messages import (
    digest_line,
    month_message,
    today_message,
    tomorrow_message,
)
from mplacas.dayahead.service import (
    STATUS_LOCATION_MISSING,
    STATUS_NOT_ENOUGH_DAYS,
    STATUS_OK,
    STATUS_WEATHER_UNAVAILABLE,
    DayOutlook,
    forecast_for,
    month_projection,
    read_live_today,
)
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.organizations.db_models import OrganizationRecord
from mplacas.providers.base import DeviceOverview, SolarDevice
from mplacas.reports.daily_digest import gather_daily_digest_metrics, render_daily_digest
from mplacas.telegram.bot_service import TelegramBotService

TODAY = date(2026, 12, 15)
YESTERDAY = TODAY - timedelta(days=1)


@pytest.fixture(autouse=True)
def _clear_outlook_cache():
    dayahead_service._outlook_cache.clear()
    yield
    dayahead_service._outlook_cache.clear()


def _weather(sun: str, clouds: str | None = "40", rain: str | None = "0") -> DayWeather:
    return DayWeather(
        irradiation_kwh_m2=Decimal(sun),
        cloud_cover_percent=Decimal(clouds) if clouds is not None else None,
        precipitation_mm=Decimal(rain) if rain is not None else None,
    )


# --- previsão do tempo ------------------------------------------------------------


def _payload(**daily: Any) -> dict[str, Any]:
    base = {
        "time": ["2026-12-15", "2026-12-16"],
        "shortwave_radiation_sum": [18.0, 21.6],
        "cloud_cover_mean": [80, 10],
        "precipitation_sum": [12.4, 0.0],
    }
    base.update(daily)
    return {"daily_units": {"shortwave_radiation_sum": "MJ/m²"}, "daily": base}


def test_parse_daily_outlook_converts_sun_and_reads_clouds_and_rain() -> None:
    outlook = parse_daily_outlook(_payload())
    assert outlook[date(2026, 12, 15)] == DayWeather(
        irradiation_kwh_m2=Decimal(5),
        cloud_cover_percent=Decimal(80),
        precipitation_mm=Decimal("12.4"),
    )
    assert outlook[date(2026, 12, 16)].irradiation_kwh_m2 == Decimal(6)


def test_parse_daily_outlook_tolerates_missing_clouds_and_skips_days_without_sun() -> None:
    payload = _payload(shortwave_radiation_sum=[18.0, None])
    del payload["daily"]["cloud_cover_mean"]
    outlook = parse_daily_outlook(payload)
    assert list(outlook) == [date(2026, 12, 15)]
    assert outlook[date(2026, 12, 15)].cloud_cover_percent is None


def test_parse_daily_outlook_rejects_impossible_clouds() -> None:
    with pytest.raises(OpenMeteoProviderError):
        parse_daily_outlook(_payload(cloud_cover_mean=[120, 10]))


# --- conta pura ------------------------------------------------------------------


def test_forecast_day_uses_the_median_yield_and_its_deciles() -> None:
    ratios = [Decimal(value) for value in range(1, 11)]  # 1..10 kWh por kWh/m²
    forecast = forecast_day(TODAY, _weather("2"), ratios)
    assert forecast is not None
    assert forecast.kwh == Decimal("11")  # mediana 5,5 × 2
    assert forecast.low_kwh < forecast.kwh < forecast.high_kwh
    assert forecast.low_kwh == Decimal("2.2")
    assert forecast.high_kwh == Decimal("19.8")


def test_forecast_day_needs_enough_recent_days() -> None:
    ratios = [Decimal(4)] * (MIN_YIELD_DAYS - 1) + [Decimal(0)]
    assert forecast_day(TODAY, _weather("5"), ratios) is None


def _forecast(day: date, kwh: str) -> DayForecast:
    value = Decimal(kwh)
    return DayForecast(day=day, kwh=value, low_kwh=value, high_kwh=value, weather=_weather("5"))


def test_project_month_mixes_measured_forecast_and_average() -> None:
    measured = {date(2026, 12, day): Decimal(20) for day in range(1, 15)}
    del measured[date(2026, 12, 3)]  # dia sem produção completa conta pela média
    forecasts = {TODAY + timedelta(days=offset): _forecast(TODAY, "10") for offset in range(5)}
    last_year = {date(2025, 12, day): Decimal(30) for day in range(1, 32)}

    projection = project_month(
        today=TODAY,
        measured_kwh_by_day=measured,
        forecasts=forecasts,
        last_year_kwh_by_day=last_year,
    )
    assert projection is not None
    assert (projection.days_measured, projection.total_kwh) == (13, Decimal(260))
    assert (projection.forecast_days, projection.forecast_kwh) == (5, Decimal(50))
    # 15/12..31/12 são 17 dias: 5 com previsão, 12 pela média, mais o dia 3.
    assert projection.average_days == 13
    assert projection.projected_kwh == Decimal(260) + Decimal(50) + Decimal(20) * 13
    assert projection.last_year_kwh == Decimal(930)


def test_project_month_without_measured_days_or_full_last_year() -> None:
    assert (
        project_month(
            today=date(2026, 12, 1),
            measured_kwh_by_day={},
            forecasts={},
            last_year_kwh_by_day={},
        )
        is None
    )
    projection = project_month(
        today=TODAY,
        measured_kwh_by_day={YESTERDAY: Decimal(20)},
        forecasts={},
        last_year_kwh_by_day={date(2025, 12, 1): Decimal(30)},
    )
    assert projection is not None
    assert projection.last_year_kwh is None


# --- frases -----------------------------------------------------------------------


def test_tomorrow_message() -> None:
    forecast = DayForecast(
        day=TODAY + timedelta(days=1),
        kwh=Decimal("21.44"),
        low_kwh=Decimal("19.01"),
        high_kwh=Decimal("23.12"),
        weather=_weather("6.2", "40", "3.2"),
    )
    text = tomorrow_message(forecast.day, DayOutlook(status=STATUS_OK, forecast=forecast))
    assert text.startswith(
        "Amanhã (qua 16/12) a previsão é de 21,4 kWh, entre 19,0 e 23,1 kWh.\n"
        "Tempo previsto: sol de 6,2 kWh/m², parcialmente nublado, chuva de 3 mm.\n"
    )
    assert "uns 7% num dia típico" in text
    assert text.endswith("Previsão do tempo: Open-Meteo.")


def test_unavailable_messages() -> None:
    day = TODAY + timedelta(days=1)
    assert tomorrow_message(day, DayOutlook(status=STATUS_WEATHER_UNAVAILABLE)) == (
        "Não consegui a previsão do tempo agora. Tente /amanha de novo daqui a pouco."
    )
    assert "localização" in tomorrow_message(day, DayOutlook(status=STATUS_LOCATION_MISSING))
    assert "dias medidos" in tomorrow_message(day, DayOutlook(status=STATUS_NOT_ENOUGH_DAYS))


def test_today_message_with_live_reading_and_without() -> None:
    forecast = _forecast(TODAY, "20")
    outlook = DayOutlook(status=STATUS_OK, forecast=forecast)
    live = LiveToday(
        today_kwh=Decimal("12.34"),
        power_kw=Decimal("2.05"),
        last_update=datetime(2026, 12, 15, 14, 35),
    )
    text = today_message(TODAY, live, outlook)
    assert text.startswith(
        "Hoje até agora (14:35): 12,3 kWh, gerando 2,1 kW.\n"
        "A previsão para o dia inteiro é de 20,0 kWh, entre 20,0 e 20,0 kWh.\n"
    )

    stale = LiveToday(
        today_kwh=Decimal(20), power_kw=Decimal(0), last_update=datetime(2026, 12, 14, 18, 40)
    )
    assert today_message(TODAY, stale, outlook).startswith(
        "Os inversores ainda não mandaram leitura hoje (a última foi em 14/12 às 18:40)."
    )
    offline = today_message(TODAY, None, DayOutlook(status=STATUS_WEATHER_UNAVAILABLE))
    assert offline == (
        "Não consegui ler a NEPViewer agora, então vai só a previsão.\n"
        "Não consegui a previsão do tempo agora. Tente /hoje de novo daqui a pouco."
    )


def test_month_message() -> None:
    measured = {date(2026, 12, day): Decimal(20) for day in range(1, 15)}
    forecasts = {TODAY + timedelta(days=offset): _forecast(TODAY, "10") for offset in range(16)}
    projection = project_month(
        today=TODAY,
        measured_kwh_by_day=measured,
        forecasts=forecasts,
        last_year_kwh_by_day={date(2025, 12, day): Decimal(30) for day in range(1, 32)},
    )
    text = month_message(TODAY, projection, STATUS_OK)
    assert text == (
        "Dezembro até ontem: 280,0 kWh em 14 dias, média de 20,0 kWh por dia.\n"
        "Deve fechar perto de 460 kWh, com a previsão do tempo em 16 dias e a média do mês "
        "em 1 dia.\n"
        "Em dezembro de 2025 foram 930 kWh.\n"
        "Previsão do tempo: Open-Meteo."
    )
    without_weather = project_month(
        today=TODAY,
        measured_kwh_by_day=measured,
        forecasts={},
        last_year_kwh_by_day={},
    )
    assert month_message(TODAY, without_weather, STATUS_WEATHER_UNAVAILABLE) == (
        "Dezembro até ontem: 280,0 kWh em 14 dias, média de 20,0 kWh por dia.\n"
        "Deve fechar perto de 620 kWh, contando os 17 dias que faltam sem previsão do "
        "tempo agora."
    )
    assert month_message(TODAY, None, STATUS_OK) == "Ainda não há dia completo medido em dezembro."


def test_digest_line() -> None:
    forecast = DayForecast(
        day=TODAY,
        kwh=Decimal("21.44"),
        low_kwh=Decimal("19.01"),
        high_kwh=Decimal("23.12"),
        weather=_weather("6.2", "10"),
    )
    assert digest_line(forecast) == (
        "Previsão para hoje: 21,4 kWh, entre 19,0 e 23,1 kWh, dia claro."
    )


# --- banco ------------------------------------------------------------------------


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


async def _plant(
    session: AsyncSession, *, organization_id: uuid.UUID | None = None, located: bool = True
) -> Plant:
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
    plant = Plant(
        name="Usina Weliton",
        organization_id=organization_id,
        latitude=Decimal("-17.76") if located else None,
        longitude=Decimal("-48.0") if located else None,
    )
    session.add(plant)
    await session.flush()
    return plant


async def _seed(session: AsyncSession, plant: Plant, *, start: date, end: date) -> None:
    """Dois inversores, 20 kWh por dia com sol de 5 kWh/m² (aproveitamento 4)."""
    devices = []
    for index in range(2):
        device = Device(plant_id=plant.id, serial_number=f"SN-{index}")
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
        session.add(
            DailyClimateObservationRecord(
                plant_id=plant.id,
                observation_date=day,
                irradiation_kwh_m2=Decimal(5),
                precipitation_mm=Decimal(0),
                source="OPEN_METEO",
            )
        )
        day += timedelta(days=1)
    await session.flush()


class _Fetcher:
    def __init__(self, outlook: dict[date, DayWeather] | None = None, *, fail: bool = False):
        self.outlook = outlook or {
            YESTERDAY: _weather("9"),
            TODAY: _weather("6", "70", "8"),
            TODAY + timedelta(days=1): _weather("5.5", "15", "0"),
        }
        self.fail = fail
        self.calls = 0

    async def __call__(self, latitude: float, longitude: float) -> dict[date, DayWeather]:
        self.calls += 1
        if self.fail:
            raise OpenMeteoProviderError("down")
        return self.outlook


async def test_forecast_for_uses_recent_days_and_caches_the_weather(session) -> None:
    plant = await _plant(session)
    await _seed(session, plant, start=TODAY - timedelta(days=40), end=YESTERDAY)
    fetcher = _Fetcher()

    result = await forecast_for(
        session,
        plant_id=plant.id,
        day=TODAY + timedelta(days=1),
        today=TODAY,
        last_complete_day=YESTERDAY,
        fetcher=fetcher,
    )
    assert result.status == STATUS_OK
    assert result.forecast is not None
    assert result.forecast.kwh == Decimal(22)  # 5,5 × 4

    again = await forecast_for(
        session,
        plant_id=plant.id,
        day=TODAY,
        today=TODAY,
        last_complete_day=YESTERDAY,
        fetcher=fetcher,
    )
    assert again.forecast is not None and again.forecast.kwh == Decimal(24)
    assert fetcher.calls == 1


async def test_forecast_for_reports_why_there_is_no_forecast(session) -> None:
    plant = await _plant(session)
    await _seed(session, plant, start=TODAY - timedelta(days=5), end=YESTERDAY)
    args = {"day": TODAY, "today": TODAY, "last_complete_day": YESTERDAY}

    few = await forecast_for(session, plant_id=plant.id, fetcher=_Fetcher(), **args)
    assert few.status == STATUS_NOT_ENOUGH_DAYS
    dayahead_service._outlook_cache.clear()
    down = await forecast_for(session, plant_id=plant.id, fetcher=_Fetcher(fail=True), **args)
    assert down.status == STATUS_WEATHER_UNAVAILABLE
    off = await forecast_for(session, plant_id=plant.id, fetcher=None, **args)
    assert off.status == STATUS_WEATHER_UNAVAILABLE

    nowhere = await _plant(session, located=False)
    missing = await forecast_for(session, plant_id=nowhere.id, fetcher=_Fetcher(), **args)
    assert missing.status == STATUS_LOCATION_MISSING


async def test_month_projection_reads_the_month_and_last_year(session) -> None:
    plant = await _plant(session)
    await _seed(session, plant, start=date(2025, 12, 1), end=YESTERDAY)

    projection, status = await month_projection(
        session, plant_id=plant.id, today=TODAY, fetcher=_Fetcher()
    )
    assert status == STATUS_OK
    assert projection is not None
    assert (projection.days_measured, projection.total_kwh) == (14, Decimal(280))
    assert projection.forecast_days == 2  # ontem fica de fora da previsão
    assert projection.last_year_kwh == Decimal(620)


async def test_digest_brings_the_forecast_for_the_day_it_arrives(session) -> None:
    plant = await _plant(session)
    await _seed(session, plant, start=TODAY - timedelta(days=40), end=YESTERDAY)

    metrics = await gather_daily_digest_metrics(
        session,
        plant_id=plant.id,
        target_date=YESTERDAY,
        expected_daily_production_kwh=None,
        outlook=_Fetcher(),
    )
    assert metrics.today_forecast is not None
    assert metrics.today_forecast.day == TODAY
    text = render_daily_digest(metrics).text
    assert "Previsão para hoje: 24,0 kWh" in text

    without = await gather_daily_digest_metrics(
        session,
        plant_id=plant.id,
        target_date=YESTERDAY,
        expected_daily_production_kwh=None,
    )
    assert without.today_forecast is None
    assert "Previsão para hoje" not in render_daily_digest(without).text


async def test_telegram_amanha_hoje_e_mes(session, monkeypatch) -> None:
    plant = await _plant(session)
    await _seed(session, plant, start=TODAY - timedelta(days=40), end=YESTERDAY)
    monkeypatch.setattr(bot_service_module, "plant_local_today", lambda _tz: TODAY)

    async def live(_session: AsyncSession, plant_id: uuid.UUID) -> LiveToday:
        assert plant_id == plant.id
        return LiveToday(
            today_kwh=Decimal("8.5"),
            power_kw=Decimal("3.1"),
            last_update=datetime(2026, 12, 15, 11, 5),
        )

    bot = TelegramBotService(session, outlook=_Fetcher(), live_reader=live)
    tomorrow = await bot.handle_command(plant.organization_id, "/amanha")
    assert tomorrow.startswith("Amanhã (qua 16/12) a previsão é de 22,0 kWh")
    assert (await bot.handle_command(plant.organization_id, "/amanhã")) == tomorrow

    today = await bot.handle_command(plant.organization_id, "/hoje")
    assert today.startswith(
        "Hoje até agora (11:05): 8,5 kWh, gerando 3,1 kW.\n"
        "A previsão para o dia inteiro é de 24,0 kWh"
    )
    month = await bot.handle_command(plant.organization_id, "/mes")
    assert month.startswith("Dezembro até ontem: 280,0 kWh em 14 dias")

    # Sem previsão do tempo nem leitura ao vivo, a resposta diz o que faltou.
    plain = TelegramBotService(session)
    assert (await plain.handle_command(plant.organization_id, "/hoje")).startswith(
        "Não consegui ler a NEPViewer agora"
    )


async def test_telegram_previsao_needs_a_single_plant(session) -> None:
    organization_id = uuid.uuid4()
    await _plant(session, organization_id=organization_id)
    await _plant(session, organization_id=organization_id)
    reply = await TelegramBotService(session).handle_command(organization_id, "/mes")
    assert reply.startswith("Não sei de qual usina você quer saber.")
    assert reply.endswith("mande /mes de novo.")


# --- leitura ao vivo ------------------------------------------------------------------


class _Record:
    active = True
    provider = accounts_module.NEPVIEWER


class _Login:
    login = "conta"
    password = "senha"


class _Accounts:
    def __init__(self, session: Any, box: Any) -> None:
        pass

    async def get(self, plant_id: uuid.UUID) -> _Record | None:
        return _Record()

    def open(self, record: _Record) -> _Login:
        return _Login()


class _Client:
    def __init__(self, *, fail: bool = False, slow: bool = False) -> None:
        self.fail = fail
        self.slow = slow
        self.closed = False

    async def list_devices(self) -> list[SolarDevice]:
        return [
            SolarDevice(serial_number=serial, model_name=None, city=None, last_update=None)
            for serial in ("A", "B")
        ]

    async def get_overview(self, serial_number: str) -> DeviceOverview:
        if self.slow:
            await asyncio.sleep(5)
        if self.fail and serial_number == "B":
            raise RuntimeError("offline")
        minute = 10 if serial_number == "A" else 5
        return DeviceOverview(
            serial_number=serial_number,
            current_power_w=Decimal(1500),
            today_energy_kwh=Decimal("4.25"),
            last_update=datetime(2026, 12, 15, 11, minute),
            status=None,
        )

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def fake_accounts(monkeypatch):
    monkeypatch.setattr(accounts_module, "ProviderAccountService", _Accounts)
    monkeypatch.setattr(secret_box_module, "secret_box_from_settings", lambda: object())


async def test_read_live_today_sums_the_inverters(fake_accounts) -> None:
    client = _Client()
    live = await read_live_today(
        None,  # type: ignore[arg-type]
        uuid.uuid4(),
        build_client=lambda *args, **kwargs: client,
    )
    assert live == LiveToday(
        today_kwh=Decimal("8.50"),
        power_kw=Decimal(3),
        last_update=datetime(2026, 12, 15, 11, 5),
    )
    assert client.closed


async def test_read_live_today_gives_nothing_when_an_inverter_fails(fake_accounts) -> None:
    for client, timeout in ((_Client(fail=True), 1.0), (_Client(slow=True), 0.05)):
        live = await read_live_today(
            None,  # type: ignore[arg-type]
            uuid.uuid4(),
            build_client=lambda *args, _c=client, **kwargs: _c,
            timeout_seconds=timeout,
        )
        assert live is None
        assert client.closed


async def test_read_live_today_without_a_connection(monkeypatch) -> None:
    class _NoAccount(_Accounts):
        async def get(self, plant_id: uuid.UUID) -> None:
            return None

    monkeypatch.setattr(accounts_module, "ProviderAccountService", _NoAccount)
    monkeypatch.setattr(secret_box_module, "secret_box_from_settings", lambda: object())

    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("não deveria abrir a NEPViewer")

    assert await read_live_today(None, uuid.uuid4(), build_client=never) is None  # type: ignore[arg-type]
