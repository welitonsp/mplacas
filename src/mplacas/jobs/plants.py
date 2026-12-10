"""Operational plants routines, with explicit runtime dependencies."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mplacas.db.models import Plant
from mplacas.db.repositories.plant import PlantRepository as PlantRepositoryType
from mplacas.organizations.db_models import DEFAULT_ORGANIZATION_ID, OrganizationRecord


async def _resolve_plant_id(
    plant_name: str,
    *,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    PlantRepository: type[PlantRepositoryType],
) -> uuid.UUID:
    """Resolve o `Plant.id` real a partir do nome, criando a usina se necessário.

    Roda numa transação curta e isolada, com commit imediato, de forma que o
    `id` resultante já esteja persistido (e visível a outras transações) antes
    de ser usado para qualquer operação subsequente — em particular o
    enfileiramento de retries de coleta, que depende de uma FK válida para
    `plants.id`.
    """
    async with SessionFactory() as session:
        await set_platform_context(session)
        plant = await PlantRepository(session).get_or_create(
            plant_name, organization_id=DEFAULT_ORGANIZATION_ID
        )
        plant_id = plant.id
        await session.commit()
    return plant_id


async def _list_pipeline_plants(
    *,
    _list_organization_plants: Callable[[uuid.UUID], Awaitable[list[tuple[uuid.UUID, str]]]],
    _list_connected_client_plants: Callable[[], Awaitable[list[tuple[uuid.UUID, str]]]],
) -> list[tuple[uuid.UUID, str, bool]]:
    """Usinas da análise diária e do vigia (ADR-093).

    As da organização default (a do dono) **mais** as de qualquer organização
    com conexão ativa ao fabricante — sem conexão não há produção para
    analisar. O terceiro campo diz se a usina é do dono (alerta pelo chat de
    plataforma) ou de cliente (alerta pulado). Ordem estável: dono primeiro,
    depois nome e id.
    """
    owner = await _list_organization_plants(DEFAULT_ORGANIZATION_ID)
    owner_ids = {plant_id for plant_id, _ in owner}
    connected = await _list_connected_client_plants()
    return [(plant_id, name, True) for plant_id, name in owner] + [
        (plant_id, name, False) for plant_id, name in connected if plant_id not in owner_ids
    ]


async def _list_connected_client_plants(
    *,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
) -> list[tuple[uuid.UUID, str]]:
    """Usinas fora da organização default com conexão ativa ao fabricante."""
    from mplacas.providers.db_models import ProviderAccountRecord

    async with SessionFactory() as session:
        await set_platform_context(session)
        rows = (
            await session.execute(
                select(Plant.id, Plant.name)
                .join(ProviderAccountRecord, ProviderAccountRecord.plant_id == Plant.id)
                .join(OrganizationRecord, OrganizationRecord.id == Plant.organization_id)
                .where(
                    ProviderAccountRecord.active.is_(True),
                    Plant.organization_id != DEFAULT_ORGANIZATION_ID,
                    # cliente desativado (ADR-095) sai da análise e do vigia
                    OrganizationRecord.active.is_(True),
                )
                .distinct()
                .order_by(Plant.name, Plant.id)
            )
        ).all()
    return [(row[0], row[1]) for row in rows]


async def _list_organization_plants(
    organization_id: uuid.UUID,
    *,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
) -> list[tuple[uuid.UUID, str]]:
    """List every plant of ``organization_id``, ordered deterministically.

    Ordered by ``Plant.name`` then ``Plant.id`` -- same tie-break as the
    HTTP fan-out resolver (``core.tenancy.resolve_admin_plant_fanout``,
    ADR-069 § E.11.3) -- so job runs process plants in a stable order across
    executions. No cap on plant count: the scheduled job runs with
    ``--task-timeout 30m`` (ADR-069 § E.11.1 achado B), unlike the 60s HTTP
    fan-out that needs ``fanout_max_plants``.
    """
    async with SessionFactory() as session:
        await set_platform_context(session)
        result = await session.execute(
            select(Plant.id, Plant.name)
            .where(Plant.organization_id == organization_id)
            .order_by(Plant.name, Plant.id)
        )
        return [(row[0], row[1]) for row in result.all()]
