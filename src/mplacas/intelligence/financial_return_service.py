"""ROI / payback projection for a plant's registered investment (ADR-067).

Strictly read-only: sums ``estimated_savings_brl`` across the plant's
existing ``monthly_report_snapshots`` (ADR-038, immutable, versioned) and
never recomputes savings from ``utility_bills`` — the whole point of the
snapshot-backed design is that the number never changes retroactively when
the calculation engine evolves (see ADR-067, "Decisão", item 5).

This module does not materialize any snapshot. Faturas confirmadas antes de
`estimated_savings_brl` existir no relatório mensal permanecem, para sempre,
fora da cobertura (`cycles_counted` menor que `cycles_expected`) — e é isso
que a cobertura explícita torna visível ao usuário, em vez de esconder.
"""

from __future__ import annotations

import enum
import math
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.core.authorization import PlantScope, UNRESTRICTED_PLANT_SCOPE
from mplacas.db.models import Plant
from mplacas.intelligence.investor_service import (
    SavingsQuality,
    commissioning_month,
    effective_cycle_savings,
    savings_quality,
)
from mplacas.reports.snapshot import MonthlyReportSnapshotRepository

_MINIMUM_CYCLES_FOR_PAYBACK = 6


class FinancialReturnUnavailableReason(str, enum.Enum):
    """Shared enum for both ``unavailable_reason`` and
    ``payback_unavailable_reason`` (ADR-067, Decisão item 5).

    Kept as a single enum, deliberately used across two separate response
    fields: with one field alone, a plant with valid ROI but too little
    history to project a payback would have its ROI hidden along with the
    payback — exactly the ambiguity the ADR calls out as unacceptable.
    """

    INVESTMENT_NOT_REGISTERED = "INVESTMENT_NOT_REGISTERED"
    NO_CONSOLIDATED_SAVINGS = "NO_CONSOLIDATED_SAVINGS"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
    # F-06: histórico suficiente, mas a economia média mensal não é positiva —
    # não há payback a projetar, e "histórico insuficiente" seria falso.
    NON_POSITIVE_SAVINGS = "NON_POSITIVE_SAVINGS"


class FinancialReturnPlantNotFoundError(LookupError):
    """The plant does not exist within the caller's scope."""


@dataclass(frozen=True, slots=True)
class FinancialReturnResult:
    plant_id: uuid.UUID
    investment_amount_brl: Decimal | None
    investment_recorded_on: date | None
    commissioned_on: date | None
    accumulated_savings_brl: Decimal | None
    average_monthly_savings_brl: Decimal | None
    cycles_counted: int | None
    cycles_expected: int | None
    roi_percent: Decimal | None
    # (economia acumulada − investimento) ÷ investimento, em %: o lucro real
    # sobre o investimento. Negativo enquanto o investimento não voltou.
    net_gain_percent: Decimal | None
    # Economia acumulada ≥ investimento, sem piso de ciclos (o payback projetado
    # exige 6 ciclos; o fato de já ter voltado, não). ``False`` se indisponível.
    investment_recovered: bool
    payback_projection_months: int | None
    unavailable_reason: FinancialReturnUnavailableReason | None
    payback_unavailable_reason: FinancialReturnUnavailableReason | None
    # Marcas da estimativa (INT-AUD-2026-12, F-02): as mesmas do painel do
    # investidor, para o ROI nunca mostrar economia estimada como realizada.
    calculation_versions: tuple[str, ...] = ()
    pre_injection_fix: bool = False
    bill_tariff_floor: bool = False

    @property
    def includes_pre_correction_cycles(self) -> bool:
        return self.pre_injection_fix or self.bill_tariff_floor


def _expected_cycles(commissioned_on: date, end_reference_month: str) -> int:
    """Ciclos esperados: meses ESTRITAMENTE posteriores ao mês da ligação até
    ``end_reference_month`` ("YYYY-MM"), inclusive. É a mesma regra do painel do
    investidor (``counts_in_savings``): a fatura do mês da ligação é de geração
    parcial e não entra na conta nem na cobertura."""
    end_year, end_month = (int(part) for part in end_reference_month.split("-"))
    return max(0, (end_year - commissioned_on.year) * 12 + (end_month - commissioned_on.month))


def _accumulate_savings(
    snapshots: tuple,
    commissioned_month: str | None = None,
) -> tuple[Decimal, int, str | None, SavingsQuality]:
    """Sum ``estimated_savings_brl`` over the cycle that counts for each month.

    One cycle per month (``effective_cycle_savings``: the latest rebilling
    wins, whatever its value). Cycles without a usable value (metric absent,
    empty, unreadable or non-finite) neither sum nor count (ADR-067). Returns
    the accumulated total, the number of MONTHS that contributed, the most
    recent month among all winning cycles (with or without value), used as the
    upper bound for ``cycles_expected``, and the quality marks of the summed
    cycles (``savings_quality``, the same rule of the investor panel).

    Snapshots do mês da ligação (ou anteriores) ficam fora de tudo, pela regra
    única ``counts_in_savings`` do painel do investidor (ADR-079).
    """
    accumulated = Decimal("0")
    counted = 0
    latest_reference_month: str | None = None
    # Regra única com o painel do investidor e o histórico: um ciclo por mês
    # (refaturamento mais recente vence) e valor ilegível fora da conta
    # (INT-AUD-2026-12, F-01/F-09).
    cycles = effective_cycle_savings(snapshots, commissioned_month)
    for cycle in cycles:
        if latest_reference_month is None or cycle.reference_month > latest_reference_month:
            latest_reference_month = cycle.reference_month
        if cycle.value is None:
            continue
        accumulated += cycle.value
        counted += 1
    return accumulated, counted, latest_reference_month, savings_quality(cycles)


