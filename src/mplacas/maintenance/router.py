"""Diário de manutenção no painel (ADR-107, ADR-112).

O dono registra pelo Telegram (``/limpeza``, ``/visita``, ``/manutencao``)
ou pelo painel (``POST /maintenance/events``), e apaga um engano pelo painel
(``DELETE /maintenance/events/{id}``). O cálculo do antes e depois fica em
``maintenance.effect``; aqui só se abre a sessão e se formata a resposta.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from mplacas.core.plant_time import plant_local_today
from mplacas.core.tenancy import AdminPlant, ReadPlant
from mplacas.db.models import Plant
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_principal_context
from mplacas.maintenance.effect import (
    AFTER_DAYS,
    BEFORE_DAYS,
    NORMAL_VARIATION_PERCENT,
    MaintenanceEffect,
)
from mplacas.maintenance.service import (
    NOTE_MAX_LENGTH,
    SOURCE_API,
    MaintenanceEntry,
    delete_maintenance,
    list_maintenance,
    record_maintenance,
)
from mplacas.audit.repository import AuditEventRepository

router = APIRouter(prefix="/maintenance", tags=["maintenance"])

#: Quantas manutenções o painel recebe (as mais recentes).
LIST_LIMIT = 50
#: Data mais antiga aceita no registro pelo painel (cerca de 5 anos).
OLDEST_DAYS = 5 * 366


def _decimal(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def serialize_effect(effect: MaintenanceEffect) -> dict[str, object]:
    return {
        "status": effect.status,
        "before_days_used": effect.before_days_used,
        "after_days_used": effect.after_days_used,
        "before_yield": _decimal(effect.before_yield),
        "after_yield": _decimal(effect.after_yield),
        "change_percent": _decimal(effect.change_percent),
        "complete_on": effect.complete_on.isoformat() if effect.complete_on else None,
    }


def serialize_entry(entry: MaintenanceEntry) -> dict[str, object]:
    return {
        "id": str(entry.id),
        "occurred_on": entry.occurred_on.isoformat(),
        "kind": entry.kind,
        "note": entry.note,
        "source": entry.source,
        "effect": serialize_effect(entry.effect),
    }


@router.get("/events")
async def maintenance_events(scoped: ReadPlant) -> dict[str, object]:
    """Manutenções da usina, da mais recente para a mais antiga, com o efeito."""
    async with SessionFactory() as session:
        await set_principal_context(session, scoped.principal)
        plant = await session.get(Plant, scoped.plant_id)
        today = plant_local_today(plant.timezone if plant is not None else None)
        entries = await list_maintenance(
            session,
            plant_id=scoped.plant_id,
            last_complete_day=today - timedelta(days=1),
            limit=LIST_LIMIT,
        )
    return {
        "plant_id": str(scoped.plant_id),
        "before_days": BEFORE_DAYS,
        "after_days": AFTER_DAYS,
        "normal_variation_percent": str(NORMAL_VARIATION_PERCENT),
        "events": [serialize_entry(entry) for entry in entries],
    }


class MaintenanceCreate(BaseModel):
    occurred_on: date
    kind: Literal["CLEANING", "TECHNICIAN_VISIT", "OTHER"]
    note: str | None = Field(default=None, max_length=NOTE_MAX_LENGTH)


@router.post("/events", status_code=201)
async def create_maintenance_event(
    request: Request, scoped: AdminPlant, payload: MaintenanceCreate
) -> dict[str, object]:
    """Registra uma limpeza, visita técnica ou outra manutenção pelo painel."""
    async with SessionFactory() as session:
        await set_principal_context(session, scoped.principal)
        plant = await session.get(Plant, scoped.plant_id)
        if plant is None:
            raise HTTPException(status_code=404, detail="plant not found")
        today = plant_local_today(plant.timezone)
        # Mesmas regras do Telegram: nada no futuro, e até alguns anos atrás.
        if payload.occurred_on > today:
            raise HTTPException(status_code=422, detail="maintenance_date_in_future")
        if payload.occurred_on < today - timedelta(days=OLDEST_DAYS):
            raise HTTPException(status_code=422, detail="maintenance_date_too_old")
        event = await record_maintenance(
            session,
            plant_id=plant.id,
            occurred_on=payload.occurred_on,
            kind=payload.kind,
            note=payload.note,
            source=SOURCE_API,
        )
        await AuditEventRepository(session).record(
            request,
            action="maintenance.recorded",
            resource_type="maintenance_event",
            resource_id=str(event.id),
            outcome="SUCCEEDED",
            details={
                "plant_id": str(plant.id),
                "kind": event.kind,
                "occurred_on": event.occurred_on.isoformat(),
            },
            organization_id=plant.organization_id,
        )
        await session.commit()
    return {
        "id": str(event.id),
        "occurred_on": event.occurred_on.isoformat(),
        "kind": event.kind,
        "note": event.note,
        "source": event.source,
    }


@router.delete("/events/{event_id}", status_code=204)
async def delete_maintenance_event(
    request: Request, scoped: AdminPlant, event_id: uuid.UUID
) -> Response:
    """Apaga uma manutenção registrada por engano (de qualquer origem)."""
    async with SessionFactory() as session:
        await set_principal_context(session, scoped.principal)
        plant = await session.get(Plant, scoped.plant_id)
        if plant is None:
            raise HTTPException(status_code=404, detail="plant not found")
        event = await delete_maintenance(session, plant_id=plant.id, event_id=event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="maintenance event not found")
        await AuditEventRepository(session).record(
            request,
            action="maintenance.deleted",
            resource_type="maintenance_event",
            resource_id=str(event_id),
            outcome="SUCCEEDED",
            details={
                "plant_id": str(plant.id),
                "kind": event.kind,
                "occurred_on": event.occurred_on.isoformat(),
            },
            organization_id=plant.organization_id,
        )
        await session.commit()
    return Response(status_code=204)
