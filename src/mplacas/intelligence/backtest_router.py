"""HTTP surface of the retrospective validation (INT-014). Read only."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from mplacas.core.tenancy import ReadPlant
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_principal_context
from mplacas.intelligence.backtest import AccuracyMetrics, BacktestPeriod
from mplacas.intelligence.backtest_service import (
    BacktestPlantNotFoundError,
    BacktestSeries,
    PlantBacktest,
    get_plant_backtest,
)

router = APIRouter(prefix="/energy", tags=["energy"])


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _period(period: BacktestPeriod) -> dict[str, object]:
    return {
        "reference_month": period.reference_month,
        "bill_id": _text(period.bill_id),
        "predicted": _text(period.predicted),
        "actual": _text(period.actual),
        "error": _text(period.error),
        "error_percent": _text(period.error_percent),
        "included": period.included,
        "exclusion_reason": _text(period.exclusion_reason),
        "evaluated_days": period.evaluated_days,
        "cycle_days": period.cycle_days,
        "reference_count": period.reference_count,
        "lineage_inputs_sha256": period.lineage_inputs_sha256,
    }


def _metrics(metrics: AccuracyMetrics | None) -> dict[str, object] | None:
    if metrics is None:
        return None
    return {
        "valid_periods": metrics.valid_periods,
        "mae": _text(metrics.mae),
        "rmse": _text(metrics.rmse),
        "mape_percent": _text(metrics.mape_percent),
        "mape_zero_actual_excluded": metrics.mape_zero_actual_excluded,
        "wape_percent": _text(metrics.wape_percent),
        "bias": _text(metrics.bias),
        "bias_percent": _text(metrics.bias_percent),
        "tendency": metrics.tendency.value,
    }


def _series(series: BacktestSeries) -> dict[str, object]:
    return {
        "key": series.key,
        "unit": series.unit,
        "nature": series.nature.value,
        "method": series.method,
        "actual_nature": series.actual_nature,
        "unavailable_reason": series.unavailable_reason,
        "periods": [_period(period) for period in series.periods],
        "metrics": _metrics(series.metrics),
    }


def serialize_backtest(backtest: PlantBacktest) -> dict[str, object]:
    return {
        "plant_id": str(backtest.plant_id),
        "model_version": backtest.model_version,
        "cycles_evaluated": backtest.cycles_evaluated,
        "series": [_series(series) for series in backtest.series],
    }


@router.get("/backtest/latest")
async def latest_backtest(scoped: ReadPlant, response: Response) -> dict[str, object]:
    """Precisão das estimativas nos ciclos encerrados (INT-014).

    Só simulações retrospectivas de métodos que o sistema já tem, com dados
    anteriores a cada período, e a conciliação do modelo de fatura. Nada é
    gravado e nenhum relatório histórico é alterado.
    """
    async with SessionFactory() as session:
        await set_principal_context(session, scoped.principal)
        try:
            backtest = await get_plant_backtest(
                session, plant_id=scoped.plant_id, plant_scope=scoped.principal.plant_scope
            )
        except BacktestPlantNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    response.headers["Cache-Control"] = "no-store"
    return serialize_backtest(backtest)
