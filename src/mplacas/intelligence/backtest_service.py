"""Plant-level backtest assembly (INT-014): data access only, math in ``backtest``."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.read_repository import ConfirmedBillReadRepository
from mplacas.core.authorization import UNRESTRICTED_PLANT_SCOPE, PlantScope
from mplacas.db.models import Plant
from mplacas.intelligence.backtest import (
    BACKTEST_MODEL_VERSION,
    AccuracyMetrics,
    BacktestPeriod,
    ExclusionReason,
    RealizedSaving,
    SeriesNature,
    accuracy,
    simulate_cycle_production,
    simulate_savings,
)
from mplacas.intelligence.cycle_service import (
    CycleInputs,
    analyze_cycle_inputs,
    load_cycle_inputs,
)
from mplacas.intelligence.investor_service import commissioning_month, counts_in_savings
from mplacas.reports.snapshot import MonthlyReportSnapshotRepository

# Cycles replayed for the inverter/bill series (each loads one input window).
MAX_CYCLES = 24
NO_FORECAST_METHOD = "NO_FORECAST_METHOD"
_SAVINGS_METRIC_KEY = "estimated_savings_brl"


class BacktestPlantNotFoundError(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class BacktestSeries:
    key: str
    unit: str
    nature: SeriesNature
    method: str | None
    # MEASURED (inverter, bill) or ESTIMATED (counterfactual savings).
    actual_nature: str | None
    unavailable_reason: str | None
    periods: tuple[BacktestPeriod, ...]
    metrics: AccuracyMetrics | None


@dataclass(frozen=True, slots=True)
class PlantBacktest:
    plant_id: uuid.UUID
    model_version: str
    cycles_evaluated: int
    series: tuple[BacktestSeries, ...]


def _unavailable(key: str, unit: str) -> BacktestSeries:
    # MPlacas has never recorded a forecast of this quantity nor has a method
    # that predicts it; reconstructing one would be inventing it.
    return BacktestSeries(
        key=key,
        unit=unit,
        nature=SeriesNature.UNAVAILABLE,
        method=None,
        actual_nature=None,
        unavailable_reason=NO_FORECAST_METHOD,
        periods=(),
        metrics=None,
    )


def _decimal(value: str | None) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        parsed = Decimal(value)
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


async def get_plant_backtest(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    plant_scope: PlantScope = UNRESTRICTED_PLANT_SCOPE,
) -> PlantBacktest:
    if not plant_scope.allows(plant_id):
        raise BacktestPlantNotFoundError("plant not found")
    plant = await session.get(Plant, plant_id)
    if plant is None:
        raise BacktestPlantNotFoundError("plant not found")

    bills = await ConfirmedBillReadRepository(session, plant_scope=plant_scope).list_for_plant(
        plant_id=plant_id
    )
    recent = bills[-MAX_CYCLES:]
    inputs = tuple([await load_cycle_inputs(session, confirmed_bill=bill) for bill in recent])

    commissioned = commissioning_month(plant.commissioned_on)
    snapshots = await MonthlyReportSnapshotRepository(
        session, plant_scope=plant_scope
    ).list_for_plant(plant_id=plant_id)
    realized = tuple(
        RealizedSaving(
            reference_month=snapshot.report.reference_month,
            bill_id=snapshot.report.bill_id,
            value=_decimal(
                next(
                    (m.value for m in snapshot.report.metrics if m.key == _SAVINGS_METRIC_KEY),
                    None,
                )
            ),
            counts=counts_in_savings(snapshot.report.reference_month, commissioned),
            lineage_inputs_sha256=(
                None
                if snapshot.report.lineage is None
                else snapshot.report.lineage.inputs_sha256
            ),
        )
        for snapshot in snapshots
    )
    # All reads are done; the rest is pure CPU. Run it off the event loop so
    # one plant's backtest never stalls other requests (ADR-103, custo).
    return await asyncio.to_thread(_assemble, plant_id, inputs, realized)


def _assemble(
    plant_id: uuid.UUID,
    inputs: tuple[CycleInputs, ...],
    realized: tuple[RealizedSaving, ...],
) -> PlantBacktest:
    production: list[BacktestPeriod] = []
    bill_model: list[BacktestPeriod] = []
    for cycle in inputs:
        confirmed = cycle.confirmed_bill
        production.append(simulate_cycle_production(cycle))
        modeled = analyze_cycle_inputs(cycle).intelligence.modeled_bill_brl
        bill_model.append(
            BacktestPeriod(
                reference_month=confirmed.bill.reference_month,
                bill_id=confirmed.id,
                predicted=modeled,
                actual=confirmed.bill.total_amount_brl,
                included=modeled is not None,
                exclusion_reason=None if modeled is not None else ExclusionReason.NO_PREDICTION,
            )
        )
    savings = simulate_savings(realized)[-MAX_CYCLES:]

    production_periods = tuple(production)
    bill_periods = tuple(bill_model)
    return PlantBacktest(
        plant_id=plant_id,
        model_version=BACKTEST_MODEL_VERSION,
        cycles_evaluated=len(inputs),
        series=(
            BacktestSeries(
                key="production_kwh",
                unit="kWh",
                nature=SeriesNature.RETROSPECTIVE_SIMULATION,
                method="ADR_082_YIELD_PRIOR_30_DAYS",
                actual_nature="MEASURED",
                unavailable_reason=None,
                periods=production_periods,
                metrics=accuracy(production_periods, quantum=Decimal("0.001")),
            ),
            _unavailable("injected_kwh", "kWh"),
            _unavailable("consumption_kwh", "kWh"),
            BacktestSeries(
                key="savings_brl",
                unit="BRL",
                nature=SeriesNature.RETROSPECTIVE_SIMULATION,
                method="ADR_079_RECENT_AVERAGE",
                actual_nature="ESTIMATED",
                unavailable_reason=None,
                periods=savings,
                metrics=accuracy(savings, quantum=Decimal("0.01")),
            ),
            BacktestSeries(
                key="bill_amount_brl",
                unit="BRL",
                nature=SeriesNature.MODEL_RECONCILIATION,
                method="ADR_078_MODELED_BILL",
                actual_nature="MEASURED",
                unavailable_reason=None,
                periods=bill_periods,
                metrics=accuracy(bill_periods, quantum=Decimal("0.01")),
            ),
        ),
    )
