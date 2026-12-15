"""Leituras da previsão de produção: banco, previsão do tempo e NEPViewer (ADR-109)."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.climate.open_meteo import OpenMeteoProviderError
from mplacas.climate.open_meteo_forecast import DayWeather, OpenMeteoForecastProvider
from mplacas.dayahead.estimate import (
    YIELD_LOOKBACK_DAYS,
    DayForecast,
    LiveToday,
    MonthProjection,
    forecast_day,
    project_month,
)
from mplacas.db.models import Plant
from mplacas.maintenance.service import load_complete_days, load_complete_production

logger = logging.getLogger(__name__)

OutlookFetcher = Callable[[float, float], Awaitable[dict[date, DayWeather]]]
LiveReader = Callable[[AsyncSession, uuid.UUID], Awaitable[LiveToday | None]]

OUTLOOK_TIMEOUT_SECONDS = 10.0
LIVE_TIMEOUT_SECONDS = 12.0
OUTLOOK_CACHE_SECONDS = 30 * 60

#: Sem previsão do tempo: desligada na allowlist, usina sem local ou falhou.
STATUS_OK = "OK"
STATUS_WEATHER_UNAVAILABLE = "WEATHER_UNAVAILABLE"
STATUS_LOCATION_MISSING = "LOCATION_MISSING"
STATUS_NOT_ENOUGH_DAYS = "NOT_ENOUGH_DAYS"

_outlook_cache: dict[tuple[str, str, date], tuple[float, dict[date, DayWeather]]] = {}
_egress_warning_logged = False


@dataclass(frozen=True, slots=True)
class DayOutlook:
    status: str
    forecast: DayForecast | None = None


def outlook_fetcher() -> OutlookFetcher | None:
    """Previsão do tempo de 16 dias, se o host estiver liberado na allowlist."""
    global _egress_warning_logged
    from mplacas.core.config import get_settings
    from mplacas.market.service import bcb_host_allowed

    settings = get_settings()
    base_url = settings.climate_forecast_base_url
    if not bcb_host_allowed(base_url, settings.external_http_allowed_host_set):
        if not _egress_warning_logged:
            _egress_warning_logged = True
            logger.warning("dayahead_outlook_egress_blocked", extra={"base_url": base_url})
        return None

    async def fetch(latitude: float, longitude: float) -> dict[date, DayWeather]:
        provider = OpenMeteoForecastProvider(
            base_url=base_url,
            timeout_seconds=OUTLOOK_TIMEOUT_SECONDS,
            max_attempts=1,
        )
        return await provider.daily_outlook(latitude=latitude, longitude=longitude)

    return fetch


async def plant_outlook(
    fetcher: OutlookFetcher | None, plant: Plant, today: date
) -> tuple[dict[date, DayWeather], str]:
    """Tempo previsto por dia (de hoje em diante) e o motivo quando não veio."""
    if fetcher is None:
        return {}, STATUS_WEATHER_UNAVAILABLE
    if plant.latitude is None or plant.longitude is None:
        return {}, STATUS_LOCATION_MISSING
    key = (str(plant.latitude), str(plant.longitude), today)
    now = time.monotonic()
    cached = _outlook_cache.get(key)
    if cached is not None and now - cached[0] < OUTLOOK_CACHE_SECONDS:
        return cached[1], STATUS_OK
    try:
        values = await fetcher(float(plant.latitude), float(plant.longitude))
    except (OpenMeteoProviderError, ValueError, TimeoutError):
        logger.warning("dayahead_outlook_unavailable", extra={"plant_id": str(plant.id)})
        return {}, STATUS_WEATHER_UNAVAILABLE
    values = {day: weather for day, weather in values.items() if day >= today}
    for stale in [k for k in _outlook_cache if k[2] != today]:
        del _outlook_cache[stale]
    _outlook_cache[key] = (now, values)
    return values, STATUS_OK


async def recent_yield_ratios(
    session: AsyncSession, *, plant_id: uuid.UUID, last_complete_day: date
) -> list[Decimal]:
    """kWh produzidos por kWh/m² de sol nos dias completos recentes."""
    days = await load_complete_days(
        session,
        plant_id=plant_id,
        start=last_complete_day - timedelta(days=YIELD_LOOKBACK_DAYS - 1),
        end=last_complete_day,
    )
    return [production / sun for production, sun in days.values() if sun > 0]


async def forecast_days(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    today: date,
    last_complete_day: date,
    fetcher: OutlookFetcher | None,
) -> tuple[dict[date, DayForecast], str]:
    """Produção prevista dos dias que a previsão do tempo cobre, a partir de hoje."""
    plant = await session.get(Plant, plant_id)
    if plant is None:
        return {}, STATUS_LOCATION_MISSING
    ratios = await recent_yield_ratios(
        session, plant_id=plant_id, last_complete_day=last_complete_day
    )
    outlook, status = await plant_outlook(fetcher, plant, today)
    if status != STATUS_OK:
        return {}, status
    forecasts: dict[date, DayForecast] = {}
    for day, weather in sorted(outlook.items()):
        forecast = forecast_day(day, weather, ratios)
        if forecast is None:
            return {}, STATUS_NOT_ENOUGH_DAYS
        forecasts[day] = forecast
    return forecasts, STATUS_OK


async def forecast_for(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    day: date,
    today: date,
    last_complete_day: date,
    fetcher: OutlookFetcher | None,
) -> DayOutlook:
    forecasts, status = await forecast_days(
        session,
        plant_id=plant_id,
        today=today,
        last_complete_day=last_complete_day,
        fetcher=fetcher,
    )
    if status != STATUS_OK:
        return DayOutlook(status=status)
    forecast = forecasts.get(day)
    if forecast is None:
        return DayOutlook(status=STATUS_WEATHER_UNAVAILABLE)
    return DayOutlook(status=STATUS_OK, forecast=forecast)


async def month_projection(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    today: date,
    fetcher: OutlookFetcher | None,
) -> tuple[MonthProjection | None, str]:
    """Total do mês até ontem e quanto deve fechar; o status diz se houve tempo."""
    month_start = today.replace(day=1)
    yesterday = today - timedelta(days=1)
    measured = await load_complete_production(
        session, plant_id=plant_id, start=month_start, end=yesterday
    )
    forecasts, status = await forecast_days(
        session, plant_id=plant_id, today=today, last_complete_day=yesterday, fetcher=fetcher
    )
    last_year_start = _same_month_last_year(month_start)
    last_year: dict[date, Decimal] = {}
    if last_year_start is not None:
        last_year_end = _month_end(last_year_start)
        last_year = await load_complete_production(
            session, plant_id=plant_id, start=last_year_start, end=last_year_end
        )
    projection = project_month(
        today=today,
        measured_kwh_by_day=measured,
        forecasts=forecasts,
        last_year_kwh_by_day=last_year,
    )
    return projection, status


def _same_month_last_year(month_start: date) -> date | None:
    try:
        return month_start.replace(year=month_start.year - 1)
    except ValueError:  # pragma: no cover - dia 1 sempre existe
        return None


def _month_end(month_start: date) -> date:
    next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return next_month - timedelta(days=1)


async def read_live_today(
    session: AsyncSession,
    plant_id: uuid.UUID,
    *,
    build_client: Callable[..., Any] | None = None,
    timeout_seconds: float = LIVE_TIMEOUT_SECONDS,
) -> LiveToday | None:
    """Energia de hoje e potência agora, somadas nos inversores da NEPViewer.

    ``None`` quando a usina não tem conexão ativa, a leitura falhou ou passou do
    tempo, ou algum inversor não respondeu: um total parcial confundiria. Nada
    de login, número de série ou valor vai para o log.
    """
    from mplacas.core.secret_box import SecretBoxError, secret_box_from_settings
    from mplacas.providers.accounts import (
        NEPVIEWER,
        ProviderAccountError,
        ProviderAccountService,
    )

    if build_client is None:
        from mplacas.providers.factory import build_client as default_build_client

        build_client = default_build_client

    try:
        service = ProviderAccountService(session, secret_box_from_settings())
        record = await service.get(plant_id)
        if record is None or not record.active or record.provider != NEPVIEWER:
            return None
        login = service.open(record)
    except (ProviderAccountError, SecretBoxError) as exc:
        logger.warning(
            "dayahead_live_credentials_unavailable",
            extra={"plant_id": str(plant_id), "error_code": type(exc).__name__},
        )
        return None

    client = build_client(NEPVIEWER, account=login.login, password=login.password)

    async def read() -> LiveToday | None:
        devices = await client.list_devices()
        if not devices:
            return None
        energy = Decimal(0)
        power_w = Decimal(0)
        updates: list[datetime] = []
        for device in devices:
            overview = await client.get_overview(device.serial_number)
            energy += overview.today_energy_kwh
            power_w += overview.current_power_w
            if overview.last_update is not None:
                updates.append(overview.last_update)
        return LiveToday(
            today_kwh=energy,
            power_kw=power_w / Decimal(1000),
            last_update=min(updates) if updates else None,
        )

    try:
        return await asyncio.wait_for(read(), timeout=timeout_seconds)
    except Exception as exc:  # noqa: BLE001 — sem a leitura, a resposta segue com a previsão
        logger.warning(
            "dayahead_live_unavailable",
            extra={"plant_id": str(plant_id), "error_code": type(exc).__name__},
        )
        return None
    finally:
        try:
            await client.aclose()
        except Exception:  # noqa: BLE001 - fechar não pode derrubar a resposta
            pass
