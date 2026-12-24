"""Estimativa de sujeira para o painel (ADR-108). Só leitura."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter

from mplacas.core.plant_time import plant_local_today
from mplacas.core.tenancy import ReadPlant
from mplacas.db.models import Plant
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_principal_context
from mplacas.soiling.estimate import (
    CLEANING_RAIN_MM,
    HORIZON_DAYS,
    NORMAL_WEEKLY_VARIATION_PERCENT,
    RANGE_CONFIDENCE_PERCENT,
    SOILING_MODEL_VERSION,
    Cleaning,
    SoilingFigures,
    SoilingStatus,
)
from mplacas.soiling.service import assess_plant_soiling

router = APIRouter(prefix="/soiling", tags=["soiling"])


def _decimal(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def serialize_cleaning(cleaning: Cleaning) -> dict[str, object]:
    return {
        "day": cleaning.day.isoformat(),
        "kind": cleaning.kind,
        "dry_days_before": cleaning.dry_days_before,
        "gain_percent": _decimal(cleaning.gain_percent),
    }


def serialize_figures(figures: SoilingFigures | None) -> dict[str, str | None] | None:
    if figures is None:
        return None
    return {
        "loss_percent": str(figures.loss_percent),
        "lost_kwh_per_day": _decimal(figures.lost_kwh_per_day),
        "lost_brl_per_day": _decimal(figures.lost_brl_per_day),
        "lost_since_cleaning_kwh": _decimal(figures.lost_since_cleaning_kwh),
        "lost_since_cleaning_brl": _decimal(figures.lost_since_cleaning_brl),
        "cleaning_value_kwh": _decimal(figures.cleaning_value_kwh),
        "cleaning_value_brl": _decimal(figures.cleaning_value_brl),
    }


def serialize_status(status: SoilingStatus) -> dict[str, object]:
    return {
        "model_version": SOILING_MODEL_VERSION,
        "status": status.status,
        "last_cleaning": (
            serialize_cleaning(status.last_cleaning) if status.last_cleaning is not None else None
        ),
        "dry_days": status.dry_days,
        "events": [serialize_cleaning(event) for event in status.events],
        "rate_percent_per_day": _decimal(status.rate_percent_per_day),
        "loss_percent": _decimal(status.loss_percent),
        "lost_kwh_per_day": _decimal(status.lost_kwh_per_day),
        "lost_brl_per_day": _decimal(status.lost_brl_per_day),
        "lost_since_cleaning_kwh": _decimal(status.lost_since_cleaning_kwh),
        "lost_since_cleaning_brl": _decimal(status.lost_since_cleaning_brl),
        "cleaning_value_kwh": _decimal(status.cleaning_value_kwh),
        "cleaning_value_brl": _decimal(status.cleaning_value_brl),
        "tariff_brl_kwh": _decimal(status.tariff_brl_kwh),
        "low": serialize_figures(status.low),
        "high": serialize_figures(status.high),
        "range_confidence_percent": RANGE_CONFIDENCE_PERCENT,
        "horizon_days": HORIZON_DAYS,
        "cleaning_rain_mm": str(CLEANING_RAIN_MM),
        "normal_weekly_variation_percent": str(NORMAL_WEEKLY_VARIATION_PERCENT),
    }


@router.get("/status")
async def soiling_status(scoped: ReadPlant) -> dict[str, object]:
    """Perda estimada por sujeira hoje e quanto uma limpeza agora recupera."""
    async with SessionFactory() as session:
        await set_principal_context(session, scoped.principal)
        plant = await session.get(Plant, scoped.plant_id)
        today = plant_local_today(plant.timezone if plant is not None else None)
        status = await assess_plant_soiling(
            session,
            plant_id=scoped.plant_id,
            last_complete_day=today - timedelta(days=1),
            today=today,
        )
    return {"plant_id": str(scoped.plant_id), **serialize_status(status)}
