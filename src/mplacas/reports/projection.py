from __future__ import annotations

import uuid
from dataclasses import replace
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.read_repository import ConfirmedBillReadRepository
from mplacas.core.authorization import PlantScope, UNRESTRICTED_PLANT_SCOPE
from mplacas.intelligence.cycle_service import analyze_cycle_inputs, load_cycle_inputs
from mplacas.intelligence.executive_service import (
    EnergyCycleNotFoundError,
    assemble_executive_dashboard,
    build_executive_dashboard,
)
from mplacas.intelligence.history_service import compare_cycle_results
from mplacas.reports.contract import MonthlyEnergyReport
from mplacas.reports.lineage import report_lineage
from mplacas.reports.report_projection import project_executive_dashboard

_STABLE_TOLERANCE_PERCENT = Decimal("2.0")


async def build_latest_monthly_report(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    expected_production_kwh: Decimal | None = None,
    stable_tolerance_percent: Decimal = _STABLE_TOLERANCE_PERCENT,
    plant_scope: PlantScope = UNRESTRICTED_PLANT_SCOPE,
) -> MonthlyEnergyReport:
    dashboard = await build_executive_dashboard(
        session,
        plant_id=plant_id,
        expected_production_kwh=expected_production_kwh,
        stable_tolerance_percent=stable_tolerance_percent,
        plant_scope=plant_scope,
    )
    return project_executive_dashboard(dashboard)


async def build_monthly_report_for_bill(
    session: AsyncSession,
    *,
    bill_id: uuid.UUID,
    plant_id: uuid.UUID,
    plant_scope: PlantScope = UNRESTRICTED_PLANT_SCOPE,
) -> MonthlyEnergyReport:
    """Build a canonical report for one confirmed bill without caller-provided assumptions.

    Same calculation as ``build_executive_dashboard_for_bill`` with no expected
    production, but each cycle's inputs are read exactly once and the report
    carries their lineage (DQ-004): the stored digest describes the very values
    the numbers came from. Reading the current cycle twice, as the dashboard
    path does, could mix two database states under READ COMMITTED.
    """
    repository = ConfirmedBillReadRepository(session, plant_scope=plant_scope)
    current_bill = await repository.by_id(bill_id, plant_id=plant_id)
    if current_bill is None:
        raise EnergyCycleNotFoundError("confirmed bill not found for plant")
    previous_bill = await repository.previous_before(
        plant_id=current_bill.plant_id, reference_month=current_bill.bill.reference_month
    )
    current_inputs = await load_cycle_inputs(session, confirmed_bill=current_bill)
    previous_inputs = (
        None
        if previous_bill is None
        else await load_cycle_inputs(session, confirmed_bill=previous_bill)
    )
    current = analyze_cycle_inputs(current_inputs)
    trend = (
        None
        if previous_inputs is None
        else compare_cycle_results(
            current_result=current,
            previous_result=analyze_cycle_inputs(previous_inputs),
            stable_tolerance_percent=_STABLE_TOLERANCE_PERCENT,
        )
    )
    report = project_executive_dashboard(assemble_executive_dashboard(current=current, trend=trend))
    return replace(report, lineage=report_lineage(current_inputs, previous_inputs))
