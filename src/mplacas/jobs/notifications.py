"""Operational notifications routines, with explicit runtime dependencies."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mplacas.core.config import Settings
from mplacas.alerts.job import AlertJobSummary
from mplacas.alerts.telegram import TelegramAlertProvider as TelegramProvider
from mplacas.jobs.public_log import OperatorError


async def run_daily_digest(
    *,
    target_date: str | None,
    now: datetime | None = None,
    get_settings: Callable[[], Settings],
    _resolve_plant_id: Callable[[str], Awaitable[uuid.UUID]],
    resolve_expected_daily_production: Callable[..., Awaitable[Any]],
    _resolve_target_date: Callable[..., date],
    TelegramAlertProvider: type[TelegramProvider],
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    send_daily_digest: Callable[..., Awaitable[Any]],
    logger: logging.Logger,
    outlook_fetcher: Callable[[], Any] | None = None,
    send_period_recaps: Callable[..., Awaitable[Any]] | None = None,
    pvgis_fetcher: Callable[[], Any] | None = None,
) -> None:
    settings = get_settings()
    plant_name = settings.cloud_job_plant_name
    if plant_name is None or not plant_name.strip():
        raise OperatorError("MPLACAS_CLOUD_JOB_PLANT_NAME is required")
    plant_id = await _resolve_plant_id(plant_name)
    token = settings.telegram_bot_token
    chat_id = settings.telegram_alert_chat_id
    if token is None or not chat_id:
        raise OperatorError("Telegram alert delivery must be configured for daily digest")

    resolved_date = _resolve_target_date(
        target_date=target_date,
        timezone_name=settings.timezone,
        now=now,
    )
    provider = TelegramAlertProvider(
        bot_token=token.get_secret_value(),
        chat_id=chat_id,
        timeout_seconds=settings.request_timeout_seconds,
    )

    logger.info(
        "cloud_job_daily_digest_started",
        extra={"plant_id": str(plant_id), "target_date": resolved_date.isoformat()},
    )
    async with SessionFactory() as session:
        await set_platform_context(session)
        # A mesma produção esperada que as telas e os alertas usam (ADR-068),
        # calculada por usina. Sem expectativa defensável, o resumo sai sem a
        # comparação em vez de usar um número fixo que divergiria do painel.
        resolution = await resolve_expected_daily_production(
            session, plant_id=plant_id, today=resolved_date
        )
        expected_daily: Decimal | None = (
            resolution.expected.expected_daily_production_kwh
            if resolution.expected is not None
            else None
        )
        sent = await send_daily_digest(
            session,
            plant_id=plant_id,
            target_date=resolved_date,
            expected_daily_production_kwh=expected_daily,
            provider=provider,
            # Previsão de produção do dia que começa (ADR-109); sem ela, a
            # linha some e o resumo sai igual.
            outlook=outlook_fetcher() if outlook_fetcher is not None else None,
        )
        # Resumo semanal (segunda) e mensal (dia 1), ADR-111. Uma falha aqui
        # não derruba o resumo diário, que já saiu; o log público leva só o
        # tipo do erro, nunca números de produção.
        weekly_sent = monthly_sent = False
        if send_period_recaps is not None:
            try:
                weekly_sent, monthly_sent = await send_period_recaps(
                    session,
                    plant_id=plant_id,
                    target_date=resolved_date,
                    provider=provider,
                    pvgis=pvgis_fetcher() if pvgis_fetcher is not None else None,
                )
            except Exception as exc:
                logger.warning(
                    "cloud_job_period_recap_failed",
                    extra={"plant_id": str(plant_id), "error_type": type(exc).__name__},
                )
    logger.info(
        "cloud_job_daily_digest_completed",
        extra={
            "plant_id": str(plant_id),
            "target_date": resolved_date.isoformat(),
            "sent": sent,
            "weekly_recap_sent": weekly_sent,
            "monthly_recap_sent": monthly_sent,
        },
    )


async def run_outbox_dispatch(
    *,
    get_settings: Callable[[], Settings],
    TelegramAlertProvider: type[TelegramProvider],
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    dispatch_due_alert_outbox: Callable[..., Awaitable[AlertJobSummary]],
    _destination_ref: Callable[[str], str],
    logger: logging.Logger,
) -> AlertJobSummary:
    settings = get_settings()
    token = settings.telegram_bot_token
    chat_id = settings.telegram_alert_chat_id
    if token is None or not chat_id:
        raise OperatorError("Telegram alert delivery must be configured for outbox dispatch")
    provider = TelegramAlertProvider(
        bot_token=token.get_secret_value(),
        chat_id=chat_id,
        timeout_seconds=settings.request_timeout_seconds,
    )
    async with SessionFactory() as session:
        await set_platform_context(session)
        summary = await dispatch_due_alert_outbox(
            session,
            provider=provider,
            destination_ref=_destination_ref(chat_id),
            limit=settings.outbox_dispatch_batch_size,
            max_attempts=settings.outbox_max_attempts,
            stale_after=timedelta(minutes=settings.outbox_stale_lock_timeout_minutes),
        )
    logger.info(
        "cloud_job_outbox_dispatch_completed",
        extra={
            "evaluated": summary.evaluated,
            "sent": summary.sent,
            "skipped": summary.skipped,
            "failed": summary.failed,
        },
    )
    if summary.failed:
        raise OperatorError("one or more outbox deliveries failed")
    return summary
