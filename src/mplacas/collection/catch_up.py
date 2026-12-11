"""Dias sem coleta que o ciclo diário recupera sozinho.

O ciclo diário coleta um único dia, o "ontem" do momento em que roda. O
agendador do GitHub atrasa essas rodadas por horas e às vezes as descarta;
quando o atraso passa da meia-noite, o "ontem" pula um dia e esse dia nunca
era coletado (30/11/2026 ficou assim). Esta consulta aponta, numa janela curta,
os dias anteriores em que a usina não tem nenhuma leitura, para a mesma rodada
recuperá-los.

Só entra dia depois da primeira leitura conhecida da usina: antes dela não há
o que recuperar, e inventar um "dia faltante" antes da ligação seria errado.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.collection.db_models import CollectionTaskRecord, CollectionTaskStatus
from mplacas.collection.job import COLLECTION_TASK_TYPE
from mplacas.db.models import DailyEnergy, Device

CATCH_UP_DAYS = 7


async def missing_collection_days(
    session: AsyncSession,
    plant_id: uuid.UUID,
    *,
    before: date,
    lookback_days: int = CATCH_UP_DAYS,
) -> list[date]:
    """Dias em ``[before - lookback_days, before)`` sem nenhuma leitura da usina.

    Dia que já está na fila de nova tentativa (pendente ou em processamento)
    fica de fora: a drenagem da fila cuida dele, sem chamada dupla ao fabricante.
    """
    if lookback_days <= 0:
        return []
    window_start = before - timedelta(days=lookback_days)
    first_observed = await session.scalar(
        select(func.min(DailyEnergy.production_date))
        .join(Device, Device.id == DailyEnergy.device_id)
        .where(Device.plant_id == plant_id)
    )
    if first_observed is None or first_observed >= before:
        return []
    start = max(window_start, first_observed)
    present = set(
        await session.scalars(
            select(DailyEnergy.production_date)
            .join(Device, Device.id == DailyEnergy.device_id)
            .where(
                Device.plant_id == plant_id,
                DailyEnergy.production_date >= start,
                DailyEnergy.production_date < before,
            )
            .distinct()
        )
    )
    queued = set(
        await session.scalars(
            select(CollectionTaskRecord.target_date).where(
                CollectionTaskRecord.plant_id == plant_id,
                CollectionTaskRecord.task_type == COLLECTION_TASK_TYPE,
                CollectionTaskRecord.status.in_(
                    (CollectionTaskStatus.PENDING, CollectionTaskStatus.PROCESSING)
                ),
            )
        )
    )
    days = (start + timedelta(days=offset) for offset in range((before - start).days))
    return [day for day in days if day not in present and day.isoformat() not in queued]
