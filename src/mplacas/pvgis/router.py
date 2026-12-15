"""Segunda opinião do PVGIS para o painel (ADR-110). Só leitura."""

from __future__ import annotations

from fastapi import APIRouter

from mplacas.core.plant_time import plant_local_today
from mplacas.core.tenancy import ReadPlant
from mplacas.db.models import Plant
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_principal_context
from mplacas.pvgis.client import DEFAULT_SYSTEM_LOSS_PERCENT
from mplacas.pvgis.compare import PVGIS_COMPARE_VERSION, PvgisComparison
from mplacas.pvgis.service import pvgis_comparison, pvgis_fetcher

router = APIRouter(prefix="/pvgis", tags=["pvgis"])


def serialize_comparison(comparison: PvgisComparison) -> dict[str, object]:
    estimate = comparison.estimate
    percent = comparison.summary_percent
    return {
        "model_version": PVGIS_COMPARE_VERSION,
        "system_loss_percent": str(DEFAULT_SYSTEM_LOSS_PERCENT),
        "radiation_db": estimate.radiation_db,
        "radiation_years": (
            [estimate.year_min, estimate.year_max]
            if estimate.year_min is not None and estimate.year_max is not None
            else None
        ),
        "expected_yearly_kwh": str(estimate.yearly_kwh),
        "expected_monthly_kwh": {
            str(month): str(value) for month, value in estimate.monthly_kwh.items()
        },
        "current_month_expected_kwh": str(comparison.current_month_expected_kwh),
        "summary": {
            "months": comparison.summary_months,
            "measured_kwh": str(comparison.summary_measured_kwh),
            "expected_kwh": str(comparison.summary_expected_kwh),
            "percent": str(round(percent, 1)) if percent is not None else None,
            "verdict": comparison.verdict,
        },
        "months": [
            {
                "month": month.month_start.isoformat()[:7],
                "days_measured": month.days_measured,
                "days_in_month": month.days_in_month,
                "measured_kwh": str(month.measured_kwh),
                "expected_kwh": str(round(month.expected_kwh, 1)),
                "percent": str(round(month.percent, 1)),
            }
            for month in comparison.months
        ],
    }


@router.get("/comparison")
async def comparison(scoped: ReadPlant) -> dict[str, object]:
    """Produção medida de cada mês fechado contra o esperado do PVGIS."""
    async with SessionFactory() as session:
        await set_principal_context(session, scoped.principal)
        plant = await session.get(Plant, scoped.plant_id)
        today = plant_local_today(plant.timezone if plant is not None else None)
        result, status = await pvgis_comparison(
            session, plant_id=scoped.plant_id, today=today, fetcher=pvgis_fetcher()
        )
    body: dict[str, object] = {"plant_id": str(scoped.plant_id), "status": status}
    if result is not None:
        body.update(serialize_comparison(result))
    return body
