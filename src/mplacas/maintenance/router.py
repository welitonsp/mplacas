"""Leitura do diário de manutenção para o painel (ADR-107).

Só leitura: quem registra é o dono, pelo Telegram (``/limpeza``,
``/visita``, ``/manutencao``). O cálculo do antes e depois fica em
``maintenance.effect``; aqui só se abre a sessão e se formata a resposta.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter

from mplacas.core.plant_time import plant_local_today
from mplacas.core.tenancy import ReadPlant
from mplacas.db.models import Plant
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_principal_context
from mplacas.maintenance.effect import (
    AFTER_DAYS,
    BEFORE_DAYS,
    NORMAL_VARIATION_PERCENT,
    MaintenanceEffect,
)
from mplacas.maintenance.service import MaintenanceEntry, list_maintenance

router = APIRouter(prefix="/maintenance", tags=["maintenance"])

#: Quantas manutenções o painel recebe (as mais recentes).
LIST_LIMIT = 50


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
