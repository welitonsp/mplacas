"""Potência DC de cada inversor vigente num dia (histórico de trocas).

Cada troca feita pelo dono nas configurações grava uma linha em
``device_dc_capacity_changes``: o valor novo vale a partir do dia da troca
(data local da usina) e o anterior vale antes dele. Sem nenhuma troca depois do
dia pedido, vale a potência atual do cadastro, como antes desta tabela.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.db.models import Device, DeviceDcCapacityChange

OWNER_SETTINGS_SOURCE = "OWNER_SETTINGS"


def dc_capacity_on_day(
    current: Mapping[uuid.UUID, Decimal | None],
    changes: Iterable[DeviceDcCapacityChange],
    day: date,
) -> dict[uuid.UUID, Decimal | None]:
    """DC de cada inversor no dia: o valor anterior à primeira troca depois dele."""
    result = dict(current)
    earliest: dict[uuid.UUID, DeviceDcCapacityChange] = {}
    for change in changes:
        if change.device_id not in result or change.changed_on <= day:
            continue
        known = earliest.get(change.device_id)
        if known is None or (change.changed_on, change.recorded_at) < (
            known.changed_on,
            known.recorded_at,
        ):
            earliest[change.device_id] = change
    for device_id, change in earliest.items():
        result[device_id] = change.previous_dc_capacity_kwp
    return result


async def load_dc_capacity_on_day(
    session: AsyncSession, current: Mapping[uuid.UUID, Decimal | None], day: date
) -> dict[uuid.UUID, Decimal | None]:
    if not current:
        return {}
    changes = (
        await session.scalars(
            select(DeviceDcCapacityChange).where(
                DeviceDcCapacityChange.device_id.in_(list(current)),
                DeviceDcCapacityChange.changed_on > day,
            )
        )
    ).all()
    return dc_capacity_on_day(current, changes, day)


def record_dc_capacity_change(
    session: AsyncSession, device: Device, new_value: Decimal | None, *, today: date
) -> bool:
    """Guarda a troca e muda o cadastro. Valor igual ao atual não grava nada."""
    previous = device.dc_capacity_kwp
    if previous == new_value:
        return False
    session.add(
        DeviceDcCapacityChange(
            device_id=device.id,
            changed_on=today,
            previous_dc_capacity_kwp=previous,
            new_dc_capacity_kwp=new_value,
            source=OWNER_SETTINGS_SOURCE,
        )
    )
    device.dc_capacity_kwp = new_value
    return True
