"""Grava a curva do dia de cada inversor, depois da produção diária (item 3).

Melhor esforço: roda depois que a produção do dia já foi gravada e nunca
derruba a coleta. Cada inversor é conferido sozinho (``shape.check_curve``)
contra a própria produção do dia; curva que não confere não é gravada, e o
log diz só o motivo e as razões medidas, nunca serial nem valores.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.daycurve.shape import CheckedCurve, check_curve, parse_raw_curve
from mplacas.db.models import DailyEnergy, Device, DeviceDayCurve

logger = logging.getLogger(__name__)


class DayCurveSource(Protocol):
    async def get_day_power_curve_raw(self, serial_number: str, day: date) -> dict[str, Any]: ...


async def save_day_curve(
    session: AsyncSession, *, device_id: uuid.UUID, day: date, curve: CheckedCurve, source: str
) -> None:
    """Grava ou substitui a curva do inversor no dia (idempotente)."""
    existing = await session.scalar(
        select(DeviceDayCurve).where(
            DeviceDayCurve.device_id == device_id, DeviceDayCurve.curve_date == day
        )
    )
    points = [[minute, watts] for minute, watts in curve.points]
    if existing is None:
        session.add(
            DeviceDayCurve(
                device_id=device_id,
                curve_date=day,
                points=points,
                reported_as=curve.reported_as,
                curve_kwh=curve.curve_kwh,
                source=source,
            )
        )
        return
    existing.points = points
    existing.reported_as = curve.reported_as
    existing.curve_kwh = curve.curve_kwh
    existing.source = source


async def collect_day_curves(
    session: AsyncSession,
    *,
    source_client: DayCurveSource,
    plant_id: uuid.UUID,
    day: date,
    source: str,
) -> int:
    """Busca, confere e grava a curva de cada inversor ativo da usina no dia.

    Devolve quantas curvas foram gravadas. Não faz commit: fica com o chamador.
    """
    rows = (
        await session.execute(
            select(Device.id, Device.serial_number, DailyEnergy.energy_kwh)
            .join(
                DailyEnergy,
                (DailyEnergy.device_id == Device.id) & (DailyEnergy.production_date == day),
                isouter=True,
            )
            .where(Device.plant_id == plant_id)
            .order_by(Device.serial_number)
        )
    ).all()
    saved = 0
    for index, (device_id, serial_number, daily_kwh) in enumerate(rows, start=1):
        try:
            data = await source_client.get_day_power_curve_raw(serial_number, day)
        except Exception as exc:  # noqa: BLE001 — curva é bônus; a coleta segue
            logger.warning(
                "day_curve_fetch_failed",
                extra={
                    "plant_id": str(plant_id),
                    "target_date": day.isoformat(),
                    "device_index": index,
                    "error_code": type(exc).__name__,
                },
            )
            continue
        result = check_curve(parse_raw_curve(data), daily_kwh)
        if not isinstance(result, CheckedCurve):
            logger.warning(
                "day_curve_rejected",
                extra={
                    "plant_id": str(plant_id),
                    "target_date": day.isoformat(),
                    "device_index": index,
                    "reason": result.reason,
                    "ratios": result.ratios,
                },
            )
            continue
        await save_day_curve(
            session, device_id=device_id, day=day, curve=result, source=source
        )
        saved += 1
        logger.info(
            "day_curve_saved",
            extra={
                "plant_id": str(plant_id),
                "target_date": day.isoformat(),
                "device_index": index,
                "reported_as": result.reported_as,
                "points": len(result.points),
            },
        )
    return saved
