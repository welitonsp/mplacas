"""Recalcula PR, linha de base e perdas de um intervalo passado (INT-AUD-2026-12 E-06).

Usado depois de uma correção de modelo: o histórico de clima (ADR-082) grava o
sol da nova versão e este job refaz, dia a dia e do mais antigo para o mais
novo, as análises que dependem dele. Não coleta telemetria nem gera alerta.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta

from mplacas.climate.history_job import climate_chunks
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_platform_context
from mplacas.orchestration.daily_pipeline import (
    MAXIMUM_RECALCULATION_WINDOW_DAYS,
    recalculate_trailing_window,
)

logger = logging.getLogger(__name__)


async def run_history_recalculation(
    *,
    start: date,
    end: date,
    plants: list[tuple[uuid.UUID, str]],
) -> list[str]:
    """Recalcula cada usina em blocos; devolve as falhas (id da usina e bloco).

    Cada bloco grava numa transação própria, na ordem do calendário, para a linha
    de base de um dia ver o histórico já recalculado antes dele. Uma usina que
    falha num bloco para ali: os blocos seguintes dependeriam do que faltou.
    """
    failures: list[str] = []
    chunks = climate_chunks(start, end, MAXIMUM_RECALCULATION_WINDOW_DAYS)
    for plant_id, _plant_name in plants:
        for chunk_start, chunk_end in chunks:
            try:
                async with SessionFactory() as session:
                    await set_platform_context(session)
                    summary = await recalculate_trailing_window(
                        session,
                        plant_id=plant_id,
                        target_date=chunk_end + timedelta(days=1),
                        window_days=(chunk_end - chunk_start).days + 1,
                    )
                    await session.commit()
                logger.info(
                    "history_recalculation_chunk_completed",
                    extra={
                        "plant_id": str(plant_id),
                        "start_date": chunk_start.isoformat(),
                        "end_date": chunk_end.isoformat(),
                        "performance_changed": summary.performance.inserted
                        + summary.performance.updated,
                        "performance_skipped": summary.performance.skipped,
                        "baseline_changed": summary.seasonal_baseline.inserted
                        + summary.seasonal_baseline.updated,
                        "losses_changed": summary.loss_taxonomy.inserted
                        + summary.loss_taxonomy.updated,
                    },
                )
            except Exception:
                logger.exception(
                    "history_recalculation_chunk_failed",
                    extra={"plant_id": str(plant_id), "start_date": chunk_start.isoformat()},
                )
                # Só o id: o nome da usina é texto livre do cliente e o log do job é público.
                failures.append(f"{plant_id} {chunk_start}..{end}")
                break
    return failures
