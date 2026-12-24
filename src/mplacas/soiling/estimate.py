"""Quanto a sujeira tira da produção e quando vale limpar (ADR-108).

Função pura, sem I/O. A usina não tem sensor de sujeira; o sinal que existe
é o "dente de serra": a produção vai caindo devagar nos dias secos e sobe de
uma vez quando uma chuva forte (ou uma limpeza) lava as placas.

A conta usa o aproveitamento do sol de cada dia (produção ÷ irradiação, a
mesma razão do diário de manutenção, ADR-107) e faz três coisas:

1. Mede cada limpeza que veio depois de uma seca longa: mediana dos dias secos
   da semana depois ÷ a da semana antes. Dias de chuva ficam fora das duas
   janelas (nublados, puxariam a mediana para baixo).
2. Junta as medidas numa taxa só, em % por dia seco: a reta pela origem que
   melhor passa pelos pontos (dias secos, ganho). Uma medida sozinha é fraca (a semana muda até
   ``NORMAL_WEEKLY_VARIATION_PERCENT`` sem ninguém mexer na usina); a soma de
   várias secas é o que dá para afirmar.
3. Aplica a taxa aos dias secos desde a última limpeza: perda de hoje,
   quanto já se perdeu nesta seca e quanto uma limpeza agora recupera nos
   próximos ``HORIZON_DAYS`` dias. Esse último valor é o preço máximo que
   vale pagar por uma limpeza.
4. Refaz o passo 3 com a menor e a maior taxa que os pontos sustentam, porque
   poucas medidas ruidosas não dão um valor único: o que se mostra é a faixa.

A queda nos dias secos não é medida direto (o aproveitamento muda com a
estação e com o calor, mais do que a sujeira); por isso a taxa vem só dos
saltos depois das chuvas, que comparam semanas vizinhas.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import NamedTuple

SOILING_MODEL_VERSION = "MPLACAS_SOILING_RAIN_STEP_V2"

#: Chuva do dia (mm) que conta como lavagem das placas.
CLEANING_RAIN_MM = Decimal(5)
#: Chuva do dia (mm) a partir da qual o dia fica fora das janelas de medida.
RAINY_DAY_MM = Decimal(1)
#: Seca mínima (dias desde a limpeza anterior) para uma limpeza ser medida.
MIN_DRY_DAYS_FOR_EVENT = 14
#: Dias antes e depois da limpeza que formam as janelas de medida.
WINDOW_DAYS = 7
MIN_BEFORE_DAYS = 5
MIN_AFTER_DAYS = 4
#: Limpezas medidas necessárias para estimar a taxa.
MIN_EVENTS = 3
#: Abaixo desta seca a chuva ainda está limpando: não há o que estimar.
MIN_DRY_DAYS_FOR_ESTIMATE = 14
#: Dias à frente em que uma limpeza agora é comparada com não limpar.
HORIZON_DAYS = 30
#: Teto da perda estimada (a reta de perda não cresce para sempre).
MAX_LOSS_FRACTION = Decimal("0.30")
#: Dias da produção recente que valem como "produção de agora".
RECENT_PRODUCTION_DAYS = 7
#: Variação comum de uma semana seca para a seguinte, sem limpeza nem chuva
#: (p90 da usina de referência desde 07/2025, ADR-108).
NORMAL_WEEKLY_VARIATION_PERCENT = Decimal(13)

#: Confiança da faixa: em cerca de 8 de cada 10 casos ela contém o valor real,
#: se os desvios dos pontos em torno da reta forem ao acaso.
RANGE_CONFIDENCE_PERCENT = 80
#: t de Student bilateral de 80% por graus de liberdade (medidas − 1). Acima de
#: 10 vale o último, um pouco mais largo que o exato.
_T_80 = {
    2: Decimal("1.886"),
    3: Decimal("1.638"),
    4: Decimal("1.533"),
    5: Decimal("1.476"),
    6: Decimal("1.440"),
    7: Decimal("1.415"),
    8: Decimal("1.397"),
    9: Decimal("1.383"),
    10: Decimal("1.372"),
}

KIND_RAIN = "RAIN"
KIND_MANUAL = "MANUAL"

STATUS_NOT_ENOUGH_HISTORY = "NOT_ENOUGH_HISTORY"
STATUS_NOT_DETECTED = "NOT_DETECTED"
STATUS_RAIN_CLEANING = "RAIN_CLEANING"
STATUS_NO_CLEANING_FOUND = "NO_CLEANING_FOUND"
STATUS_RAIN_UNKNOWN = "RAIN_UNKNOWN"
STATUS_ESTIMATED = "ESTIMATED"

_PERCENT_STEP = Decimal("0.1")
_RATE_STEP = Decimal("0.001")
_KWH_STEP = Decimal("0.01")
_BRL_STEP = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class Cleaning:
    day: date
    kind: str
    #: Dias desde a limpeza anterior (``None`` na primeira da série).
    dry_days_before: int | None
    #: Ganho medido em %, quando a seca e os dias das janelas permitem.
    gain_percent: Decimal | None = None


@dataclass(frozen=True, slots=True)
class SoilingFigures:
    """Os números da sujeira para uma taxa: uma das pontas da faixa."""

    loss_percent: Decimal
    lost_kwh_per_day: Decimal | None = None
    lost_brl_per_day: Decimal | None = None
    lost_since_cleaning_kwh: Decimal | None = None
    lost_since_cleaning_brl: Decimal | None = None
    cleaning_value_kwh: Decimal | None = None
    cleaning_value_brl: Decimal | None = None


@dataclass(frozen=True, slots=True)
class SoilingStatus:
    status: str
    last_cleaning: Cleaning | None
    dry_days: int | None
    #: Limpezas depois de seca longa que entraram na taxa (mais recente primeiro).
    events: tuple[Cleaning, ...]
    #: Perda média por dia seco, em %.
    rate_percent_per_day: Decimal | None = None
    loss_percent: Decimal | None = None
    lost_kwh_per_day: Decimal | None = None
    lost_brl_per_day: Decimal | None = None
    #: Quanto a sujeira já tirou desde a última limpeza.
    lost_since_cleaning_kwh: Decimal | None = None
    lost_since_cleaning_brl: Decimal | None = None
    #: Quanto uma limpeza hoje recupera em ``HORIZON_DAYS`` dias.
    cleaning_value_kwh: Decimal | None = None
    cleaning_value_brl: Decimal | None = None
    tariff_brl_kwh: Decimal | None = None
    #: Pontas da faixa de ``RANGE_CONFIDENCE_PERCENT`` (só quando estimado).
    low: SoilingFigures | None = None
    high: SoilingFigures | None = None


def find_cleanings(
    *,
    rain_mm: Mapping[date, Decimal],
    manual_cleanings: Iterable[date],
    last_day: date,
) -> list[Cleaning]:
    """Chuvas fortes e limpezas registradas até ``last_day``, em ordem.

    A seca antes de cada uma conta a partir da limpeza anterior. A primeira
    da série não tem seca conhecida: antes dela pode ter havido chuva fora
    do período lido.
    """
    days: dict[date, str] = {}
    for day, amount in rain_mm.items():
        if day <= last_day and amount >= CLEANING_RAIN_MM:
            days[day] = KIND_RAIN
    for day in manual_cleanings:
        if day <= last_day:
            days[day] = KIND_MANUAL  # registrada pelo dono vence a chuva do mesmo dia
    cleanings: list[Cleaning] = []
    previous: date | None = None
    for day in sorted(days):
        dry = (day - previous).days if previous is not None else None
        cleanings.append(Cleaning(day=day, kind=days[day], dry_days_before=dry))
        previous = day
    return cleanings


def _dry_values(
    day_yields: Mapping[date, Decimal],
    rain_mm: Mapping[date, Decimal],
    days: Iterable[date],
    limit: int,
) -> list[Decimal]:
    values: list[Decimal] = []
    for day in days:
        if len(values) == limit:
            break
        value = day_yields.get(day)
        if value is None or value <= 0:
            continue
        rain = rain_mm.get(day)
        if rain is None or rain >= RAINY_DAY_MM:
            continue  # chuva desconhecida não prova que o dia foi seco
        values.append(value)
    return values


def measure_gain(
    cleaning: Cleaning,
    *,
    day_yields: Mapping[date, Decimal],
    rain_mm: Mapping[date, Decimal],
    last_complete_day: date,
) -> Decimal | None:
    """Ganho (%) da semana seca depois sobre a semana seca antes."""
    before = _dry_values(
        day_yields,
        rain_mm,
        (cleaning.day - timedelta(days=offset) for offset in range(1, WINDOW_DAYS + 1)),
        WINDOW_DAYS,
    )
    after = _dry_values(
        day_yields,
        rain_mm,
        (
            day
            for offset in range(1, WINDOW_DAYS + 1)
            if (day := cleaning.day + timedelta(days=offset)) <= last_complete_day
        ),
        WINDOW_DAYS,
    )
    if len(before) < MIN_BEFORE_DAYS or len(after) < MIN_AFTER_DAYS:
        return None
    before_median = Decimal(median(before))
    if before_median <= 0:
        return None
    return (Decimal(median(after)) / before_median - 1) * 100


def _loss_percent_from_gain(gain_percent: Decimal) -> Decimal:
    """Ganho depois da lavagem → perda que havia antes, em % da produção limpa.

    Se a produção subiu 10% (de 100 para 110), a sujeira tirava 10 de 110:
    9,1% da produção limpa. A taxa e a perda estimada usam essa base.
    """
    return gain_percent / (100 + gain_percent) * 100


def _soiling_days_compared(cleaning: Cleaning) -> int:
    """Dias de sujeira que separam as duas janelas comparadas.

    A mediana da semana antes cai uns 4 dias antes da lavagem (sujeira de
    seca − 4 dias) e a da semana depois uns 4 dias depois (4 dias de sujeira
    nova): o ganho medido corresponde a seca − 8 dias, não à seca inteira.
    """
    dry = cleaning.dry_days_before or 0
    return max(dry - (WINDOW_DAYS + 1), 1)


def _rain_known(rain_mm: Mapping[date, Decimal], after: date, until: date) -> bool:
    """Há chuva medida em todos os dias depois de ``after`` até ``until``."""
    day = after + timedelta(days=1)
    while day <= until:
        if day not in rain_mm:
            return False
        day += timedelta(days=1)
    return True


def _loss_fraction(rate_per_day: Decimal, dry_days: int) -> Decimal:
    return min(max(rate_per_day * dry_days, Decimal(0)), MAX_LOSS_FRACTION)


def _money(kwh: Decimal, tariff: Decimal | None) -> Decimal | None:
    if tariff is None:
        return None
    return (kwh * tariff).quantize(_BRL_STEP, rounding=ROUND_HALF_UP)


def _rate_margin(
    gains: list[Decimal], measured: list[Cleaning], rate: Decimal, sum_squares: Decimal
) -> Decimal:
    """Meia largura da faixa da taxa: t × erro padrão da reta pela origem."""
    freedom = len(gains) - 1
    residuals = sum(
        (
            (_loss_percent_from_gain(gain) - rate * _soiling_days_compared(item)) ** 2
            for gain, item in zip(gains, measured, strict=True)
        ),
        Decimal(0),
    )
    return _T_80[min(freedom, max(_T_80))] * (residuals / freedom / sum_squares).sqrt()


class _RawFigures(NamedTuple):
    """Perda (fração) e kWh ainda sem arredondar."""

    loss: Decimal
    per_day: Decimal | None
    since_cleaning: Decimal | None
    cleaning_value: Decimal | None


def _raw_figures(
    rate: Decimal,
    *,
    cleaned_on: date,
    dry_days: int,
    daily_production_kwh: Mapping[date, Decimal],
    last_complete_day: date,
) -> _RawFigures:
    """Passo 3 da conta para uma taxa (fração por dia seco)."""
    loss = _loss_fraction(rate, dry_days)

    lost_since: Decimal | None = Decimal(0)
    day = cleaned_on + timedelta(days=1)
    while day <= last_complete_day and lost_since is not None:
        production = daily_production_kwh.get(day)
        if production is None or production < 0:
            lost_since = None  # falta a produção de algum dia: a soma sairia menor
            break
        day_loss = _loss_fraction(rate, (day - cleaned_on).days)
        lost_since += production * day_loss / (1 - day_loss)
        day += timedelta(days=1)

    recent = [
        daily_production_kwh[day]
        for offset in range(RECENT_PRODUCTION_DAYS)
        if (day := last_complete_day - timedelta(days=offset)) in daily_production_kwh
        and daily_production_kwh[day] >= 0
    ]
    if not recent:
        return _RawFigures(loss, None, lost_since, None)
    clean_production = Decimal(median(recent)) / (1 - loss)
    value = clean_production * sum(
        (
            _loss_fraction(rate, dry_days + ahead) - _loss_fraction(rate, ahead)
            for ahead in range(1, HORIZON_DAYS + 1)
        ),
        Decimal(0),
    )
    return _RawFigures(loss, clean_production * loss, lost_since, value)


def _end(pick: Callable[[list[Decimal]], Decimal], *options: _RawFigures) -> _RawFigures:
    """Uma ponta da faixa, número a número. Todas as opções têm os mesmos vazios."""

    def choose(values: list[Decimal | None]) -> Decimal | None:
        known = [value for value in values if value is not None]
        return pick(known) if known else None

    return _RawFigures(
        loss=pick([option.loss for option in options]),
        per_day=choose([option.per_day for option in options]),
        since_cleaning=choose([option.since_cleaning for option in options]),
        cleaning_value=choose([option.cleaning_value for option in options]),
    )


def _figures(raw: _RawFigures, tariff: Decimal | None) -> SoilingFigures:
    def kwh(value: Decimal | None) -> Decimal | None:
        return value.quantize(_KWH_STEP, rounding=ROUND_HALF_UP) if value is not None else None

    def brl(value: Decimal | None) -> Decimal | None:
        return _money(value, tariff) if value is not None else None

    return SoilingFigures(
        loss_percent=(raw.loss * 100).quantize(_PERCENT_STEP, rounding=ROUND_HALF_UP),
        lost_kwh_per_day=kwh(raw.per_day),
        lost_brl_per_day=brl(raw.per_day),
        lost_since_cleaning_kwh=kwh(raw.since_cleaning),
        lost_since_cleaning_brl=brl(raw.since_cleaning),
        cleaning_value_kwh=kwh(raw.cleaning_value),
        cleaning_value_brl=brl(raw.cleaning_value),
    )


def estimate_soiling(
    *,
    day_yields: Mapping[date, Decimal],
    daily_production_kwh: Mapping[date, Decimal],
    rain_mm: Mapping[date, Decimal],
    manual_cleanings: Iterable[date],
    last_complete_day: date,
    tariff_brl_kwh: Decimal | None,
    cleanings_until: date | None = None,
    capacity_change_days: Iterable[date] = (),
) -> SoilingStatus:
    """Perda por sujeira hoje e o valor de uma limpeza agora.

    ``day_yields`` traz só os dias completos (todos os inversores e sol
    medido). ``daily_production_kwh`` é a produção da usina nos mesmos dias.
    ``tariff_brl_kwh`` é o valor de 1 kWh na conta (a tarifa da economia);
    sem ela, só saem os kWh. ``daily_production_kwh`` pode ter dias sem sol
    medido; se faltar algum dia desde a última lavagem, a perda acumulada
    fica de fora. ``capacity_change_days`` são os dias em que entrou ou saiu
    inversor ou mudou a potência DC: uma lavagem perto deles não é medida,
    porque o degrau seria da potência nova. ``cleanings_until`` (hoje) deixa entrar uma
    limpeza registrada depois do último dia completo: quem acabou de limpar
    não deve ouvir que precisa limpar.
    """
    changes = sorted(set(capacity_change_days))
    manual_until = max(last_complete_day, cleanings_until or last_complete_day)
    cleanings = find_cleanings(
        rain_mm={day: amount for day, amount in rain_mm.items() if day <= last_complete_day},
        manual_cleanings=manual_cleanings,
        last_day=manual_until,
    )
    measured: list[Cleaning] = []
    raw_gains: list[Decimal] = []
    for cleaning in cleanings:
        if cleaning.dry_days_before is None or cleaning.dry_days_before < MIN_DRY_DAYS_FOR_EVENT:
            continue
        previous_day = cleaning.day - timedelta(days=cleaning.dry_days_before)
        if not _rain_known(rain_mm, previous_day, cleaning.day - timedelta(days=1)):
            continue  # sem chuva medida em algum dia, a seca não está provada
        if any(
            cleaning.day - timedelta(days=WINDOW_DAYS)
            <= change
            <= cleaning.day + timedelta(days=WINDOW_DAYS)
            for change in changes
        ):
            continue  # a usina mudou de tamanho entre as duas semanas
        gain = measure_gain(
            cleaning,
            day_yields=day_yields,
            rain_mm=rain_mm,
            last_complete_day=last_complete_day,
        )
        if gain is None:
            continue
        raw_gains.append(gain)
        measured.append(
            Cleaning(
                day=cleaning.day,
                kind=cleaning.kind,
                dry_days_before=cleaning.dry_days_before,
                gain_percent=gain.quantize(_PERCENT_STEP, rounding=ROUND_HALF_UP),
            )
        )
    events = tuple(reversed(measured))
    last_cleaning = cleanings[-1] if cleanings else None
    if measured and last_cleaning is not None and measured[-1].day == last_cleaning.day:
        last_cleaning = measured[-1]  # com o ganho medido
    dry_days = (
        max((last_complete_day - last_cleaning.day).days, 0) if last_cleaning else None
    )

    if len(measured) < MIN_EVENTS:
        return SoilingStatus(
            status=STATUS_NOT_ENOUGH_HISTORY,
            last_cleaning=last_cleaning,
            dry_days=dry_days,
            events=events,
            tariff_brl_kwh=tariff_brl_kwh,
        )
    # Reta pela origem (mínimos quadrados): perda ≈ taxa × dias de sujeira.
    # Pesa mais as secas longas, que são as que importam para decidir a
    # limpeza; uma chuva depois de duas semanas secas, com a semana normal
    # variando até 13%, mal diz alguma coisa sobre a taxa.
    numerator = sum(
        (
            _loss_percent_from_gain(gain) * _soiling_days_compared(item)
            for gain, item in zip(raw_gains, measured, strict=True)
        ),
        Decimal(0),
    )
    denominator = sum(
        (Decimal(_soiling_days_compared(item)) ** 2 for item in measured), Decimal(0)
    )
    rate_percent = numerator / denominator
    rate_rounded = rate_percent.quantize(_RATE_STEP, rounding=ROUND_HALF_UP)
    if rate_percent <= 0:
        return SoilingStatus(
            status=STATUS_NOT_DETECTED,
            last_cleaning=last_cleaning,
            dry_days=dry_days,
            events=events,
            rate_percent_per_day=rate_rounded,
            tariff_brl_kwh=tariff_brl_kwh,
        )
    if last_cleaning is None or dry_days is None:  # pragma: no cover - medidas pedem limpeza
        return SoilingStatus(
            status=STATUS_NO_CLEANING_FOUND,
            last_cleaning=None,
            dry_days=None,
            events=events,
            rate_percent_per_day=rate_rounded,
            tariff_brl_kwh=tariff_brl_kwh,
        )
    if not _rain_known(rain_mm, last_cleaning.day, last_complete_day):
        return SoilingStatus(
            status=STATUS_RAIN_UNKNOWN,
            last_cleaning=last_cleaning,
            dry_days=dry_days,
            events=events,
            rate_percent_per_day=rate_rounded,
            tariff_brl_kwh=tariff_brl_kwh,
        )
    if dry_days < MIN_DRY_DAYS_FOR_ESTIMATE:
        return SoilingStatus(
            status=STATUS_RAIN_CLEANING,
            last_cleaning=last_cleaning,
            dry_days=dry_days,
            events=events,
            rate_percent_per_day=rate_rounded,
            tariff_brl_kwh=tariff_brl_kwh,
        )

    margin = _rate_margin(raw_gains, measured, rate_percent, denominator)
    central, first, second = (
        _raw_figures(
            max(rate, Decimal(0)) / 100,
            cleaned_on=last_cleaning.day,
            dry_days=dry_days,
            daily_production_kwh=daily_production_kwh,
            last_complete_day=last_complete_day,
        )
        for rate in (rate_percent, rate_percent - margin, rate_percent + margin)
    )
    # Com a perda no teto, uma taxa maior dá uma limpeza que vale menos (as
    # placas voltam ao teto mais cedo): cada ponta é a menor e a maior das três.
    low, high = (_end(pick, central, first, second) for pick in (min, max))
    figures = _figures(central, tariff_brl_kwh)
    return SoilingStatus(
        status=STATUS_ESTIMATED,
        last_cleaning=last_cleaning,
        dry_days=dry_days,
        events=events,
        rate_percent_per_day=rate_rounded,
        loss_percent=figures.loss_percent,
        lost_kwh_per_day=figures.lost_kwh_per_day,
        lost_brl_per_day=figures.lost_brl_per_day,
        lost_since_cleaning_kwh=figures.lost_since_cleaning_kwh,
        lost_since_cleaning_brl=figures.lost_since_cleaning_brl,
        cleaning_value_kwh=figures.cleaning_value_kwh,
        cleaning_value_brl=figures.cleaning_value_brl,
        tariff_brl_kwh=tariff_brl_kwh,
        low=_figures(low, tariff_brl_kwh),
        high=_figures(high, tariff_brl_kwh),
    )
