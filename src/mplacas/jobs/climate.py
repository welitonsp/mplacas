"""Operational climate routines, with explicit runtime dependencies."""

from __future__ import annotations

import argparse
import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import date

from mplacas.core.config import Settings
from mplacas.climate.open_meteo import OpenMeteoHistoricalProvider as ClimateProvider
from mplacas.organizations.db_models import DEFAULT_ORGANIZATION_ID


def _handle_collect_climate(
    args: argparse.Namespace,
    *,
    get_settings: Callable[[], Settings],
    OpenMeteoHistoricalProvider: type[ClimateProvider],
    _list_organization_plants: Callable[[uuid.UUID], Awaitable[list[tuple[uuid.UUID, str]]]],
    logger: logging.Logger,
) -> int:
    from mplacas.climate.history_job import run_climate_history

    settings = get_settings()
    start = date.fromisoformat(args.start_date)
    end = date.fromisoformat(args.end_date)

    async def _run() -> list[str]:
        provider = OpenMeteoHistoricalProvider(
            base_url=str(settings.climate_archive_base_url),
            satellite_base_url=settings.climate_satellite_url,
            timeout_seconds=settings.request_timeout_seconds,
        )
        plants = await _list_organization_plants(DEFAULT_ORGANIZATION_ID)
        return await run_climate_history(
            start=start,
            end=end,
            plants=plants,
            provider=provider,
            maximum_days=settings.climate_maximum_backfill_days,
        )

    failures = asyncio.run(_run())
    if failures:
        logger.error("climate_history_failures", extra={"failures": failures})
        return 1
    return 0


def _handle_recalculate_analyses(
    args: argparse.Namespace,
    *,
    _list_organization_plants: Callable[[uuid.UUID], Awaitable[list[tuple[uuid.UUID, str]]]],
    logger: logging.Logger,
) -> int:
    """Recalcula PR, linha de base e perdas de um intervalo, sem alertas (E-06)."""
    from mplacas.orchestration.history_recalculation import run_history_recalculation

    start = date.fromisoformat(args.start_date)
    end = date.fromisoformat(args.end_date)
    if end < start:
        raise ValueError("end date cannot be before start date")

    async def _run() -> list[str]:
        plants = await _list_organization_plants(DEFAULT_ORGANIZATION_ID)
        return await run_history_recalculation(start=start, end=end, plants=plants)

    failures = asyncio.run(_run())
    if failures:
        logger.error("history_recalculation_failures", extra={"failures": failures})
        return 1
    return 0
