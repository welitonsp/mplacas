"""Operational providers routines, with explicit runtime dependencies."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mplacas.jobs.public_log import OperatorError


async def run_purge_discontinued_plants(
    *,
    apply: bool = False, confirm_plant_count: int | None = None,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
) -> str:
    """Exclusão definitiva (ADR-101): simulação por padrão; ``apply`` em UMA transação."""
    from mplacas.providers.purge_discontinued import (
        PurgeError,
        build_plan,
        execute_purge,
        render_plan,
    )

    if apply and confirm_plant_count is None:
        raise OperatorError("--apply exige --confirm-plant-count com a quantidade esperada")
    async with SessionFactory() as session:
        await set_platform_context(session)
        try:
            plan = await build_plan(session, lock=apply)
            if not apply:
                return render_plan(plan, applied=False)
            if plan.selected and confirm_plant_count != plan.selected:
                raise PurgeError(
                    "recusado: a quantidade confirmada difere da selecionada "
                    f"(confirmada={confirm_plant_count}, selecionada={plan.selected}); "
                    "nada foi gravado"
                )
            result = await execute_purge(session, plan)
        except PurgeError as exc:
            await session.rollback()
            raise OperatorError(str(exc)) from None
        await session.commit()
    return render_plan(result.plan, applied=True, deleted=result.deleted)


async def run_provider_claims_report(
    *,
    now: datetime | None = None, totals_only: bool = False, apply: bool = False,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
) -> str:
    """Somente leitura, salvo ``apply``: aí só INSERE reservas que faltam (ADR-100).

    Nunca decifra credencial nem chama API de fabricante.
    """
    from mplacas.providers.claims_report import (
        backfill_claims,
        build_claims_report,
        render_backfill,
        render_claims_report,
    )

    prefix = ""
    if apply:
        async with SessionFactory() as session:
            await set_platform_context(session)
            result = await backfill_claims(session)
            await session.commit()
        prefix = render_backfill(result, totals_only=totals_only) + "\n"
    async with SessionFactory() as session:
        await set_platform_context(session)
        report = await build_claims_report(
            session, now=(lambda: now) if now is not None else (lambda: datetime.now(UTC))
        )
    return prefix + render_claims_report(report, totals_only=totals_only)


async def rotate_provider_secrets(
    *,
    SessionFactory: async_sessionmaker[AsyncSession],
    set_platform_context: Callable[[AsyncSession], Awaitable[None]],
    logger: logging.Logger,
) -> None:
    """Recifra todas as conexões com a chave mais nova do chaveiro (ADR-091)."""
    from mplacas.core.secret_box import secret_box_from_settings
    from mplacas.providers.accounts import ProviderAccountService

    box = secret_box_from_settings()
    async with SessionFactory() as session:
        await set_platform_context(session)
        changed = await ProviderAccountService(session, box).rotate_all()
        await session.commit()
    logger.info(
        "provider_secrets_rotated",
        extra={"changed": changed, "key_version": box.current_version},
    )
