"""Leitura do "Vale a pena ampliar a usina?" (ADR-089).

Só lê o que já está gravado — snapshots dos ciclos, faturas confirmadas e o
cadastro da usina (ADR-038) — e entrega ao motor puro
(:mod:`mplacas.intelligence.expansion`). A conferência da distribuidora de cada
ciclo vem do mesmo histórico da tela de produção, para os dois nunca
divergirem.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.read_repository import ConfirmedBillReadRepository
from mplacas.core.plant_time import plant_local_today
from mplacas.core.authorization import UNRESTRICTED_PLANT_SCOPE, PlantScope
from mplacas.db.models import Device, Plant
from mplacas.intelligence.expansion import (
    STATUS_EXPAND,
    ExpansionAssessment,
    ExpansionPayback,
    expansion_payback,
    ExpansionCycle,
    MoneyInputs,
    assess_expansion,
)
from mplacas.intelligence.investor_metrics import (
    InvestorPremises,
    add_months,
    annualize,
    months_between,
)
from mplacas.intelligence.investor_service import (
    calculation_version_tuple,
    commissioning_month,
    counts_in_savings,
)
from mplacas.market.bcb import BcbSgsClient
from mplacas.photovoltaic.db_models import DailyPvPerformanceRecord
from mplacas.photovoltaic.performance import PERFORMANCE_MODEL_VERSION
from mplacas.photovoltaic.poa import MODEL_VERSION as SOLAR_MODEL_VERSION
from mplacas.market.service import last_closed_month, monthly_rates
from mplacas.reports.history_service import (
    MAX_HISTORY_CYCLES,
    load_monthly_production_history,
)
from mplacas.reports.contract import MonthlyEnergyReport
from mplacas.reports.snapshot import MonthlyReportSnapshotRepository

# Usina ligada a partir daqui, com Fio B na fatura, está na regra simples do
# art. 27 (60/75/90%). Quem protocolou entre 07/01 e 07/07/2023 tem outra
# transição e pode ter ligado ao longo de 2023: aí o Fio B pleno não pode ser
# deduzido da fatura e o valor em reais fica indisponível.
ART_27_REGIME_FROM = date(2024, 1, 1)
_WELL_BELOW_CODE = "PRODUCTION_WELL_BELOW_EXPECTED"
# Tarifa cheia com bandeira e créditos externos separados (ADR-085): ciclo
# anterior a isso não serve de preço para a energia nova.
MONEY_CALCULATION_VERSION = (0, 5, 0)


class ExpansionPlantNotFoundError(LookupError):
    pass


def _decimal(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def _metric(report: MonthlyEnergyReport, key: str) -> str | None:
    for metric in report.metrics:
        if metric.key == key:
            return metric.value if metric.value != "" else None
    return None


async def _daily_dc_capacity(
    session: AsyncSession, *, plant_id: uuid.UUID, cycles: list[dict[str, object]]
) -> dict[date, Decimal]:
    """Potência DC de cada dia com resultado de desempenho na janela (E-12)."""
    bounds = [
        date.fromisoformat(str(value))
        for cycle in cycles
        for value in (cycle.get("cycle_start"), cycle.get("cycle_end"))
        if value
    ]
    if not bounds:
        return {}
    rows = await session.execute(
        select(
            DailyPvPerformanceRecord.observation_date,
            DailyPvPerformanceRecord.dc_capacity_kwp,
        ).where(
            DailyPvPerformanceRecord.plant_id == plant_id,
            DailyPvPerformanceRecord.performance_model_version == PERFORMANCE_MODEL_VERSION,
            DailyPvPerformanceRecord.solar_model_version == SOLAR_MODEL_VERSION,
            DailyPvPerformanceRecord.observation_date >= min(bounds),
            DailyPvPerformanceRecord.observation_date <= max(bounds),
        )
    )
    return {day: dc for day, dc in rows.all() if dc is not None and dc > 0}


def _cycle_dc_capacity(
    dc_by_day: dict[date, Decimal], *, start: object, end: object
) -> Decimal | None:
    """Média da potência DC dos dias do ciclo que têm resultado; ``None`` sem nenhum."""
    if not start or not end:
        return None
    first, last = date.fromisoformat(str(start)), date.fromisoformat(str(end))
    values = [dc for day, dc in dc_by_day.items() if first <= day <= last]
    if not values:
        return None
    return sum(values, Decimal("0")) / Decimal(len(values))


async def get_expansion_assessment(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    today: date | None = None,
    plant_scope: PlantScope = UNRESTRICTED_PLANT_SCOPE,
    bcb_client: BcbSgsClient | None = None,
) -> tuple[ExpansionAssessment, tuple[str, ...], ExpansionPayback]:
    """Avaliação, avisos de contexto (cadastro da usina) e retorno da proposta.

    A única escrita possível é o reabastecimento das taxas públicas de
    CDI/IPCA (``market_index_monthly``), como no painel do investidor.
    """
    if not plant_scope.allows(plant_id):
        raise ExpansionPlantNotFoundError("plant not found")
    plant = await session.get(Plant, plant_id)
    if plant is None:
        raise ExpansionPlantNotFoundError("plant not found")
    # E-10/F-03: "hoje" é a data no fuso da usina, não a do processo.
    if today is None:
        today = plant_local_today(plant.timezone)
    devices = (await session.scalars(select(Device).where(Device.plant_id == plant_id))).all()

    history = await load_monthly_production_history(
        session, plant_id=plant_id, plant_scope=plant_scope, limit=MAX_HISTORY_CYCLES
    )
    snapshots = await MonthlyReportSnapshotRepository(
        session, plant_scope=plant_scope
    ).list_recent_for_plant(plant_id=plant_id, limit=MAX_HISTORY_CYCLES)
    reports = {(s.report.reference_month, str(s.report.bill_id)): s.report for s in snapshots}
    bills = {
        str(confirmed.id): confirmed.bill
        for confirmed in await ConfirmedBillReadRepository(
            session, plant_scope=plant_scope
        ).list_for_plant(plant_id=plant_id)
    }

    context: list[str] = []
    commissioned_month = commissioning_month(plant.commissioned_on)
    if commissioned_month is None:
        context.append("COMMISSIONING_DATE_MISSING")

    raw_cycles = history["cycles"]
    assert isinstance(raw_cycles, list)
    # Um ciclo por mês (o mais recente do refaturamento vence) e só depois do
    # mês da ligação, cuja fatura é de geração parcial.
    by_month: dict[str, dict[str, object]] = {}
    for cycle in raw_cycles:
        month = str(cycle["reference_month"])
        if counts_in_savings(month, commissioned_month):
            by_month[month] = cycle
    ordered = [by_month[m] for m in sorted(by_month)]

    dc_by_day = await _daily_dc_capacity(session, plant_id=plant_id, cycles=ordered)
    cycles: list[ExpansionCycle] = []
    for cycle in ordered:
        check = cycle["utility_check"]
        assert isinstance(check, dict)
        quality = cycle.get("quality") or {}
        assert isinstance(quality, dict)
        report = reports.get((str(cycle["reference_month"]), str(cycle["bill_id"])))
        bill = bills.get(str(cycle["bill_id"]))
        start, end = cycle.get("cycle_start"), cycle.get("cycle_end")
        days = (
            # O ciclo da fatura inclui os dois extremos (billing/models.py).
            (date.fromisoformat(str(end)) - date.fromisoformat(str(start))).days + 1
            if start and end
            else None
        )
        cycles.append(
            ExpansionCycle(
                reference_month=str(cycle["reference_month"]),
                imported_kwh=_decimal(cycle.get("imported_kwh")),
                meter_export_kwh=_decimal(check.get("meter_export_kwh")),
                production_kwh=_decimal(cycle.get("production_kwh")),
                production_estimated=any(
                    (quality.get(key) or 0) > 0
                    for key in (
                        "estimated_production_days",
                        "missing_days",
                        "unavailable_days",
                        "incomplete_days",
                        "provisional_days",
                    )
                ),
                cycle_days=days if days and days > 0 else None,
                utility_verdict=str(check.get("verdict")),
                production_well_below_expected=bool(
                    report and any(d.code == _WELL_BELOW_CODE for d in report.diagnostics)
                ),
                generation_share_percent=bill.generation_share_percent if bill else None,
                credit_balance_kwh=bill.credit_balance_kwh if bill else None,
                dc_capacity_kwp=_cycle_dc_capacity(dc_by_day, start=start, end=end),
            )
        )

    window_start = len(cycles) - 12
    previous_balance = None
    if window_start >= 0 and cycles:
        first_check = ordered[window_start]["utility_check"]
        assert isinstance(first_check, dict)
        previous_balance = _decimal(first_check.get("previous_balance_kwh"))

    money_inputs = None
    if ordered:
        latest = ordered[-1]
        latest_check = latest["utility_check"]
        assert isinstance(latest_check, dict)
        report = reports.get((str(latest["reference_month"]), str(latest["bill_id"])))
        bill = bills.get(str(latest["bill_id"]))
        version_ok = report is not None and (
            calculation_version_tuple(report.calculation_version) >= MONEY_CALCULATION_VERSION
        )
        tariff_class_presumed = bool(
            report
            and any(m.key == "tariff_class" and m.nature == "ASSUMPTION" for m in report.metrics)
        )
        if tariff_class_presumed:
            context.append("TARIFF_CLASS_PRESUMED")
        money_inputs = MoneyInputs(
            reference_month=str(latest["reference_month"]),
            full_tariff_brl_kwh=(
                _decimal(_metric(report, "savings_tariff_brl_kwh"))
                if report is not None
                and _metric(report, "savings_tariff_source") == "DISTRIBUTOR_FULL_TARIFF"
                and version_ok
                else None
            ),
            wire_b_tariff_brl_kwh=bill.wire_b_tariff_brl_kwh if bill else None,
            model_matches_bill=latest_check.get("credit_unit_value_brl") is not None,
            regime_confirmed=(
                plant.commissioned_on is not None
                and plant.commissioned_on >= ART_27_REGIME_FROM
                and bill is not None
                and bill.wire_b_tariff_brl_kwh is not None
            ),
        )

    single_ac = devices[0].ac_capacity_kw if len(devices) == 1 else None
    if single_ac is None and len(devices) == 1:
        single_ac = plant.ac_capacity_kw
    installed = plant.installed_power_kwp
    if installed is None and devices and all(d.dc_capacity_kwp for d in devices):
        installed = sum((d.dc_capacity_kwp for d in devices if d.dc_capacity_kwp), Decimal("0"))

    assessment = assess_expansion(
        cycles=cycles,
        previous_balance_kwh=previous_balance,
        installed_kwp=installed,
        device_count=len(devices),
        inverter_ac_kw=single_ac,
        money_inputs=money_inputs,
        request_year=today.year,
    )
    premises, as_of = (None, None)
    if (
        assessment.status == STATUS_EXPAND
        and plant.expansion_proposal_brl is not None
        and assessment.money is not None
        and assessment.money.unavailable_reason is None
    ):
        premises, as_of = await _market_premises(session, today=today, client=bcb_client)
    payback = expansion_payback(
        assessment=assessment,
        money_inputs=money_inputs,
        proposal_brl=plant.expansion_proposal_brl,
        includes_inverter=plant.expansion_proposal_includes_inverter,
        recorded_on=plant.expansion_proposal_recorded_on,
        premises=premises,
        indices_as_of_month=as_of,
        today=today,
    )
    return assessment, tuple(context), payback


async def _market_premises(
    session: AsyncSession, *, today: date, client: BcbSgsClient | None
) -> tuple[InvestorPremises | None, str | None]:
    """CDI e IPCA dos últimos 12 meses fechados — as mesmas premissas do
    painel do investidor (ADR-079). Sem 12 meses seguidos, sem retorno."""
    closed = last_closed_month(today)
    start = add_months(closed, -14)
    cdi = await monthly_rates(
        session, "CDI", start_month=start, end_month=closed, client=client, today=today
    )
    ipca = await monthly_rates(
        session, "IPCA", start_month=start, end_month=closed, client=client, today=today
    )
    cdi_months, ipca_months = sorted(cdi), sorted(ipca)
    for months in (cdi_months, ipca_months):
        if len(months) < 12 or months_between(months[-12], months[-1]) != 11:
            return None, None
    cdi_12m = annualize([cdi[m] for m in cdi_months[-12:]]).quantize(Decimal("0.0001"))
    ipca_12m = annualize([ipca[m] for m in ipca_months[-12:]]).quantize(Decimal("0.0001"))
    return (
        InvestorPremises(
            cdi_per_year=cdi_12m, ipca_per_year=ipca_12m, tariff_growth_per_year=ipca_12m
        ),
        cdi_months[-1],
    )
