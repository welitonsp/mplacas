"""Leituras da segunda opinião do PVGIS: cadastro da usina, banco e PVGIS (ADR-110)."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.db.models import Plant
from mplacas.maintenance.service import load_complete_production
from mplacas.pvgis.client import PvgisError, PvgisEstimate, PvgisSystem, fetch_pvcalc
from mplacas.pvgis.compare import PvgisComparison, compare_months

logger = logging.getLogger(__name__)

PvgisFetcher = Callable[[PvgisSystem], Awaitable[PvgisEstimate]]

PVGIS_TIMEOUT_SECONDS = 15.0
#: O esperado do PVGIS só muda com o cadastro; uma semana em memória basta.
PVGIS_CACHE_SECONDS = 7 * 24 * 3600
#: Quantos meses para trás a comparação lê do banco.
HISTORY_MONTHS = 24

STATUS_OK = "OK"
#: Host fora da allowlist, PVGIS fora do ar ou resposta inválida.
STATUS_UNAVAILABLE = "PVGIS_UNAVAILABLE"
#: Falta local, potência, inclinação ou orientação no cadastro da usina.
STATUS_SETUP_MISSING = "SETUP_MISSING"

_cache: dict[PvgisSystem, tuple[float, PvgisEstimate]] = {}
_egress_warning_logged = False


def pvgis_fetcher() -> PvgisFetcher | None:
    """PVcalc do PVGIS, se o host estiver liberado na allowlist."""
    global _egress_warning_logged
    from mplacas.core.config import get_settings
    from mplacas.market.service import bcb_host_allowed

    settings = get_settings()
    base_url = settings.pvgis_base_url
    if not bcb_host_allowed(base_url, settings.external_http_allowed_host_set):
        if not _egress_warning_logged:
            _egress_warning_logged = True
            logger.warning("pvgis_egress_blocked", extra={"base_url": base_url})
        return None

    async def fetch(system: PvgisSystem) -> PvgisEstimate:
        return await fetch_pvcalc(
            system, base_url=base_url, timeout_seconds=PVGIS_TIMEOUT_SECONDS
        )

    return fetch


def plant_system(plant: Plant) -> PvgisSystem | None:
    values = (
        plant.latitude,
        plant.longitude,
        plant.installed_power_kwp,
        plant.array_tilt_degrees,
        plant.array_azimuth_degrees,
    )
    if any(value is None for value in values):
        return None
    latitude, longitude, kwp, tilt, azimuth = values
    assert latitude is not None and longitude is not None and kwp is not None
    assert tilt is not None and azimuth is not None
    if kwp <= 0:
        return None
    return PvgisSystem(
        latitude=latitude,
        longitude=longitude,
        peak_power_kwp=kwp,
        tilt_degrees=tilt,
        azimuth_degrees=azimuth,
    )


async def plant_estimate(
    fetcher: PvgisFetcher | None, system: PvgisSystem, *, plant_id: uuid.UUID
) -> PvgisEstimate | None:
    if fetcher is None:
        return None
    now = time.monotonic()
    cached = _cache.get(system)
    if cached is not None and now - cached[0] < PVGIS_CACHE_SECONDS:
        return cached[1]
    try:
        estimate = await asyncio.wait_for(fetcher(system), timeout=PVGIS_TIMEOUT_SECONDS + 2)
    except (PvgisError, TimeoutError):
        logger.warning("pvgis_unavailable", extra={"plant_id": str(plant_id)})
        return None
    _cache[system] = (now, estimate)
    return estimate


def _months_back(today: date, months: int) -> date:
    index = today.year * 12 + (today.month - 1) - months
    return date(index // 12, index % 12 + 1, 1)


async def pvgis_comparison(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    today: date,
    fetcher: PvgisFetcher | None,
) -> tuple[PvgisComparison | None, str]:
    plant = await session.get(Plant, plant_id)
    system = plant_system(plant) if plant is not None else None
    if system is None:
        return None, STATUS_SETUP_MISSING
    estimate = await plant_estimate(fetcher, system, plant_id=plant_id)
    if estimate is None:
        return None, STATUS_UNAVAILABLE
    production = await load_complete_production(
        session,
        plant_id=plant_id,
        start=_months_back(today, HISTORY_MONTHS),
        end=date(today.year, today.month, 1),
    )
    return compare_months(estimate, production, today=today), STATUS_OK


async def month_expectation(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    month: int,
    fetcher: PvgisFetcher | None,
) -> Decimal | None:
    """kWh que o PVGIS espera para o mês num ano médio, ou ``None``."""
    plant = await session.get(Plant, plant_id)
    system = plant_system(plant) if plant is not None else None
    if system is None:
        return None
    estimate = await plant_estimate(fetcher, system, plant_id=plant_id)
    return estimate.monthly_kwh[month] if estimate is not None else None
