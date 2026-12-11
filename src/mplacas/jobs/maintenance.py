"""Operational maintenance routines, with explicit runtime dependencies."""

from __future__ import annotations

import logging
import sys
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mplacas.core.config import Settings
from mplacas.retention.service import RetentionService as RetentionServiceType
from mplacas.retention.service import RetentionWindows
from mplacas.retention.timeseries_service import TimeSeriesRetentionService as TimeseriesService
from mplacas.retention.timeseries_service import TimeSeriesRetentionWindows
from mplacas.jobs.public_log import OperatorError, _migration_failure_summary
from mplacas.jobs.common import CommandRunner


async def run_retention(
    *,
    get_settings: Callable[[], Settings],
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    RetentionService: type[RetentionServiceType],
    TimeSeriesRetentionService: type[TimeseriesService],
    logger: logging.Logger,
) -> None:
    settings = get_settings()
    windows = RetentionWindows(
        job_runs_days=settings.retention_job_runs_days,
        pipeline_executions_days=settings.retention_pipeline_executions_days,
        outbox_events_days=settings.retention_outbox_events_days,
        collection_tasks_days=settings.retention_collection_tasks_days,
        alert_delivery_records_days=settings.retention_alert_delivery_records_days,
        auth_sessions_days=settings.retention_auth_sessions_days,
        login_rate_limits_days=settings.retention_login_rate_limits_days,
        user_invitations_days=settings.retention_user_invitations_days,
    )
    ts_windows = TimeSeriesRetentionWindows(
        daily_energy_days=settings.retention_daily_energy_days,
        climate_observations_days=settings.retention_climate_observations_days,
    )
    logger.info("cloud_job_retention_started")
    async with SessionFactory() as session:
        await set_platform_context(session)
        report = await RetentionService(session).purge(windows=windows)
        energy_deleted, climate_deleted = await TimeSeriesRetentionService(session).purge(
            windows=ts_windows
        )
        await session.commit()
    logger.info(
        "cloud_job_retention_completed",
        extra={
            "total_deleted": report.total_deleted + energy_deleted + climate_deleted,
            "by_table": {
                **{o.table: o.deleted for o in report.outcomes},
                "daily_energy": energy_deleted,
                "daily_climate_observations": climate_deleted,
            },
        },
    )


async def run_smoke_check(
    *,
    validate_operational_config: bool = False,
    _validate_operational_settings: Callable[[], None],
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    logger: logging.Logger,
) -> None:
    """Fail fast when a deployed job cannot reach the configured database."""

    if validate_operational_config:
        _validate_operational_settings()
    async with SessionFactory() as session:
        await set_platform_context(session)
        await session.execute(text("SELECT 1"))
    logger.info("cloud_job_smoke_completed")


def _validate_operational_settings(
    *,
    get_settings: Callable[[], Settings],
    _required_decimal: Callable[[Decimal | None, str], Decimal],
) -> None:
    """Validate every setting required by the scheduled cycle without revealing values."""

    settings = get_settings()
    missing: list[str] = []
    if settings.provider_secret_keys is None or not (
        settings.provider_secret_keys.get_secret_value().strip()
    ):
        missing.append("MPLACAS_PROVIDER_SECRET_KEYS")
    if settings.telegram_bot_token is None or not (
        settings.telegram_bot_token.get_secret_value().strip()
    ):
        missing.append("MPLACAS_TELEGRAM_BOT_TOKEN")
    if not settings.telegram_alert_chat_id or not settings.telegram_alert_chat_id.strip():
        missing.append("MPLACAS_TELEGRAM_ALERT_CHAT_ID")
    if not settings.cloud_job_plant_name or not settings.cloud_job_plant_name.strip():
        missing.append("MPLACAS_CLOUD_JOB_PLANT_NAME")
    if settings.cloud_job_expected_daily_production_kwh is None:
        missing.append("MPLACAS_CLOUD_JOB_EXPECTED_DAILY_PRODUCTION_KWH")
    if missing:
        raise OperatorError("missing operational configuration: " + ", ".join(missing))
    _required_decimal(
        settings.cloud_job_expected_daily_production_kwh,
        "MPLACAS_CLOUD_JOB_EXPECTED_DAILY_PRODUCTION_KWH",
    )
    if settings.cloud_job_expected_cycle_production_kwh is not None:
        _required_decimal(
            settings.cloud_job_expected_cycle_production_kwh,
            "MPLACAS_CLOUD_JOB_EXPECTED_CYCLE_PRODUCTION_KWH",
        )


async def run_report_export_drain(
    *,
    batch_size: int = 10,
    drain_report_exports: Callable[..., Awaitable[Any]],
    logger: logging.Logger,
) -> None:
    logger.info("cloud_job_report_export_drain_started")
    result = await drain_report_exports(batch_size=batch_size)
    logger.info(
        "cloud_job_report_export_drain_completed",
        extra={
            "claimed": result.claimed,
            "completed": result.completed,
            "failed": result.failed,
        },
    )
    if result.failed:
        raise OperatorError(f"{result.failed} report export task(s) failed")


async def run_collection_drain(
    *,
    drain_collection_queue: Callable[..., Awaitable[Any]],
    logger: logging.Logger,
) -> None:
    logger.info("cloud_job_collection_drain_started")
    result = await drain_collection_queue()
    logger.info(
        "cloud_job_collection_drain_completed",
        extra={
            "claimed": result.claimed,
            "completed": result.completed,
            "rescheduled": result.rescheduled,
            "failed": result.failed,
        },
    )


def run_migrations(
    *,
    runner: CommandRunner | None = None,
    get_settings: Callable[[], Settings],
    _run_command: CommandRunner,
    logger: logging.Logger,
) -> int:
    settings = get_settings()
    command_runner = runner or _run_command
    logger.info("cloud_job_migration_started")
    result = command_runner(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        {"MPLACAS_DATABASE_URL": settings.database_url},
    )
    if result.returncode != 0:
        logger.error("cloud_job_migration_failed", extra={"returncode": result.returncode})
        raise OperatorError(_migration_failure_summary(result.stderr))
    logger.info("cloud_job_migration_completed")
    return 0
