"""Curva de potência do dia para o painel (item 3 das melhorias).

Só leitura. A soma da usina e o pico são calculados aqui, no backend, para
o painel só desenhar (regra do frontend: cálculo de domínio fica no backend).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from mplacas.core.tenancy import ReadPlant
from mplacas.daycurve.shape import peak, plant_total
from mplacas.db.models import Device, DeviceDayCurve
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_principal_context

router = APIRouter(prefix="/day-curve", tags=["day-curve"])

#: Quantos dias com curva o painel pode escolher (os mais recentes).
AVAILABLE_DAYS_LIMIT = 60


def _clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


@router.get("")
async def day_curve(
    scoped: ReadPlant,
    day: Annotated[date | None, Query(alias="date")] = None,
) -> dict[str, object]:
    """Curva do dia pedido (ou do dia mais recente com curva) e dias disponíveis."""
    async with SessionFactory() as session:
        await set_principal_context(session, scoped.principal)
        available = list(
            (
                await session.scalars(
                    select(DeviceDayCurve.curve_date)
                    .join(Device, Device.id == DeviceDayCurve.device_id)
                    .where(Device.plant_id == scoped.plant_id)
                    .group_by(DeviceDayCurve.curve_date)
                    .order_by(DeviceDayCurve.curve_date.desc())
                    .limit(AVAILABLE_DAYS_LIMIT)
                )
            ).all()
        )
        chosen = day if day is not None else (available[0] if available else None)
        rows = []
        if chosen is not None:
            rows = list(
                (
                    await session.execute(
                        select(Device.serial_number, Device.model_name, DeviceDayCurve)
                        .join(DeviceDayCurve, DeviceDayCurve.device_id == Device.id)
                        .where(
                            Device.plant_id == scoped.plant_id,
                            DeviceDayCurve.curve_date == chosen,
                        )
                        .order_by(Device.serial_number)
                    )
                ).all()
            )

    devices = []
    curves: list[list[tuple[int, int]]] = []
    for serial_number, model_name, curve in rows:
        points = [(int(m), int(w)) for m, w in curve.points]
        curves.append(points)
        device_peak = peak([(m, w) for m, w in points])
        devices.append(
            {
                "serial_number": serial_number,
                "model_name": model_name,
                "energy_kwh": str(curve.curve_kwh),
                "peak_w": device_peak[1] if device_peak else None,
                "peak_at": _clock(device_peak[0]) if device_peak else None,
                "first_at": _clock(points[0][0]) if points else None,
                "last_at": _clock(points[-1][0]) if points else None,
                "points": [[_clock(m), w] for m, w in points],
            }
        )
    total = plant_total(curves)
    total_peak = peak(total)
    return {
        "plant_id": str(scoped.plant_id),
        "date": chosen.isoformat() if chosen is not None else None,
        "available_dates": [value.isoformat() for value in available],
        "devices": devices,
        "total": {
            "peak_w": total_peak[1] if total_peak else None,
            "peak_at": _clock(total_peak[0]) if total_peak else None,
            "points": [[_clock(m), w] for m, w in total],
        },
    }
