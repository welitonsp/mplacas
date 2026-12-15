from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.collection.job import COLLECTION_TASK_TYPE
from mplacas.collection.queue import CollectionTask
from mplacas.collection.worker import CollectionWorker, WorkerResult
from mplacas.core.secret_box import SecretBox, secret_box_from_settings
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_platform_context
from mplacas.providers.accounts import ProviderAccountService
from mplacas.providers.db_models import ProviderAccountRecord
from mplacas.providers.factory import ENERGY_SOURCES, build_resilient_provider
from mplacas.services.collection import SolarCollectionService

logger = logging.getLogger(__name__)


def build_collection_handler():
    """Cria o handler que o worker usa para reprocessar um dia deferido.

    O handler roda a coleta na sessão do worker (``collect_in_session``), sem
    gerenciar a transação: o commit/rollback fica com o worker, uma transação
    por tarefa. Um novo provedor resiliente é montado por tarefa e fechado ao
    final, garantindo que uma tarefa não vaze estado para outra.

    A credencial vem só da conexão da usina da tarefa (ADR-091). Usina sem
    conexão falha e o worker reagenda.
    """
    box_holder: list[SecretBox] = []

    def _box() -> SecretBox:
        if not box_holder:
            box_holder.append(secret_box_from_settings())
        return box_holder[0]

    async def handler(session: AsyncSession, task: CollectionTask) -> None:
        # Garante a leitura de provider_accounts sob RLS mesmo se a sessão
        # vier de outra fábrica (ver _platform_session).
        await set_platform_context(session)
        target = date.fromisoformat(task.target_date)
        record = await session.scalar(
            select(ProviderAccountRecord).where(
                ProviderAccountRecord.plant_id == task.plant_id,
                ProviderAccountRecord.active.is_(True),
            )
        )
        if record is None:
            raise RuntimeError("plant has no provider account for collection")
        credentials = ProviderAccountService(session, _box()).open(record)
        client, solar_provider = build_resilient_provider(
            record.provider, account=credentials.login, password=credentials.password
        )
        try:
            service = SolarCollectionService(
                session,
                solar_provider,
                provider_name=record.provider,
                energy_source=ENERGY_SOURCES[record.provider],
            )
            await service.collect_in_session(
                plant_id=task.plant_id,
                start=target,
                end=target,
                consolidate_through=target,
                expect_complete=True,
            )
            await _collect_day_curve_in_session(
                session, client=client, plant_id=task.plant_id, day=target, provider=record.provider
            )
        finally:
            await client.aclose()

    return handler


async def _collect_day_curve_in_session(
    session: AsyncSession, *, client, plant_id, day: date, provider: str
) -> None:
    """Curva do dia (item 3) também quando a coleta só deu certo na fila.

    Roda dentro da transação do worker, num savepoint: a curva precisa ver a
    produção do dia recém-gravada (ainda sem commit) e, se falhar, só o
    savepoint volta; a produção segue para o commit do worker.
    """
    from mplacas.daycurve.collect import collect_day_curves

    try:
        async with session.begin_nested():
            await collect_day_curves(
                session,
                source_client=client,
                plant_id=plant_id,
                day=day,
                source=ENERGY_SOURCES[provider],
            )
    except Exception as exc:  # noqa: BLE001 — curva é bônus; a produção já foi gravada
        logger.warning(
            "day_curve_collection_failed",
            extra={
                "plant_id": str(plant_id),
                "target_date": day.isoformat(),
                "error_code": type(exc).__name__,
            },
        )


@asynccontextmanager
async def _platform_session():
    """Sessão do worker já no contexto de plataforma (RLS forçado no PostgreSQL).

    O contexto é reaplicado a cada transação pelo listener de
    ``db.tenant_context``, então vale para o claim, o handler e o reagendamento.
    """
    async with SessionFactory() as session:
        await set_platform_context(session)
        yield session


async def _has_active_provider_accounts() -> bool:
    async with SessionFactory() as session:
        await set_platform_context(session)
        found = await session.scalar(
            select(ProviderAccountRecord.id).where(ProviderAccountRecord.active.is_(True)).limit(1)
        )
    return found is not None


async def drain_collection_queue(
    *,
    max_attempts: int = 10,
    limit: int = 100,
) -> WorkerResult:
    """Drena a fila de coleta, reprocessando dias deferidos.

    Cada tarefa é isolada: uma que falhe de novo é reagendada com backoff (ou
    marcada como falha após o máximo de tentativas) sem afetar as demais.
    """
    if not await _has_active_provider_accounts():
        # A coleta diária já falha visivelmente neste caso; aqui só registra.
        logger.error("collection_drain_no_active_accounts")
        return WorkerResult(claimed=0, completed=0, rescheduled=0, failed=0)
    # Com conexões, a chave é obrigatória: falha já, em vez de reagendar.
    secret_box_from_settings()
    handler = build_collection_handler()
    worker = CollectionWorker(
        _platform_session,
        task_type=COLLECTION_TASK_TYPE,
        handler=handler,
        max_attempts=max_attempts,
    )
    result = await worker.run_once(limit=limit)
    logger.info(
        "collection_drain_completed",
        extra={
            "claimed": result.claimed,
            "completed": result.completed,
            "rescheduled": result.rescheduled,
            "failed": result.failed,
        },
    )
    return result
