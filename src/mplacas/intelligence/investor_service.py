"""Painel do investidor: junta dados da usina, snapshots e indicadores (ADR-079).

Leitura (a única escrita possível é o reabastecimento de taxas públicas de
CDI/IPCA em ``market_index_monthly``). Toda a matemática fica em
``investor_metrics``; aqui só se reúne e se decide o que está disponível.
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.read_repository import ConfirmedBillReadRepository
from mplacas.core.plant_time import plant_local_today
from mplacas.core.authorization import UNRESTRICTED_PLANT_SCOPE, PlantScope
from mplacas.db.models import Plant
from mplacas.intelligence.investor_metrics import (
    GD_II_CUTOFF,
    LAST_TRANSITION_YEAR,
    InvestorPremises,
    Projection,
    RealizedComparison,
    add_months,
    annualize,
    months_between,
    project,
    realized_comparison,
)
from mplacas.market.bcb import BcbSgsClient
from mplacas.market.service import last_closed_month, monthly_rates
from mplacas.reports.contract import MonthlyEnergyReport
from mplacas.reports.snapshot import MonthlyReportSnapshot, MonthlyReportSnapshotRepository

_SAVINGS_METRIC_KEY = "estimated_savings_brl"
# Abaixo disto a média mensal ainda não cobre as estações do ano.
MINIMUM_CYCLES_FOR_CONFIDENT_BASELINE = 12
# Fórmula da economia corrigida: injeção pelo medidor (ADR-078, 0.3.0) e
# conta "sem a usina" pela tarifa cheia homologada (ADR-080, 0.4.0). Ciclos
# calculados antes disso subestimam a economia e marcam a estimativa.
CORRECTED_CALCULATION_VERSION = (0, 4, 0)


class InvestorUnavailableReason(str, enum.Enum):
    INVESTMENT_NOT_REGISTERED = "INVESTMENT_NOT_REGISTERED"
    COMMISSIONING_DATE_MISSING = "COMMISSIONING_DATE_MISSING"
    NO_CONSOLIDATED_SAVINGS = "NO_CONSOLIDATED_SAVINGS"
    MARKET_DATA_UNAVAILABLE = "MARKET_DATA_UNAVAILABLE"
    # F-08: GD II com fatura de 2029 em diante — o Fio B do art. 17 ainda não
    # tem regra, então não dá para deduzir a tarifa do Fio B pleno (mesma
    # barreira da ampliação).
    TRANSITION_ENDED = "TRANSITION_ENDED"


class InvestorPlantNotFoundError(LookupError):
    """A usina não existe no escopo de quem chamou."""


@dataclass(frozen=True, slots=True)
class InvestorPanel:
    plant_id: uuid.UUID
    unavailable_reason: InvestorUnavailableReason | None
    investment_brl: Decimal | None
    commissioned_month: str | None
    months_since_commissioning: int | None
    cycles_counted: int
    calculation_versions: tuple[str, ...]
    includes_pre_correction_cycles: bool
    # Separação das duas causas (cada uma com a sua frase na tela):
    # - ``pre_injection_fix``: ciclos calculados antes da correção 0.4.0
    #   (injeção pelo medidor + tarifa cheia): TENDEM A SUBESTIMAR a economia.
    # - ``bill_tariff_floor``: ciclo sem tarifa homologada cadastrada; a
    #   economia usa o preço da fatura e é um PISO.
    pre_injection_fix: bool
    bill_tariff_floor: bool
    low_confidence_baseline: bool
    cdi_12m_per_year: Decimal | None
    ipca_12m_per_year: Decimal | None
    indices_as_of_month: str | None
    realized: RealizedComparison | None
    projection: Projection | None
    premises: InvestorPremises | None


def calculation_version_tuple(version: str) -> tuple[int, ...]:
    parts: list[int] = []
    for part in version.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    # "0.3" é a mesma versão que "0.3.0": completa com zeros para comparar.
    while len(parts) < len(CORRECTED_CALCULATION_VERSION):
        parts.append(0)
    return tuple(parts)


def _last_twelve_contiguous(months: list[str]) -> bool:
    """Os 12 últimos meses formam uma janela de calendário sem buracos."""
    return len(months) >= 12 and months_between(months[-12], months[-1]) == 11


def commissioning_month(commissioned_on: date | None) -> str | None:
    """Mês ``AAAA-MM`` da ligação da usina; ``None`` sem data de ligação.

    Regra única do mês de ligação (ADR-079): a fatura desse mês é de geração
    parcial. Reusada pelo histórico mensal para marcar o ciclo.
    """
    return commissioned_on.strftime("%Y-%m") if commissioned_on else None


def counts_in_savings(reference_month: str, commissioned_month: str | None) -> bool:
    """Regra única: o mês entra na conta de economia?

    Só meses ESTRITAMENTE posteriores ao mês de ligação (ADR-079); sem data de
    ligação nada é excluído. Usada pelo painel do investidor, pela expansão e
    pelo histórico mensal.
    """
    return commissioned_month is None or reference_month > commissioned_month


@dataclass(frozen=True, slots=True)
class CycleSavings:
    """Economia do ciclo que VALE para o mês, tal como gravada (nada recalculado)."""

    reference_month: str
    value: Decimal | None  # None: indisponível, vazia ou ilegível; nunca vira zero
    report: MonthlyEnergyReport  # relatório do snapshot vencedor


def effective_cycle_savings(
    snapshots: Sequence[MonthlyReportSnapshot], commissioned_month: str | None
) -> list[CycleSavings]:
    """Regra única do "ciclo que vale por mês" (INT-AUD-2026-12, F-01/F-09).

    ``snapshots`` em ordem de mês e, dentro do mês, de entrada da fatura no
    sistema, com o id da fatura como desempate (``list_for_plant``, F-10). Num
    refaturamento vence a fatura que entrou por último, seja
    qual for o valor dele: se a fatura refeita não tem economia, o mês fica sem
    economia (nunca vale a da fatura superada). Mês da ligação e anteriores
    ficam fora (``counts_in_savings``). Valor ilegível ou não finito é ``None``.
    Usada pelo ROI e pelo painel do investidor, a mesma do histórico mensal.
    """
    by_month: dict[str, CycleSavings] = {}
    for snapshot in snapshots:
        report = snapshot.report
        if not counts_in_savings(report.reference_month, commissioned_month):
            continue
        metric = next((m for m in report.metrics if m.key == _SAVINGS_METRIC_KEY), None)
        value: Decimal | None = None
        if metric is not None and metric.value != "":
            try:
                value = Decimal(metric.value)
            except InvalidOperation:
                value = None
            if value is not None and not value.is_finite():
                value = None
        by_month[report.reference_month] = CycleSavings(report.reference_month, value, report)
    return [by_month[month] for month in sorted(by_month)]


@dataclass(frozen=True, slots=True)
class SavingsQuality:
    """Marcas de qualidade da economia somada (INT-AUD-2026-12, F-02).

    Regra única para o painel do investidor e o ROI: as duas telas que mostram
    economia acumulada marcam a mesma estimativa do mesmo jeito.
    """

    calculation_versions: tuple[str, ...]
    # Ciclos calculados antes da correção 0.4.0 (injeção pelo medidor + tarifa
    # cheia): TENDEM A SUBESTIMAR a economia.
    pre_injection_fix: bool
    # Ciclo sem tarifa homologada cadastrada: a economia usa o preço da fatura
    # e é um PISO.
    bill_tariff_floor: bool

    @property
    def includes_pre_correction_cycles(self) -> bool:
        return self.pre_injection_fix or self.bill_tariff_floor


def savings_quality(cycles: Sequence[CycleSavings]) -> SavingsQuality:
    """Versões e avisos dos ciclos que ENTRAM na soma (só os que têm valor).

    Ciclo sem economia não soma, então também não marca a estimativa.
    """
    versions: set[str] = set()
    bill_tariff_cycles = 0
    for cycle in cycles:
        if cycle.value is None:
            continue
        report = cycle.report
        versions.add(report.calculation_version)
        # Ciclo 0.4.0+ calculado sem a tarifa cheia (vigência não cadastrada,
        # ADR-080): a economia é um piso, então a estimativa fica marcada.
        tariff_source = next(
            (m.value for m in report.metrics if m.key == "savings_tariff_source"), None
        )
        if tariff_source and tariff_source != "DISTRIBUTOR_FULL_TARIFF":
            bill_tariff_cycles += 1
    sorted_versions = tuple(sorted(versions, key=calculation_version_tuple))
    return SavingsQuality(
        calculation_versions=sorted_versions,
        pre_injection_fix=any(
            calculation_version_tuple(v) < CORRECTED_CALCULATION_VERSION for v in sorted_versions
        ),
        bill_tariff_floor=bill_tariff_cycles > 0,
    )


async def get_investor_panel(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    today: date | None = None,
    bcb_client: BcbSgsClient | None,
    plant_scope: PlantScope = UNRESTRICTED_PLANT_SCOPE,
) -> InvestorPanel:
    if not plant_scope.allows(plant_id):
        raise InvestorPlantNotFoundError("plant not found")
    plant = await session.get(Plant, plant_id)
    if plant is None:
        raise InvestorPlantNotFoundError("plant not found")
    # E-10/F-03: "hoje" é a data no fuso da usina, não a do processo.
    if today is None:
        today = plant_local_today(plant.timezone)

    snapshots = await MonthlyReportSnapshotRepository(
        session, plant_scope=plant_scope
    ).list_for_plant(plant_id=plant_id)
    investment = plant.investment_amount_brl
    commissioned_on = plant.commissioned_on
    commissioned_month = commissioning_month(commissioned_on)
    # Um ciclo por mês (o refaturamento mais recente vence, F-01); mês da
    # ligação e anteriores fora de tudo, inclusive versões e avisos (ADR-079).
    cycles = effective_cycle_savings(snapshots, commissioned_month)
    savings: dict[str, Decimal] = {
        cycle.reference_month: cycle.value for cycle in cycles if cycle.value is not None
    }
    quality = savings_quality(cycles)
    sorted_versions = quality.calculation_versions
    pre_injection_fix = quality.pre_injection_fix
    bill_tariff_floor = quality.bill_tariff_floor
    pre_correction = quality.includes_pre_correction_cycles

    def unavailable(reason: InvestorUnavailableReason, **extra: object) -> InvestorPanel:
        base: dict[str, object] = dict(
            plant_id=plant_id,
            unavailable_reason=reason,
            investment_brl=investment,
            commissioned_month=commissioned_month,
            months_since_commissioning=None,
            cycles_counted=len(savings),
            calculation_versions=sorted_versions,
            includes_pre_correction_cycles=pre_correction,
            pre_injection_fix=pre_injection_fix,
            bill_tariff_floor=bill_tariff_floor,
            low_confidence_baseline=len(savings) < MINIMUM_CYCLES_FOR_CONFIDENT_BASELINE,
            cdi_12m_per_year=None,
            ipca_12m_per_year=None,
            indices_as_of_month=None,
            realized=None,
            projection=None,
            premises=None,
        )
        base.update(extra)
        return InvestorPanel(**base)  # type: ignore[arg-type]

    if investment is None or investment <= 0:
        return unavailable(InvestorUnavailableReason.INVESTMENT_NOT_REGISTERED)
    if commissioned_on is None or commissioned_month is None:
        return unavailable(InvestorUnavailableReason.COMMISSIONING_DATE_MISSING)
    if not savings:
        return unavailable(InvestorUnavailableReason.NO_CONSOLIDATED_SAVINGS)

    closed = last_closed_month(today)
    # CDI desde a ligação (para o realizado) e pelo menos 12 meses (premissa).
    cdi_start = min(add_months(commissioned_month, 1), add_months(closed, -11))
    cdi = await monthly_rates(
        session, "CDI", start_month=cdi_start, end_month=closed, client=bcb_client, today=today
    )
    ipca = await monthly_rates(
        session,
        "IPCA",
        start_month=add_months(closed, -14),
        end_month=closed,
        client=bcb_client,
        today=today,
    )
    cdi_months = sorted(cdi)
    ipca_months = sorted(ipca)
    if not _last_twelve_contiguous(cdi_months) or not _last_twelve_contiguous(ipca_months):
        return unavailable(InvestorUnavailableReason.MARKET_DATA_UNAVAILABLE)

    cdi_12m = annualize([cdi[m] for m in cdi_months[-12:]])
    ipca_12m = annualize([ipca[m] for m in ipca_months[-12:]])
    as_of = cdi_months[-1]

    premises = InvestorPremises(
        cdi_per_year=cdi_12m.quantize(Decimal("0.0001")),
        ipca_per_year=ipca_12m.quantize(Decimal("0.0001")),
        tariff_growth_per_year=ipca_12m.quantize(Decimal("0.0001")),
    )

    latest_bill = await ConfirmedBillReadRepository(session, plant_scope=plant_scope).latest(
        plant_id=plant_id
    )
    compensated = latest_bill.bill.compensated_kwh if latest_bill else None
    wire_b = latest_bill.bill.wire_b_tariff_brl_kwh if latest_bill else None
    wire_b_year = int(latest_bill.bill.reference_month[:4]) if latest_bill else None

    realized = realized_comparison(
        investment_brl=investment,
        start_month=commissioned_month,
        savings_by_month=savings,
        cdi_by_month=cdi,
        as_of_month=as_of,
    )
    if (
        commissioned_on >= GD_II_CUTOFF
        and wire_b_year is not None
        and wire_b_year > LAST_TRANSITION_YEAR
    ):
        return unavailable(InvestorUnavailableReason.TRANSITION_ENDED)
    year, month = (int(part) for part in commissioned_month.split("-"))
    months_since = (today.year - year) * 12 + (today.month - month)
    projection = project(
        investment_brl=investment,
        months_elapsed=max(0, months_since),
        start_month=commissioned_month,
        commissioned_on=commissioned_on,
        savings_by_month=savings,
        compensated_kwh_per_month=compensated,
        wire_b_tariff_brl_kwh=wire_b,
        wire_b_reference_year=wire_b_year,
        premises=premises,
    )
    if projection is None:
        return unavailable(InvestorUnavailableReason.NO_CONSOLIDATED_SAVINGS)
    return InvestorPanel(
        plant_id=plant_id,
        unavailable_reason=None,
        investment_brl=investment,
        commissioned_month=commissioned_month,
        months_since_commissioning=max(0, months_since),
        cycles_counted=len(savings),
        calculation_versions=sorted_versions,
        includes_pre_correction_cycles=pre_correction,
        pre_injection_fix=pre_injection_fix,
        bill_tariff_floor=bill_tariff_floor,
        # A média de partida usa só os últimos 12 meses: a confiança depende de
        # quantos deles existem, não do total de faturas.
        low_confidence_baseline=projection.baseline_cycles < MINIMUM_CYCLES_FOR_CONFIDENT_BASELINE,
        cdi_12m_per_year=premises.cdi_per_year,
        ipca_12m_per_year=premises.ipca_per_year,
        indices_as_of_month=as_of,
        realized=realized,
        projection=projection,
        premises=premises,
    )