async def get_latest_financial_return(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    plant_scope: PlantScope = UNRESTRICTED_PLANT_SCOPE,
) -> FinancialReturnResult:
    """Compute the ROI/payback indicator for ``plant_id`` (ADR-067).

    Strictly a read: never writes to the database, never materializes a
    snapshot. Raises :class:`FinancialReturnPlantNotFoundError` when the
    plant does not exist within ``plant_scope`` — routers map this to 404,
    the same convention used by every other plant-scoped endpoint.
    """
    if not plant_scope.allows(plant_id):
        raise FinancialReturnPlantNotFoundError("plant not found")
    plant = await session.get(Plant, plant_id)
    if plant is None:
        raise FinancialReturnPlantNotFoundError("plant not found")

    investment_amount_brl = plant.investment_amount_brl
    investment_recorded_on = plant.investment_recorded_on
    commissioned_on = plant.commissioned_on

    if investment_amount_brl is None:
        # ADR-067, item 5: sem CAPEX registrado não há base para nenhum
        # cálculo derivado, incluindo cobertura — todos vêm `null`, não `0`.
        return FinancialReturnResult(
            plant_id=plant_id,
            investment_amount_brl=None,
            investment_recorded_on=investment_recorded_on,
            commissioned_on=commissioned_on,
            accumulated_savings_brl=None,
            average_monthly_savings_brl=None,
            cycles_counted=None,
            cycles_expected=None,
            roi_percent=None,
            net_gain_percent=None,
            investment_recovered=False,
            payback_projection_months=None,
            unavailable_reason=FinancialReturnUnavailableReason.INVESTMENT_NOT_REGISTERED,
            payback_unavailable_reason=None,
        )

    snapshots = await MonthlyReportSnapshotRepository(
        session, plant_scope=plant_scope
    ).list_for_plant(plant_id=plant_id)
    accumulated_savings_brl, cycles_counted, latest_reference_month, quality = (
        _accumulate_savings(snapshots, commissioning_month(commissioned_on))
    )

    cycles_expected = (
        _expected_cycles(commissioned_on, latest_reference_month)
        if commissioned_on is not None and latest_reference_month is not None
        else None
    )

    if cycles_counted == 0:
        return FinancialReturnResult(
            plant_id=plant_id,
            investment_amount_brl=investment_amount_brl,
            investment_recorded_on=investment_recorded_on,
            commissioned_on=commissioned_on,
            accumulated_savings_brl=None,
            average_monthly_savings_brl=None,
            cycles_counted=0,
            cycles_expected=cycles_expected,
            roi_percent=None,
            net_gain_percent=None,
            investment_recovered=False,
            payback_projection_months=None,
            unavailable_reason=FinancialReturnUnavailableReason.NO_CONSOLIDATED_SAVINGS,
            payback_unavailable_reason=None,
        )

    average_monthly_savings_brl = (accumulated_savings_brl / cycles_counted).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    roi_percent = (accumulated_savings_brl / investment_amount_brl * 100).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )

    net_gain_percent = (
        (accumulated_savings_brl - investment_amount_brl) / investment_amount_brl * 100
    ).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if net_gain_percent == 0:
        net_gain_percent = Decimal("0.0")  # nunca "-0.0" (ganho negativo minúsculo)

    payback_unavailable_reason: FinancialReturnUnavailableReason | None = None
    payback_projection_months: int | None = None
    if cycles_counted < _MINIMUM_CYCLES_FOR_PAYBACK:
        payback_unavailable_reason = FinancialReturnUnavailableReason.INSUFFICIENT_HISTORY
    elif average_monthly_savings_brl <= 0:
        payback_unavailable_reason = FinancialReturnUnavailableReason.NON_POSITIVE_SAVINGS
    elif accumulated_savings_brl >= investment_amount_brl:
        # Economia acumulada já cobre o investimento: payback já ocorreu
        # (ADR-067, Decisão item 5).
        payback_projection_months = cycles_counted
    else:
        remaining = investment_amount_brl - accumulated_savings_brl
        extra_cycles = math.ceil(remaining / average_monthly_savings_brl)
        payback_projection_months = cycles_counted + extra_cycles

    return FinancialReturnResult(
        plant_id=plant_id,
        investment_amount_brl=investment_amount_brl,
        investment_recorded_on=investment_recorded_on,
        commissioned_on=commissioned_on,
        accumulated_savings_brl=accumulated_savings_brl,
        average_monthly_savings_brl=average_monthly_savings_brl,
        cycles_counted=cycles_counted,
        cycles_expected=cycles_expected,
        roi_percent=roi_percent,
        net_gain_percent=net_gain_percent,
        investment_recovered=accumulated_savings_brl >= investment_amount_brl,
        payback_projection_months=payback_projection_months,
        unavailable_reason=None,
        payback_unavailable_reason=payback_unavailable_reason,
        calculation_versions=quality.calculation_versions,
        pre_injection_fix=quality.pre_injection_fix,
        bill_tariff_floor=quality.bill_tariff_floor,
    )
