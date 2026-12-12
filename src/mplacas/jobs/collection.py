"""Operational collection routines, with explicit runtime dependencies."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mplacas.core.config import Settings
from mplacas.db.models import Plant
from mplacas.organizations.db_models import OrganizationRecord
from mplacas.jobs.public_log import OperatorError
from mplacas.providers.base import ProviderAuthError, ProviderRateLimitedError


async def run_collection(
    *,
    target_date: str | None,
    now: datetime | None = None,
    get_settings: Callable[[], Settings],
    _resolve_target_date: Callable[..., date],
    _count_active_provider_accounts: Callable[[], Awaitable[int]],
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    logger: logging.Logger,
    run_solar_collection: Callable[..., Awaitable[Any]],
    _record_provider_outcome: Callable[..., Awaitable[None]],
    _missing_collection_days: Callable[..., Awaitable[list[date]]] | None = None,
) -> None:
    """Coleta a produção diária de cada usina com conexão ativa (ADR-091).

    Antes do dia alvo, recupera os dias recentes em que a usina ficou sem
    nenhuma leitura (rodada atrasada ou descartada pelo agendador), via
    ``_missing_collection_days``. Só coleta: não roda análise nem alerta para
    esses dias. Erro do fabricante num dia recuperado já o põe na fila de nova
    tentativa (``run_solar_collection``); senha recusada, bloqueio ou limite de
    chamadas encerram a recuperação na hora, para não insistir com o
    fabricante (ADR-092), e o dia alvo segue normalmente.

    Cada usina usa a própria conta do fabricante, decifrada só para a coleta
    dela; uma usina que falha não interrompe as outras, e o job termina com
    erro listando os ids das que falharam. Usina sem conexão não é coletada;
    nenhuma conexão ativa é erro.
    """
    settings = get_settings()
    resolved_date = _resolve_target_date(
        target_date=target_date,
        timezone_name=settings.timezone,
        now=now,
    )
    if await _count_active_provider_accounts() == 0:
        # Falha visível (workflow vermelho), não verde silencioso: sem nenhuma
        # conexão ativa nada é coletado e os dias se perdem (ADR-091, fase 7).
        logger.error("cloud_job_collection_no_active_accounts")
        raise OperatorError("no plant has an active provider account; nothing was collected")

    from mplacas.core.secret_box import secret_box_from_settings
    from mplacas.providers.accounts import ProviderAccountService

    box = secret_box_from_settings()
    async with SessionFactory() as session:
        await set_platform_context(session)
        service = ProviderAccountService(session, box)
        # Cliente desativado (ADR-095) não é coletado; a conexão continua guardada.
        inactive_plants = set(
            await session.scalars(
                select(Plant.id)
                .join(OrganizationRecord, OrganizationRecord.id == Plant.organization_id)
                .where(OrganizationRecord.active.is_(False))
            )
        )
        accounts = [
            (record.plant_id, record.id, record.provider)
            for record in await service.list_active()
            if record.plant_id not in inactive_plants
        ]
    problems: list[str] = []
    for plant_id, account_id, brand in accounts:
        logger.info(
            "cloud_job_collection_started",
            extra={"plant_id": str(plant_id), "target_date": resolved_date.isoformat()},
        )
        try:
            async with SessionFactory() as session:
                await set_platform_context(session)
                record = await ProviderAccountService(session, box).get(plant_id)
                if record is None or not record.active or record.id != account_id:
                    logger.info(
                        "cloud_job_collection_plant_skipped",
                        extra={"plant_id": str(plant_id), "reason": "account_changed"},
                    )
                    continue  # desligada ou trocada durante o job
                credentials = ProviderAccountService(session, box).open(record)
                catch_up = (
                    await _missing_collection_days(session, plant_id, before=resolved_date)
                    if _missing_collection_days is not None
                    else []
                )
            for missing_day in catch_up:
                try:
                    recovered = await run_solar_collection(
                        target_date=missing_day,
                        plant_id=plant_id,
                        credentials=credentials,
                        provider=brand,
                    )
                except (ProviderAuthError, ProviderRateLimitedError) as exc:
                    logger.warning(
                        "cloud_job_collection_catch_up_stopped",
                        extra={
                            "plant_id": str(plant_id),
                            "target_date": missing_day.isoformat(),
                            "error_code": type(exc).__name__,
                        },
                    )
                    break
                except Exception as exc:  # noqa: BLE001 - dia recuperado é melhor esforço
                    logger.warning(
                        "cloud_job_collection_catch_up_failed",
                        extra={
                            "plant_id": str(plant_id),
                            "target_date": missing_day.isoformat(),
                            "error_code": type(exc).__name__,
                        },
                    )
                    continue
                logger.info(
                    "cloud_job_collection_catch_up_deferred"
                    if recovered is None
                    else "cloud_job_collection_catch_up_completed",
                    extra={"plant_id": str(plant_id), "target_date": missing_day.isoformat()},
                )
            result = await run_solar_collection(
                target_date=resolved_date,
                plant_id=plant_id,
                credentials=credentials,
                provider=brand,
            )
        except Exception as exc:  # noqa: BLE001 - isola a falha por usina
            await _record_provider_outcome(plant_id, box=box, failure=type(exc).__name__)
            problems.append(str(plant_id))
            logger.error(
                "cloud_job_collection_plant_failed",
                extra={"plant_id": str(plant_id), "error_code": type(exc).__name__},
            )
            continue
        if result is None:
            await _record_provider_outcome(plant_id, box=box, failure="ProviderDeferred")
        else:
            await _record_provider_outcome(plant_id, box=box, failure=None)
        logger.info(
            "cloud_job_collection_completed",
            extra={"plant_id": str(plant_id), "target_date": resolved_date.isoformat()},
        )
    if problems:
        raise OperatorError(
            f"collection failed for {len(problems)} plant(s): {', '.join(problems)}"
        )


async def _count_active_provider_accounts(
    *,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
) -> int:
    from sqlalchemy import func

    from mplacas.providers.db_models import ProviderAccountRecord

    async with SessionFactory() as session:
        await set_platform_context(session)
        return int(
            await session.scalar(
                select(func.count())
                .select_from(ProviderAccountRecord)
                .where(ProviderAccountRecord.active.is_(True))
            )
            or 0
        )


async def _record_provider_outcome(
    plant_id: uuid.UUID,
    *,
    box,
    failure: str | None,
    _write_provider_outcome: Callable[..., Awaitable[None]],
    logger: logging.Logger,
) -> None:
    """Grava o resultado na conexão (só o nome do erro), em transação própria.

    Nunca interrompe a coleta das outras usinas: se a gravação falhar, só registra.
    """
    try:
        await _write_provider_outcome(plant_id, box=box, failure=failure)
    except Exception as exc:  # noqa: BLE001 - o resultado é informativo
        logger.error(
            "cloud_job_collection_outcome_not_recorded",
            extra={"plant_id": str(plant_id), "error_code": type(exc).__name__},
        )


async def _write_provider_outcome(
    plant_id: uuid.UUID,
    *,
    box,
    failure: str | None,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
) -> None:
    from mplacas.providers.accounts import ProviderAccountService

    async with SessionFactory() as session:
        await set_platform_context(session)
        service = ProviderAccountService(session, box)
        record = await service.get(plant_id)
        if record is None or not record.active:
            return
        if failure is None:
            await service.record_success(record)
        else:
            await service.record_failure(record, code=failure)
        await session.commit()
