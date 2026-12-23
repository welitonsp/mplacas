"""Previsão da próxima fatura (INT-014, docs/PLANO_INT_014_PREVISAO.md, ADR-104).

Funções puras, sem banco. Prevê, para o ciclo em andamento (da última leitura
do medidor até a próxima):

- a produção das placas (o que o inversor já mediu + estimativa dos dias que
  faltam, pela mesma conta do ADR-082: irradiação × rendimento da usina);
- a energia enviada à rede (produção × fração enviada dos ciclos recentes);
- o consumo puxado da rede (faturas: mesmo mês do ano anterior, corrigido pela
  tendência recente);
- o saldo de créditos no fim do ciclo e, se faltar crédito, quanto a mais vem
  na conta (modelo de fatura do ADR-078).

``forecast_horizon`` estende a mesma conta para os 12 próximos ciclos (etapa 5
do plano): sem previsão do tempo, só o "normal" de cada período e o consumo
sazonal, levando o saldo de créditos de um ciclo para o outro.

Sempre três cenários (pessimista, provável, otimista), nunca um número só.
Regras: nunca inventar um valor (cada lacuna vira um motivo de
indisponibilidade); nunca misturar produção com injeção; tudo é estimativa.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from statistics import median

from mplacas.data_quality import is_nonnegative_finite
from mplacas.intelligence.expansion import MINIMUM_BILLING_WARNING_KWH
from mplacas.intelligence.investor_metrics import (
    LAST_TRANSITION_YEAR,
    add_months,
    wire_b_share,
)
from mplacas.intelligence.production_estimate import MINIMUM_REFERENCE_DAYS

FORECAST_MODEL_VERSION = "INT_014_FORECAST_V1"
HORIZON_MODEL_VERSION = "INT_014_HORIZON_V1"
# Ciclos do horizonte, contando o da próxima fatura.
HORIZON_CYCLES = 12
# Premissas fixas do horizonte, para a tela mostrar (ADR-104, adendo).
HORIZON_ASSUMPTIONS = (
    "SEASONAL_CLIMATOLOGY_NO_WEATHER_FORECAST",
    "TARIFF_OF_LAST_BILL_NOT_READJUSTED",
    "PANEL_DEGRADATION_NOT_MODELED",
    "CREDIT_EXPIRY_NOT_MODELED",
    "MINIMUM_BILLING_NOT_MODELED",
)
# Faturas confirmadas mínimas: ritmo da leitura, consumo e fração enviada.
MINIMUM_CYCLES = 3
# Ciclos recentes usados no consumo e na fração enviada.
RECENT_CYCLES = 3
# Intervalos entre leituras usados para estimar a data da próxima.
READING_INTERVAL_CYCLES = 6
# Dias consolidados mais recentes usados no rendimento (mesmo do ADR-082).
YIELD_REFERENCE_DAYS = 30
# Janela onde procurar esses dias, para tolerar uma semana sem internet.
YIELD_LOOKBACK_DAYS = 90
# Climatologia: mesmo período (± dias) dos anos anteriores.
CLIMATOLOGY_HALF_WINDOW_DAYS = 7
MINIMUM_CLIMATOLOGY_SAMPLES = 10
# Sem climatologia, a média dos últimos dias observados.
RECENT_WEATHER_DAYS = 30
# Fatura não carregada: depois disso a previsão seria do ciclo errado.
LATE_READING_TOLERANCE_DAYS = 15

_KWH = Decimal("0.001")
_RATIO = Decimal("0.0001")
_BRL = Decimal("0.01")
_FULL_SHARE = Decimal("100")


class DaySource(StrEnum):
    MEASURED = "MEASURED"
    OBSERVED_WEATHER = "OBSERVED_WEATHER"
    FORECAST_WEATHER = "FORECAST_WEATHER"
    CLIMATOLOGY = "CLIMATOLOGY"
    RECENT_WEATHER = "RECENT_WEATHER"


class ConsumptionMethod(StrEnum):
    # Mesmo mês do ano anterior × (últimos 3 ciclos ÷ os mesmos 3 um ano antes).
    SEASONAL_WITH_TREND = "SEASONAL_WITH_TREND"
    # Mesmo mês do ano anterior, sem os 3 ciclos de um ano antes para a tendência.
    SEASONAL = "SEASONAL"
    # Sem o mesmo mês do ano anterior: média dos últimos 3 ciclos.
    RECENT_AVERAGE = "RECENT_AVERAGE"


@dataclass(frozen=True, slots=True)
class PastCycle:
    reference_month: str
    cycle_start: date
    cycle_end: date
    imported_kwh: Decimal
    # Registro do medidor (ADR-078). ``None`` quando a fatura não traz.
    meter_export_kwh: Decimal | None
    # Produção do ciclo só quando inteiramente medida (sem dia estimado,
    # sem piso do medidor, sem aparelho parcial). ``None`` nos outros casos.
    production_kwh: Decimal | None
    # Parcela da geração que fica nesta unidade (rateio, ADR-089).
    generation_share_percent: Decimal | None = None

    @property
    def days(self) -> int:
        # Como na fatura: os dois extremos inclusive (billing/models.py).
        return (self.cycle_end - self.cycle_start).days + 1


@dataclass(frozen=True, slots=True)
class BillingContext:
    """Da última fatura confirmada."""

    reference_month: str
    credit_balance_kwh: Decimal
    credits_expiring_30d_kwh: Decimal | None
    # Tarifa cheia com tributos do ciclo (a mesma da conta "sem a usina").
    savings_tariff_brl_kwh: Decimal | None
    wire_b_tariff_brl_kwh: Decimal | None
    public_lighting_brl: Decimal
    # Só 100 % confirmado na última fatura permite somar a injeção ao saldo.
    generation_share_percent: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ForecastInputs:
    today: date
    cycles: tuple[PastCycle, ...]
    billing: BillingContext | None
    # kWh por dia com leitura utilizável (dias parciais estimados como no ciclo).
    measured_production: dict[date, Decimal]
    # kWh por dia inteiramente consolidado: só para o rendimento.
    consolidated_production: dict[date, Decimal]
    # kWh/m² observados (arquivo histórico gravado no banco).
    observed_irradiation: dict[date, Decimal]
    # kWh/m² da previsão do tempo (inclui alguns dias para trás).
    forecast_irradiation: dict[date, Decimal]
    forecast_unavailable_reason: str | None = None


@dataclass(frozen=True, slots=True)
class Scenario:
    production_kwh: Decimal
    injected_kwh: Decimal
    grid_consumption_kwh: Decimal
    compensated_kwh: Decimal
    credit_balance_end_kwh: Decimal
    shortfall_kwh: Decimal
    bill_estimate_brl: Decimal | None


class ExportMethod(StrEnum):
    # Fração enviada do mesmo mês do ano anterior (ciclo inteiramente medido).
    SAME_MONTH_LAST_YEAR = "SAME_MONTH_LAST_YEAR"
    # Sem esse ciclo: a dos últimos 3 ciclos medidos.
    RECENT_CYCLES = "RECENT_CYCLES"


@dataclass(frozen=True, slots=True)
class HorizonCycle:
    reference_month: str
    cycle_start: date
    expected_reading_date: date
    cycle_days: int
    # O primeiro ciclo é a própria próxima fatura (com medição e previsão do tempo).
    is_next_bill: bool
    consumption_method: str
    export_fraction: Decimal
    export_method: str
    pessimistic: Scenario
    likely: Scenario
    optimistic: Scenario


@dataclass(frozen=True, slots=True)
class HorizonTotals:
    """Soma dos 12 ciclos de um cenário e o caminho do saldo de créditos."""

    production_kwh: Decimal
    injected_kwh: Decimal
    grid_consumption_kwh: Decimal
    shortfall_kwh: Decimal
    # ``None`` se algum ciclo ficou sem valor em reais.
    bill_estimate_brl: Decimal | None
    credit_balance_end_kwh: Decimal
    lowest_credit_balance_kwh: Decimal
    lowest_credit_balance_month: str
    # Primeiro ciclo em que falta crédito (``None``: o saldo cobre os 12).
    first_shortfall_month: str | None


@dataclass(frozen=True, slots=True)
class HorizonForecast:
    model_version: str
    available: bool
    unavailable_reasons: tuple[str, ...]
    cycles: tuple[HorizonCycle, ...] = ()
    pessimistic: HorizonTotals | None = None
    likely: HorizonTotals | None = None
    optimistic: HorizonTotals | None = None
    assumptions: tuple[str, ...] = HORIZON_ASSUMPTIONS
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NextBillForecast:
    model_version: str
    available: bool
    unavailable_reasons: tuple[str, ...]
    reference_month: str | None = None
    cycle_start: date | None = None
    expected_reading_date: date | None = None
    cycle_days: int | None = None
    days_by_source: tuple[tuple[str, int], ...] = ()
    yield_kwh_per_kwh_m2: Decimal | None = None
    yield_reference_days: int = 0
    export_fraction: Decimal | None = None
    export_reference_cycles: int = 0
    consumption_method: str | None = None
    grid_daily_kwh: Decimal | None = None
    credit_balance_start_kwh: Decimal | None = None
    bill_estimate_unavailable_reason: str | None = None
    wire_b_tariff_used_brl_kwh: Decimal | None = None
    pessimistic: Scenario | None = None
    likely: Scenario | None = None
    optimistic: Scenario | None = None
    warnings: tuple[str, ...] = ()
    # Os 12 próximos ciclos (etapa 5). ``None`` quando não foi calculado.
    horizon: HorizonForecast | None = None


def _unavailable(*reasons: str) -> NextBillForecast:
    return NextBillForecast(
        model_version=FORECAST_MODEL_VERSION, available=False, unavailable_reasons=reasons
    )


def quantile(values: list[Decimal], fraction: Decimal) -> Decimal:
    """Quantil com interpolação linear (o mesmo do ``numpy`` padrão)."""
    if not values:
        raise ValueError("quantile of an empty list")
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * weight


_P25 = Decimal("0.25")
_P50 = Decimal("0.5")
_P75 = Decimal("0.75")


def expected_cycle_end(cycles: tuple[PastCycle, ...]) -> date:
    """Último dia do próximo ciclo: fim do último + mediana dos intervalos recentes.

    Não é o dia da leitura: a fatura fecha o ciclo na véspera dela
    (``billing/parser.py``). A leitura é ``reading_date_for`` deste dia.
    """
    ends = [cycle.cycle_end for cycle in cycles[-(READING_INTERVAL_CYCLES + 1) :]]
    intervals = [(b - a).days for a, b in zip(ends, ends[1:], strict=False) if (b - a).days > 0]
    if intervals:
        interval = int(Decimal(median(intervals)).to_integral_value(rounding=ROUND_HALF_UP))
    else:
        interval = cycles[-1].days
    return cycles[-1].cycle_end + timedelta(days=interval)


def reading_date_for(cycle_end: date) -> date:
    """Dia em que o medidor é lido: o seguinte ao último dia do ciclo."""
    return cycle_end + timedelta(days=1)


def yield_ratios(
    consolidated: dict[date, Decimal], irradiation: dict[date, Decimal], *, today: date
) -> list[Decimal]:
    """kWh/(kWh/m²) dos dias consolidados mais recentes, antes de hoje."""
    start = today - timedelta(days=YIELD_LOOKBACK_DAYS)
    days = sorted(
        (
            day
            for day, energy in consolidated.items()
            if start <= day < today
            and is_nonnegative_finite(energy)
            and energy > 0
            and is_nonnegative_finite(irradiation.get(day))
            and irradiation[day] > 0
        ),
        reverse=True,
    )[:YIELD_REFERENCE_DAYS]
    return [consolidated[day] / irradiation[day] for day in days]


def climatology(
    observed: dict[date, Decimal], day: date
) -> tuple[Decimal, Decimal, Decimal] | None:
    """P25, mediana e P75 da irradiação do mesmo período nos anos anteriores."""
    samples: list[Decimal] = []
    for years_back in range(1, 6):
        try:
            anchor = day.replace(year=day.year - years_back)
        except ValueError:  # 29/02
            anchor = day.replace(year=day.year - years_back, day=28)
        for offset in range(-CLIMATOLOGY_HALF_WINDOW_DAYS, CLIMATOLOGY_HALF_WINDOW_DAYS + 1):
            value = observed.get(anchor + timedelta(days=offset))
            if value is not None and is_nonnegative_finite(value):
                samples.append(value)
    if len(samples) < MINIMUM_CLIMATOLOGY_SAMPLES:
        return None
    return quantile(samples, _P25), quantile(samples, _P50), quantile(samples, _P75)


def _daily_rate(cycle: PastCycle) -> Decimal:
    return cycle.imported_kwh / Decimal(cycle.days)


def _pooled_rate(cycles: list[PastCycle]) -> Decimal:
    return sum((c.imported_kwh for c in cycles), Decimal("0")) / Decimal(
        sum(c.days for c in cycles)
    )


def grid_consumption_rates(
    cycles: tuple[PastCycle, ...], *, target_month: str
) -> tuple[ConsumptionMethod, Decimal, Decimal, Decimal]:
    """Método e kWh/dia puxados da rede: (método, baixo, provável, alto)."""
    by_month = {cycle.reference_month: cycle for cycle in cycles}
    recent = list(cycles[-RECENT_CYCLES:])
    recent_rate = _pooled_rate(recent)
    candidates = [recent_rate, _daily_rate(cycles[-1])]
    year_ago = by_month.get(add_months(target_month, -12))
    if year_ago is None:
        method = ConsumptionMethod.RECENT_AVERAGE
        likely = recent_rate
    else:
        counterparts = [by_month.get(add_months(c.reference_month, -12)) for c in recent]
        if all(item is not None for item in counterparts):
            past = [item for item in counterparts if item is not None]
            past_rate = _pooled_rate(past)
            factor = recent_rate / past_rate if past_rate > 0 else Decimal("1")
            method = ConsumptionMethod.SEASONAL_WITH_TREND
            likely = _daily_rate(year_ago) * factor
            candidates.append(_daily_rate(year_ago))
        else:
            method = ConsumptionMethod.SEASONAL
            likely = _daily_rate(year_ago)
        candidates.append(likely)
    return method, min(candidates), likely, max(candidates)


def export_fraction(cycles: tuple[PastCycle, ...]) -> tuple[Decimal | None, int]:
    """Fração da produção que saiu para a rede nos ciclos recentes medidos."""
    usable = [
        cycle
        for cycle in cycles
        if cycle.meter_export_kwh is not None
        and cycle.production_kwh is not None
        and cycle.production_kwh > 0
    ][-RECENT_CYCLES:]
    if not usable:
        return None, 0
    exported = sum(
        (c.meter_export_kwh for c in usable if c.meter_export_kwh is not None), Decimal(0)
    )
    produced = sum((c.production_kwh for c in usable if c.production_kwh is not None), Decimal(0))
    fraction = min(Decimal("1"), exported / produced)
    return fraction.quantize(_RATIO, rounding=ROUND_HALF_UP), len(usable)


def _wire_b_for(
    billing: BillingContext, cycle_end: date
) -> tuple[Decimal | None, str | None, bool]:
    """Fio B a usar no ciclo previsto: (valor, motivo de indisponibilidade, ajustado)."""
    wire_b = billing.wire_b_tariff_brl_kwh
    if wire_b is None:
        return None, "WIRE_B_MISSING", False
    bill_year = int(billing.reference_month[:4])
    target_year = cycle_end.year
    if wire_b == 0 or target_year == bill_year:
        return wire_b, None, False
    bill_share = wire_b_share(bill_year)
    if bill_share <= 0 or target_year > LAST_TRANSITION_YEAR:
        # Sem regra para a parcela (art. 17, 2029+) ou regime sem transição.
        return None, "WIRE_B_TRANSITION_UNKNOWN", False
    return wire_b / bill_share * wire_b_share(target_year), None, True


def _scenario(
    *,
    production: Decimal,
    fraction: Decimal,
    grid: Decimal,
    balance: Decimal,
    tariff: Decimal | None,
    wire_b: Decimal | None,
    lighting: Decimal,
) -> Scenario:
    injected = production * fraction
    available = balance + injected
    compensated = min(grid, available)
    shortfall = grid - compensated
    end = available - compensated
    bill: Decimal | None = None
    if tariff is not None and wire_b is not None:
        # Mesmo modelo de fatura do ADR-078 (energy_engine): não compensada à
        # tarifa cheia, Fio B sobre a compensada, mais iluminação. Sem
        # bandeira, sem créditos não solares, sem custo de disponibilidade.
        bill = (shortfall * tariff + compensated * wire_b + lighting).quantize(
            _BRL, rounding=ROUND_HALF_UP
        )
    return Scenario(
        production_kwh=production.quantize(_KWH, rounding=ROUND_HALF_UP),
        injected_kwh=injected.quantize(_KWH, rounding=ROUND_HALF_UP),
        grid_consumption_kwh=grid.quantize(_KWH, rounding=ROUND_HALF_UP),
        compensated_kwh=compensated.quantize(_KWH, rounding=ROUND_HALF_UP),
        credit_balance_end_kwh=end.quantize(_KWH, rounding=ROUND_HALF_UP),
        shortfall_kwh=shortfall.quantize(_KWH, rounding=ROUND_HALF_UP),
        bill_estimate_brl=bill,
    )


def forecast_next_bill(inputs: ForecastInputs) -> NextBillForecast:
    cycles = tuple(sorted(inputs.cycles, key=lambda c: c.cycle_end))
    if len(cycles) < MINIMUM_CYCLES or inputs.billing is None:
        return _unavailable("INSUFFICIENT_BILLS")
    shares = [cycle.generation_share_percent for cycle in cycles[-RECENT_CYCLES:]]
    if inputs.billing.generation_share_percent != _FULL_SHARE or any(
        share is not None and share != _FULL_SHARE for share in shares
    ):
        # Rateio ou autoconsumo remoto: parte da injeção vira crédito de outras
        # unidades, e o saldo desta não fecharia (mesma regra do ADR-089).
        return _unavailable("SHARE_NOT_CONFIRMED")
    last = cycles[-1]
    start = last.cycle_end + timedelta(days=1)
    cycle_end = expected_cycle_end(cycles)
    reading = reading_date_for(cycle_end)
    today = inputs.today
    warnings: list[str] = []
    if today > reading + timedelta(days=LATE_READING_TOLERANCE_DAYS):
        return _unavailable("LATEST_BILL_MISSING")
    if today > reading:
        warnings.append("EXPECTED_READING_PASSED")
    if today < start:
        return _unavailable("CYCLE_NOT_STARTED")

    ratios = yield_ratios(inputs.consolidated_production, inputs.observed_irradiation, today=today)
    reasons: list[str] = []
    if len(ratios) < MINIMUM_REFERENCE_DAYS:
        reasons.append("INSUFFICIENT_YIELD_REFERENCE")
    fraction, fraction_cycles = export_fraction(cycles)
    if fraction is None:
        reasons.append("NO_EXPORT_REFERENCE")

    recent_observed = [
        inputs.observed_irradiation[d]
        for d in sorted(inputs.observed_irradiation, reverse=True)
        if d < today
    ][:RECENT_WEATHER_DAYS]

    # Produção por dia em três cenários.
    counts: dict[DaySource, int] = {source: 0 for source in DaySource}
    low = likely = high = Decimal("0")
    cycle_days = (cycle_end - start).days + 1
    unknown_days = 0
    if not reasons:
        y_low, y_mid, y_high = (quantile(ratios, q) for q in (_P25, _P50, _P75))
        for offset in range(cycle_days):
            day = start + timedelta(days=offset)
            measured = inputs.measured_production.get(day)
            if day < today and measured is not None and is_nonnegative_finite(measured):
                counts[DaySource.MEASURED] += 1
                low += measured
                likely += measured
                high += measured
                continue
            sun: Decimal | None = None
            if day < today and day in inputs.observed_irradiation:
                sun, source = inputs.observed_irradiation[day], DaySource.OBSERVED_WEATHER
            elif day in inputs.forecast_irradiation:
                sun, source = inputs.forecast_irradiation[day], DaySource.FORECAST_WEATHER
            if sun is not None:
                counts[source] += 1
                low += sun * y_low
                likely += sun * y_mid
                high += sun * y_high
                continue
            normal = climatology(inputs.observed_irradiation, day)
            if normal is not None:
                counts[DaySource.CLIMATOLOGY] += 1
                low += normal[0] * y_low
                likely += normal[1] * y_mid
                high += normal[2] * y_high
                continue
            if len(recent_observed) >= MINIMUM_REFERENCE_DAYS:
                counts[DaySource.RECENT_WEATHER] += 1
                q_low, q_mid, q_high = (quantile(recent_observed, q) for q in (_P25, _P50, _P75))
                low += q_low * y_low
                likely += q_mid * y_mid
                high += q_high * y_high
                continue
            unknown_days += 1
        if unknown_days:
            reasons.append("WEATHER_UNKNOWN_DAYS")
    if reasons:
        return _unavailable(*reasons)
    assert fraction is not None

    target_month = add_months(last.reference_month, 1)
    method, rate_low, rate_mid, rate_high = grid_consumption_rates(
        cycles, target_month=target_month
    )
    days = Decimal(cycle_days)
    billing = inputs.billing
    balance = billing.credit_balance_kwh
    tariff = billing.savings_tariff_brl_kwh
    wire_b, wire_b_reason, adjusted = _wire_b_for(billing, cycle_end)
    bill_reason = "TARIFF_MISSING" if tariff is None else wire_b_reason
    if adjusted:
        warnings.append("WIRE_B_SHARE_ADJUSTED")
    if bill_reason is not None:
        tariff = None
    if counts[DaySource.RECENT_WEATHER]:
        warnings.append("CLIMATOLOGY_UNAVAILABLE_RECENT_WEATHER_USED")
    if inputs.forecast_unavailable_reason is not None:
        warnings.append("WEATHER_FORECAST_UNAVAILABLE")
    if method is ConsumptionMethod.RECENT_AVERAGE:
        warnings.append("CONSUMPTION_NOT_SEASONAL")
    if billing.credits_expiring_30d_kwh and billing.credits_expiring_30d_kwh > 0:
        warnings.append("CREDITS_EXPIRING")

    def build(production: Decimal, rate: Decimal) -> Scenario:
        return _scenario(
            production=production,
            fraction=fraction,
            grid=rate * days,
            balance=balance,
            tariff=tariff,
            wire_b=wire_b,
            lighting=billing.public_lighting_brl,
        )

    return NextBillForecast(
        model_version=FORECAST_MODEL_VERSION,
        available=True,
        unavailable_reasons=(),
        reference_month=target_month,
        cycle_start=start,
        expected_reading_date=reading,
        cycle_days=cycle_days,
        days_by_source=tuple((source.value, counts[source]) for source in DaySource),
        yield_kwh_per_kwh_m2=quantile(ratios, _P50).quantize(_RATIO, rounding=ROUND_HALF_UP),
        yield_reference_days=len(ratios),
        export_fraction=fraction,
        export_reference_cycles=fraction_cycles,
        consumption_method=method.value,
        grid_daily_kwh=rate_mid.quantize(_KWH, rounding=ROUND_HALF_UP),
        credit_balance_start_kwh=balance,
        bill_estimate_unavailable_reason=bill_reason,
        wire_b_tariff_used_brl_kwh=(
            None if wire_b is None or bill_reason else wire_b.quantize(Decimal("0.000001"))
        ),
        # Pessimista: pouco sol e consumo alto. Otimista: o contrário.
        pessimistic=build(low, rate_high),
        likely=build(likely, rate_mid),
        optimistic=build(high, rate_low),
        warnings=tuple(warnings),
    )


def _horizon_unavailable(*reasons: str) -> HorizonForecast:
    return HorizonForecast(
        model_version=HORIZON_MODEL_VERSION, available=False, unavailable_reasons=reasons
    )


def export_fraction_by_month(cycles: tuple[PastCycle, ...]) -> dict[str, Decimal]:
    """Fração enviada de cada ciclo inteiramente medido, pelo mês de referência."""
    result: dict[str, Decimal] = {}
    for cycle in cycles:
        if (
            cycle.meter_export_kwh is None
            or cycle.production_kwh is None
            or cycle.production_kwh <= 0
        ):
            continue
        fraction = min(Decimal("1"), cycle.meter_export_kwh / cycle.production_kwh)
        result[cycle.reference_month] = fraction.quantize(_RATIO, rounding=ROUND_HALF_UP)
    return result


def _totals(cycles: list[HorizonCycle], pick: str) -> HorizonTotals:
    scenarios: list[tuple[str, Scenario]] = [
        (cycle.reference_month, getattr(cycle, pick)) for cycle in cycles
    ]
    zero = Decimal("0")
    bills = [scenario.bill_estimate_brl for _, scenario in scenarios]
    lowest_month, lowest = min(
        ((month, s.credit_balance_end_kwh) for month, s in scenarios), key=lambda item: item[1]
    )
    shortfall_month = next((month for month, s in scenarios if s.shortfall_kwh > 0), None)
    return HorizonTotals(
        production_kwh=sum((s.production_kwh for _, s in scenarios), zero),
        injected_kwh=sum((s.injected_kwh for _, s in scenarios), zero),
        grid_consumption_kwh=sum((s.grid_consumption_kwh for _, s in scenarios), zero),
        shortfall_kwh=sum((s.shortfall_kwh for _, s in scenarios), zero),
        bill_estimate_brl=(
            None
            if any(bill is None for bill in bills)
            else sum((bill for bill in bills if bill is not None), zero)
        ),
        credit_balance_end_kwh=scenarios[-1][1].credit_balance_end_kwh,
        lowest_credit_balance_kwh=lowest,
        lowest_credit_balance_month=lowest_month,
        first_shortfall_month=shortfall_month,
    )


def forecast_horizon(
    inputs: ForecastInputs,
    next_bill: NextBillForecast,
    *,
    cycles: tuple[PastCycle, ...] | None = None,
) -> HorizonForecast:
    """Os 12 próximos ciclos: a próxima fatura e mais 11 pelo normal do período.

    Depois da próxima fatura não há previsão do tempo: cada dia usa o "normal"
    do mesmo período (P25/mediana/P75 da irradiação dos anos anteriores) vezes o
    rendimento da usina, como no passo 4 da próxima fatura. Consumo da rede pela
    mesma regra sazonal; fração enviada do mesmo mês do ano anterior quando esse
    ciclo foi inteiramente medido. O saldo de cada cenário passa de um ciclo
    para o seguinte. ``cycles`` permite dar à conta sazonal mais ciclos medidos
    do que a próxima fatura usa; sem ele, valem os de ``inputs``.
    """
    if not next_bill.available:
        return _horizon_unavailable("NEXT_BILL_UNAVAILABLE")
    history = tuple(
        sorted(cycles if cycles is not None else inputs.cycles, key=lambda c: c.cycle_end)
    )
    billing = inputs.billing
    if (
        billing is None
        or not history
        or next_bill.reference_month is None
        or next_bill.cycle_start is None
        or next_bill.expected_reading_date is None
        or next_bill.cycle_days is None
        or next_bill.export_fraction is None
        or next_bill.consumption_method is None
        or next_bill.pessimistic is None
        or next_bill.likely is None
        or next_bill.optimistic is None
    ):
        return _horizon_unavailable("NEXT_BILL_UNAVAILABLE")
    # A leitura cai no dia seguinte ao fim do ciclo, na fatura e na previsão.
    interval = (
        next_bill.expected_reading_date - reading_date_for(history[-1].cycle_end)
    ).days
    if interval <= 0:
        return _horizon_unavailable("NEXT_BILL_UNAVAILABLE")

    ratios = yield_ratios(
        inputs.consolidated_production, inputs.observed_irradiation, today=inputs.today
    )
    if len(ratios) < MINIMUM_REFERENCE_DAYS:
        return _horizon_unavailable("INSUFFICIENT_YIELD_REFERENCE")
    y_low, y_mid, y_high = (quantile(ratios, q) for q in (_P25, _P50, _P75))
    recent_fraction = next_bill.export_fraction
    by_month = export_fraction_by_month(history)
    tariff = billing.savings_tariff_brl_kwh

    result: list[HorizonCycle] = [
        HorizonCycle(
            reference_month=next_bill.reference_month,
            cycle_start=next_bill.cycle_start,
            expected_reading_date=next_bill.expected_reading_date,
            cycle_days=next_bill.cycle_days,
            is_next_bill=True,
            consumption_method=next_bill.consumption_method,
            export_fraction=recent_fraction,
            export_method=ExportMethod.RECENT_CYCLES.value,
            pessimistic=next_bill.pessimistic,
            likely=next_bill.likely,
            optimistic=next_bill.optimistic,
        )
    ]
    warnings: list[str] = []
    reading = next_bill.expected_reading_date
    for step in range(1, HORIZON_CYCLES):
        start = reading
        reading = reading + timedelta(days=interval)
        month = add_months(next_bill.reference_month, step)
        low = likely = high = Decimal("0")
        for offset in range(interval):
            normal = climatology(inputs.observed_irradiation, start + timedelta(days=offset))
            if normal is None:
                return _horizon_unavailable("CLIMATOLOGY_INSUFFICIENT")
            low += normal[0] * y_low
            likely += normal[1] * y_mid
            high += normal[2] * y_high
        method, rate_low, rate_mid, rate_high = grid_consumption_rates(history, target_month=month)
        if method is ConsumptionMethod.RECENT_AVERAGE:
            warnings.append("CONSUMPTION_NOT_SEASONAL")
        year_ago = by_month.get(add_months(month, -12))
        if year_ago is None:
            fraction, export_method = recent_fraction, ExportMethod.RECENT_CYCLES
            warnings.append("EXPORT_FRACTION_NOT_SEASONAL")
        else:
            fraction, export_method = year_ago, ExportMethod.SAME_MONTH_LAST_YEAR
        wire_b, wire_b_reason, adjusted = _wire_b_for(
            billing, reading - timedelta(days=1)
        )
        if adjusted:
            warnings.append("WIRE_B_SHARE_ADJUSTED")
        if tariff is None or wire_b_reason is not None:
            warnings.append("BILL_ESTIMATE_INCOMPLETE")
        cycle_tariff = None if wire_b_reason is not None else tariff
        days = Decimal(interval)
        previous = result[-1]

        def build(
            production: Decimal, rate: Decimal, balance: Decimal, *, f: Decimal = fraction
        ) -> Scenario:
            return _scenario(
                production=production,
                fraction=f,
                grid=rate * days,
                balance=balance,
                tariff=cycle_tariff,
                wire_b=wire_b,
                lighting=billing.public_lighting_brl,
            )

        result.append(
            HorizonCycle(
                reference_month=month,
                cycle_start=start,
                expected_reading_date=reading,
                cycle_days=interval,
                is_next_bill=False,
                consumption_method=method.value,
                export_fraction=fraction,
                export_method=export_method.value,
                pessimistic=build(low, rate_high, previous.pessimistic.credit_balance_end_kwh),
                likely=build(likely, rate_mid, previous.likely.credit_balance_end_kwh),
                optimistic=build(high, rate_low, previous.optimistic.credit_balance_end_kwh),
            )
        )

    if next_bill.bill_estimate_unavailable_reason is not None:
        warnings.append("BILL_ESTIMATE_INCOMPLETE")
    if any(cycle.likely.grid_consumption_kwh < MINIMUM_BILLING_WARNING_KWH for cycle in result):
        warnings.append("MINIMUM_BILLING_MAY_APPLY")
    return HorizonForecast(
        model_version=HORIZON_MODEL_VERSION,
        available=True,
        unavailable_reasons=(),
        cycles=tuple(result),
        pessimistic=_totals(result, "pessimistic"),
        likely=_totals(result, "likely"),
        optimistic=_totals(result, "optimistic"),
        warnings=tuple(dict.fromkeys(warnings)),
    )
