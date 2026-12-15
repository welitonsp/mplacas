"""Operational pipeline routines, with explicit runtime dependencies."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mplacas.core.config import Settings
from mplacas.alerts.models import AlertSeverity
from mplacas.alerts.telegram import TelegramAlertProvider as TelegramProvider
from mplacas.climate.open_meteo import OpenMeteoHistoricalProvider as ClimateProvider
from mplacas.orchestration.db_models import PipelineExecutionStatus
from mplacas.jobs.public_log import OperatorError, _operator_reason


class _NoPipelineHistoryError(OperatorError):
    """A usina ainda não tem nenhuma execução da análise diária."""


async def run_operational_watchdog(
    *,
    now: datetime | None = None,
    _list_pipeline_plants: Callable[[], Awaitable[list[tuple[uuid.UUID, str, bool]]]],
    _check_plant_pipeline_health: Callable[..., Awaitable[None]],
    logger: logging.Logger,
) -> None:
    """Fail closed when the daily pipeline heartbeat is unhealthy, for every plant.

    ADR-069 § E9: iterates every plant of ``DEFAULT_ORGANIZATION_ID`` instead
    of the single plant named by ``MPLACAS_CLOUD_JOB_PLANT_NAME``. One plant
    being unhealthy does not skip the health check of the others; the job
    still fails closed (non-zero exit) if any plant is unhealthy, after every
    plant has been checked.
    """
    current_time = now or datetime.now(UTC)
    plants = await _list_pipeline_plants()
    if not plants:
        raise OperatorError("no plants found for the default organization")

    problems: list[str] = []
    for plant_id, _plant_name, is_owner_plant in plants:
        try:
            await _check_plant_pipeline_health(
                plant_id=plant_id, current_time=current_time
            )
        except _NoPipelineHistoryError:
            if not is_owner_plant:
                # ADR-093: usina de cliente recém-conectada ainda não passou pela
                # primeira análise diária — não é falha, é espera.
                logger.info(
                    "cloud_job_operational_watchdog_client_plant_waiting_first_run",
                    extra={"plant_id": str(plant_id)},
                )
                continue
            logger.error(
                "cloud_job_operational_watchdog_plant_unhealthy",
                extra={
                    "plant_id": str(plant_id),
                    "error_code": _NoPipelineHistoryError.__name__,
                },
            )
            problems.append(f"plant {plant_id}: daily pipeline has no execution history")
        except RuntimeError as exc:
            logger.error(
                "cloud_job_operational_watchdog_plant_unhealthy",
                extra={
                    "plant_id": str(plant_id),
                    "error_code": type(exc).__name__,
                },
            )
            problems.append(f"plant {plant_id}: {_operator_reason(exc)}")

    if problems:
        raise OperatorError(
            "operational watchdog found unhealthy plant(s): " + "; ".join(problems)
        )


async def _check_plant_pipeline_health(
    *,
    plant_id: uuid.UUID, current_time: datetime,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    get_latest_pipeline_execution: Callable[..., Awaitable[Any]],
    logger: logging.Logger,
) -> None:
    async with SessionFactory() as session:
        await set_platform_context(session)
        latest = await get_latest_pipeline_execution(session, plant_id=plant_id)
    if latest is None:
        raise _NoPipelineHistoryError("daily pipeline has no execution history")
    if latest.status == PipelineExecutionStatus.FAILED:
        raise OperatorError("latest daily pipeline execution failed")
    if latest.status == PipelineExecutionStatus.RUNNING:
        started_at = latest.started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=UTC)
        if current_time - started_at > timedelta(minutes=30):
            raise OperatorError("latest daily pipeline execution is stuck")
        logger.info(
            "cloud_job_operational_watchdog_running_pipeline",
            extra={"plant_id": str(plant_id), "execution_id": str(latest.execution_id)},
        )
        return
    finished_at = latest.finished_at
    if finished_at is None:
        raise OperatorError("successful daily pipeline execution has no finish timestamp")
    if finished_at.tzinfo is None:
        finished_at = finished_at.replace(tzinfo=UTC)
    age = current_time - finished_at
    if age > timedelta(hours=26):
        raise OperatorError("latest daily pipeline execution is delayed beyond 26 hours")
    logger.info(
        "cloud_job_operational_watchdog_healthy",
        extra={
            "plant_id": str(plant_id),
            "execution_id": str(latest.execution_id),
            "pipeline_age_seconds": max(0, int(age.total_seconds())),
        },
    )


async def run_daily_pipeline(
    *,
    target_date: str | None,
    now: datetime | None = None,
    get_settings: Callable[[], Settings],
    _resolve_target_date: Callable[..., date],
    OpenMeteoHistoricalProvider: type[ClimateProvider],
    TelegramAlertProvider: type[TelegramProvider],
    _list_pipeline_plants: Callable[[], Awaitable[list[tuple[uuid.UUID, str, bool]]]],
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    resolve_expected_daily_production: Callable[..., Awaitable[Any]],
    run_ledger_backed_daily_pipeline: Callable[..., Awaitable[Any]],
    _destination_ref: Callable[[str], str],
    logger: logging.Logger,
    record_next_bill_forecast: Callable[..., Awaitable[Any]] | None = None,
) -> None:
    """Run the ledger-backed daily pipeline for every plant of the default org.

    ADR-069 § E9: no longer resolves a single plant from
    ``MPLACAS_CLOUD_JOB_PLANT_NAME``; iterates every plant belonging to
    ``DEFAULT_ORGANIZATION_ID`` instead, sequentially, one new session (and
    one commit/rollback boundary) per plant -- same discipline as the § E.11.4
    HTTP fan-out. A failure on one plant is logged and does not stop the
    others; the job exits non-zero at the end if any plant failed.

    ``MPLACAS_CLOUD_JOB_EXPECTED_DAILY_PRODUCTION_KWH`` is no longer read
    here: a single environment value cannot describe N differently-sized
    plants (ADR-068/ADR-069 § E.11.1 achado C). Each plant resolves its own
    expectation via ``resolve_expected_daily_production``.

    A plant without a derivable expectation is **not** skipped outright: the
    climate/POA collection, performance calculation and seasonal baseline
    steps still run for it (this is precisely how the baseline accumulates
    the history it needs to eventually exist). Only the alert dispatch step
    -- which requires the expectation to score anomaly severity -- is
    skipped for that plant; ``run_daily_energy_pipeline`` handles this
    itself when ``expected_daily_production_kwh`` is ``None``. Skipping the
    whole plant here would create a permanent deadlock for any plant that
    has never had a baseline: no baseline -> no expectation -> plant
    skipped -> performance/baseline step never runs -> no baseline forever
    (ADR-069 § E9 correction).
    """
    settings = get_settings()
    token = settings.telegram_bot_token
    chat_id = settings.telegram_alert_chat_id
    if token is None or not chat_id:
        raise OperatorError("Telegram alert delivery must be configured for daily pipeline")

    resolved_date = _resolve_target_date(
        target_date=target_date,
        timezone_name=settings.timezone,
        now=now,
    )
    climate_provider = OpenMeteoHistoricalProvider(
        base_url=str(settings.climate_archive_base_url),
        satellite_base_url=settings.climate_satellite_url,
        timeout_seconds=settings.request_timeout_seconds,
    )
    alert_provider = TelegramAlertProvider(
        bot_token=token.get_secret_value(),
        chat_id=chat_id,
        timeout_seconds=settings.request_timeout_seconds,
    )

    plants = await _list_pipeline_plants()
    if not plants:
        raise OperatorError("no plants found for the default organization")

    # INT-014, etapa 6: só a rodada agendada guarda a previsão do dia. Uma
    # rodada com data escolhida (reprocessamento) usaria os dados de hoje sob
    # a data de outro dia.
    forecast_today = (
        resolved_date + timedelta(days=1)
        if target_date is None and record_next_bill_forecast is not None
        else None
    )
    failures: list[str] = []
    for plant_id, _plant_name, is_owner_plant in plants:
        logger.info(
            "cloud_job_daily_pipeline_started",
            extra={
                "plant_id": str(plant_id),
                "target_date": resolved_date.isoformat(),
            },
        )
        try:
            async with SessionFactory() as session:
                await set_platform_context(session)
                try:
                    resolution = await resolve_expected_daily_production(
                        session, plant_id=plant_id, today=resolved_date
                    )
                    expected_daily_production_kwh: Decimal | None
                    if not is_owner_plant:
                        # ADR-093: a análise roda para a usina do cliente, mas o
                        # alerta vai pelo chat de plataforma (o do dono) — dado
                        # de cliente não vai para lá. Sem expectativa, o passo
                        # de alerta é pulado e o resto da análise segue.
                        expected_daily_production_kwh = None
                    elif resolution.expected is None:
                        # Do not skip the plant: only alert dispatch depends
                        # on the expectation. Climate/POA, performance and
                        # seasonal baseline must still run so the baseline
                        # can eventually form -- see docstring above.
                        expected_daily_production_kwh = None
                        logger.warning(
                            "cloud_job_daily_pipeline_alerts_skipped",
                            extra={
                                "plant_id": str(plant_id),
                                "reason": resolution.unavailable_reason,
                            },
                        )
                    else:
                        expected_daily_production_kwh = (
                            resolution.expected.expected_daily_production_kwh
                        )
                    await run_ledger_backed_daily_pipeline(
                        session,
                        plant_id=plant_id,
                        target_date=resolved_date,
                        climate_provider=climate_provider,
                        alert_provider=alert_provider,
                        alert_destination_ref=_destination_ref(chat_id),
                        expected_daily_production_kwh=expected_daily_production_kwh,
                        expected_cycle_production_kwh=(
                            settings.cloud_job_expected_cycle_production_kwh
                        ),
                        anomaly_days=settings.cloud_job_anomaly_days,
                        minimum_severity=AlertSeverity.WARNING,
                        stale_lock_timeout_minutes=(
                            settings.pipeline_stale_lock_timeout_minutes
                        ),
                        outbox_max_attempts=settings.outbox_max_attempts,
                    )
                    await session.commit()
                except Exception:
                    # Commit even on failure: the runtime may have already
                    # persisted a FAILED ledger row before raising, and that
                    # state must survive so the watchdog observes it.
                    await session.commit()
                    raise
            logger.info(
                "cloud_job_daily_pipeline_completed",
                extra={
                    "plant_id": str(plant_id),
                    "target_date": resolved_date.isoformat(),
                },
            )
        except Exception as exc:
            logger.error(
                "cloud_job_daily_pipeline_plant_failed",
                extra={
                    "plant_id": str(plant_id),
                    "target_date": resolved_date.isoformat(),
                    "error_code": type(exc).__name__,
                },
            )
            failures.append(f"plant {plant_id}: {_operator_reason(exc)}")

        if forecast_today is not None and record_next_bill_forecast is not None:
            await _record_forecast_snapshot(
                plant_id=plant_id,
                today=forecast_today,
                SessionFactory=SessionFactory,
                set_platform_context=set_platform_context,
                record_next_bill_forecast=record_next_bill_forecast,
                logger=logger,
            )

    if failures:
        raise OperatorError(
            "daily pipeline failed for plant(s): " + "; ".join(failures)
        )


async def _record_forecast_snapshot(
    *,
    plant_id: uuid.UUID,
    today: date,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    record_next_bill_forecast: Callable[..., Awaitable[Any]],
    logger: logging.Logger,
) -> None:
    """Guarda a previsão da próxima fatura da usina (INT-014, etapa 6).

    Passo acessório: uma falha aqui fica no log e não derruba o job nem a
    análise do dia, que já foi gravada na sessão própria da usina.
    """
    try:
        async with SessionFactory() as session:
            await set_platform_context(session)
            recorded = await record_next_bill_forecast(
                session, plant_id=plant_id, today=today
            )
            await session.commit()
    except Exception as exc:
        logger.warning(
            "cloud_job_next_bill_forecast_failed",
            extra={
                "plant_id": str(plant_id),
                "forecast_date": today.isoformat(),
                "error_code": type(exc).__name__,
            },
        )
        return
    logger.info(
        "cloud_job_next_bill_forecast_recorded",
        extra={
            "plant_id": str(plant_id),
            "forecast_date": today.isoformat(),
            "recorded": bool(recorded),
        },
    )
