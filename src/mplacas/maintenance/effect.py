"""Efeito de uma manutenção na produção: antes e depois, pelo sol (ADR-107).

Função pura, sem I/O. Mede o aproveitamento do sol de cada dia (produção da
usina ÷ irradiação do dia, a mesma razão que o resto do Mplacas chama de
rendimento) e compara a mediana da semana DEPOIS da manutenção com a das duas
semanas ANTES. Dividir pelo sol do dia tira a maior parte do efeito do tempo;
o que sobra de variação natural foi medido nos dados reais da usina (ver o
ADR): em 90% das semanas comuns, sem manutenção nenhuma, a mudança fica
abaixo de ``NORMAL_VARIATION_PERCENT``. Por isso uma mudança menor que esse
limite é dita "dentro da variação normal do tempo", nunca atribuída à
manutenção.

O dia da manutenção não entra em nenhuma das janelas: costuma ser meio dia
de painel sujo e meio dia de painel limpo (ou inversor desligado na visita).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

#: Dias antes da manutenção que formam a referência.
BEFORE_DAYS = 14
#: Dias depois da manutenção que formam a medida. Curto de propósito: o ganho
#: de uma limpeza vai sumindo conforme a sujeira volta.
AFTER_DAYS = 7
#: Mínimo de dias válidos em cada janela para haver resultado.
MIN_BEFORE_DAYS = 7
MIN_AFTER_DAYS = 5
#: Abaixo desta mudança (em %, para mais ou para menos) o tempo explica.
NORMAL_VARIATION_PERCENT = Decimal(15)

#: Ainda faltam dias depois da manutenção.
STATUS_WAITING = "WAITING"
#: Faltam dias válidos (sem leitura, sem sol medido) numa das janelas.
STATUS_NOT_ENOUGH_DATA = "NOT_ENOUGH_DATA"
STATUS_IMPROVED = "IMPROVED"
STATUS_WORSENED = "WORSENED"
STATUS_WITHIN_NORMAL = "WITHIN_NORMAL"

_RATIO_STEP = Decimal("0.001")
_PERCENT_STEP = Decimal("0.1")


@dataclass(frozen=True, slots=True)
class MaintenanceEffect:
    status: str
    before_days_used: int
    after_days_used: int
    #: Mediana de kWh por kWh/m² de sol nas duas semanas antes.
    before_yield: Decimal | None = None
    #: Mediana de kWh por kWh/m² de sol na semana depois.
    after_yield: Decimal | None = None
    #: (depois ÷ antes − 1) × 100, com uma casa.
    change_percent: Decimal | None = None
    #: Último dia da janela depois (o resultado fica completo nele).
    complete_on: date | None = None

    @property
    def measured(self) -> bool:
        return self.change_percent is not None


def assess_maintenance_effect(
    *,
    occurred_on: date,
    day_yields: dict[date, Decimal],
    last_complete_day: date,
) -> MaintenanceEffect:
    """Compara o aproveitamento do sol antes e depois de ``occurred_on``.

    ``day_yields`` traz um valor por dia completo (todos os inversores com
    leitura consolidada e sol medido > 0). ``last_complete_day`` é o último
    dia que já pode ter leitura completa (normalmente ontem): enquanto a
    semana depois não termina, o resultado é ``WAITING``.
    """
    complete_on = occurred_on + timedelta(days=AFTER_DAYS)
    before = [
        day_yields[day]
        for offset in range(1, BEFORE_DAYS + 1)
        if (day := occurred_on - timedelta(days=offset)) in day_yields
    ]
    after = [
        day_yields[day]
        for offset in range(1, AFTER_DAYS + 1)
        if (day := occurred_on + timedelta(days=offset)) in day_yields and day <= last_complete_day
    ]

    if last_complete_day < complete_on:
        return MaintenanceEffect(
            status=STATUS_WAITING,
            before_days_used=len(before),
            after_days_used=len(after),
            complete_on=complete_on,
        )
    if len(before) < MIN_BEFORE_DAYS or len(after) < MIN_AFTER_DAYS:
        return MaintenanceEffect(
            status=STATUS_NOT_ENOUGH_DATA,
            before_days_used=len(before),
            after_days_used=len(after),
            complete_on=complete_on,
        )

    before_yield = Decimal(median(before))
    after_yield = Decimal(median(after))
    if before_yield <= 0:
        return MaintenanceEffect(
            status=STATUS_NOT_ENOUGH_DATA,
            before_days_used=len(before),
            after_days_used=len(after),
            complete_on=complete_on,
        )
    change = ((after_yield / before_yield - 1) * 100).quantize(
        _PERCENT_STEP, rounding=ROUND_HALF_UP
    )
    if change >= NORMAL_VARIATION_PERCENT:
        status = STATUS_IMPROVED
    elif change <= -NORMAL_VARIATION_PERCENT:
        status = STATUS_WORSENED
    else:
        status = STATUS_WITHIN_NORMAL
    return MaintenanceEffect(
        status=status,
        before_days_used=len(before),
        after_days_used=len(after),
        before_yield=before_yield.quantize(_RATIO_STEP, rounding=ROUND_HALF_UP),
        after_yield=after_yield.quantize(_RATIO_STEP, rounding=ROUND_HALF_UP),
        change_percent=change,
        complete_on=complete_on,
    )
