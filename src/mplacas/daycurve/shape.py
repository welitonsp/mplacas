"""Leitura e conferência da curva do dia que a NEPViewer devolve.

A sonda de 15/12/2026 confirmou o formato: ``xAxisData`` com horários
``HH:MM`` (hora local da usina) e ``series[0].data`` com um valor por horário,
a cada ~5 minutos. A unidade não vem na resposta. Por isso a curva só é aceita
depois de conferida contra a produção do dia do mesmo inversor (``daily_energy``):
tenta potência em W, potência em kW, energia acumulada em kWh e em Wh, e fica
com a leitura cuja energia bate com a do dia. Se nenhuma bater, a curva não é
gravada: um gráfico em unidade errada é pior que nenhum.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

#: Faixa aceita para (energia somada pela curva) / (produção do dia). Serve
#: para decidir a unidade, e as leituras candidatas diferem por fator 1000
#: (W × kW, kWh × Wh), então a faixa pode ser larga sem ambiguidade. Larga de
#: propósito: no backfill de 15/11 a 14/12/2026 um dos inversores teve 9 dias
#: com a curva somando 66% a 75% da produção do dia (a curva vem com buracos
#: em dias de comunicação ruim), e recusar esses dias escondia o inversor
#: justamente quando ele mais merece atenção. Quanto a curva cobre da
#: produção do dia vai para o painel (ver ``router.py``).
MIN_RATIO = Decimal("0.5")
MAX_RATIO = Decimal("2")

#: Lacuna acima disto não é ligada por linha reta na soma da usina.
MAX_INTERPOLATION_GAP_MINUTES = 30

#: Passo da grade em que as curvas dos inversores são somadas.
GRID_MINUTES = 5


@dataclass(frozen=True, slots=True)
class RawPoint:
    minute: int
    value: Decimal


@dataclass(frozen=True, slots=True)
class CheckedCurve:
    """Curva aceita: pontos ``(minuto, watts)`` e como a marca a mandou."""

    points: list[tuple[int, int]]
    reported_as: str
    curve_kwh: Decimal


@dataclass(frozen=True, slots=True)
class RejectedCurve:
    """Curva recusada, com o motivo e as razões medidas (sem valores)."""

    reason: str
    ratios: dict[str, str]


def _minute_of_day(label: Any) -> int | None:
    if not isinstance(label, str):
        return None
    text = label.strip().split(" ")[-1]
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed.hour * 60 + parsed.minute
    return None


def parse_raw_curve(data: Any) -> list[RawPoint]:
    """Pares ``(minuto, valor)`` em ordem; horário repetido ou fora de ordem sai.

    Valor vazio, não numérico ou negativo é descartado: não há potência
    negativa num inversor, e um buraco é melhor que um número inventado.
    """
    if not isinstance(data, dict):
        return []
    labels = data.get("xAxisData")
    series = data.get("series")
    if not isinstance(labels, list) or not isinstance(series, list) or not series:
        return []
    first = series[0]
    values = first.get("data") if isinstance(first, dict) else None
    if not isinstance(values, list) or len(values) != len(labels):
        return []
    points: list[RawPoint] = []
    last_minute = -1
    for label, raw in zip(labels, values, strict=True):
        minute = _minute_of_day(label)
        if minute is None or minute <= last_minute:
            continue
        if raw is None or raw == "" or isinstance(raw, bool):
            continue
        try:
            value = Decimal(str(raw))
        except ArithmeticError:
            continue
        if not value.is_finite() or value < 0:
            continue
        points.append(RawPoint(minute, value))
        last_minute = minute
    return points


def _integral_kwh(points: list[tuple[int, Decimal]]) -> Decimal:
    """Energia em kWh de pontos ``(minuto, watts)`` pela regra do trapézio.

    Intervalos sem leitura maiores que ``MAX_INTERPOLATION_GAP_MINUTES`` não
    contam: energia de um buraco seria inventada, não medida. Assim a energia
    da curva (e a cobertura mostrada no painel) fica só no que foi lido.
    """
    total = Decimal(0)
    for (m0, w0), (m1, w1) in zip(points, points[1:], strict=False):
        if m1 - m0 > MAX_INTERPOLATION_GAP_MINUTES:
            continue
        total += (w0 + w1) / 2 * Decimal(m1 - m0) / 60
    return total / 1000


def _from_cumulative(points: list[RawPoint], to_kwh: Decimal) -> list[tuple[int, Decimal]]:
    """Potência média em W de cada intervalo de uma série acumulada."""
    out: list[tuple[int, Decimal]] = []
    for previous, current in zip(points, points[1:], strict=False):
        minutes = current.minute - previous.minute
        delta_kwh = (current.value - previous.value) * to_kwh
        out.append((current.minute, max(Decimal(0), delta_kwh * 1000 * 60 / minutes)))
    return out


def _is_nondecreasing(points: list[RawPoint]) -> bool:
    return all(b.value >= a.value for a, b in zip(points, points[1:], strict=False))


def _ratio(value: Decimal, daily_kwh: Decimal) -> Decimal:
    return (value / daily_kwh).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def check_curve(raw: list[RawPoint], daily_kwh: Decimal | None) -> CheckedCurve | RejectedCurve:
    """Aceita a curva na única leitura de unidade que bate com a produção do dia."""
    if len(raw) < 12:
        return RejectedCurve("too_few_points", {})
    if daily_kwh is None or daily_kwh <= 0:
        return RejectedCurve("no_daily_energy", {})

    candidates: list[tuple[str, list[tuple[int, Decimal]]]] = [
        ("POWER_W", [(p.minute, p.value) for p in raw]),
        ("POWER_KW", [(p.minute, p.value * 1000) for p in raw]),
    ]
    if _is_nondecreasing(raw) and raw[-1].value > raw[0].value:
        candidates.append(("CUMULATIVE_KWH", _from_cumulative(raw, Decimal(1))))
        candidates.append(("CUMULATIVE_WH", _from_cumulative(raw, Decimal("0.001"))))

    ratios: dict[str, str] = {}
    accepted: list[tuple[str, list[tuple[int, Decimal]], Decimal]] = []
    for name, watts in candidates:
        if name.startswith("CUMULATIVE"):
            factor = Decimal(1) if name == "CUMULATIVE_KWH" else Decimal("0.001")
            energy = (raw[-1].value - raw[0].value) * factor
        else:
            energy = _integral_kwh(watts)
        ratio = _ratio(energy, daily_kwh)
        ratios[name] = str(ratio)
        if MIN_RATIO <= ratio <= MAX_RATIO:
            accepted.append((name, watts, energy))
    if len(accepted) != 1:
        return RejectedCurve("unit_ambiguous" if accepted else "energy_mismatch", ratios)
    name, watts, energy = accepted[0]
    return CheckedCurve(
        points=[(minute, int(w.to_integral_value(rounding=ROUND_HALF_UP))) for minute, w in watts],
        reported_as=name,
        curve_kwh=energy.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP),
    )


def _value_at(points: list[tuple[int, int]], minute: int) -> float | None:
    """Potência num minuto por interpolação linear; fora do dia vale 0; buraco grande, None."""
    if not points or minute < points[0][0] or minute > points[-1][0]:
        return 0.0
    for (m0, w0), (m1, w1) in zip(points, points[1:], strict=False):
        if m0 <= minute <= m1:
            if m1 - m0 > MAX_INTERPOLATION_GAP_MINUTES and minute not in (m0, m1):
                return None
            if m1 == m0:
                return float(w0)
            return w0 + (w1 - w0) * (minute - m0) / (m1 - m0)
    return float(points[-1][1]) if minute == points[-1][0] else None


def plant_total(curves: list[list[tuple[int, int]]]) -> list[tuple[int, int | None]]:
    """Soma das curvas numa grade de 5 minutos, do primeiro ao último ponto do dia.

    Cada inversor é interpolado na grade dentro do próprio horário de produção
    (antes do primeiro e depois do último ponto, zero). Um minuto em que algum
    inversor tem lacuna maior que ``MAX_INTERPOLATION_GAP_MINUTES`` fica ``None``.
    """
    valid = [curve for curve in curves if curve]
    if not valid:
        return []
    start = min(curve[0][0] for curve in valid)
    end = max(curve[-1][0] for curve in valid)
    start -= start % GRID_MINUTES
    out: list[tuple[int, int | None]] = []
    minute = start
    while minute <= end:
        total: float | None = 0.0
        for curve in valid:
            value = _value_at(curve, minute)
            if value is None or total is None:
                total = None
                continue
            total += value
        out.append((minute, None if total is None else int(round(total))))
        minute += GRID_MINUTES
    return out


def peak(points: list[tuple[int, int | None]]) -> tuple[int, int] | None:
    """``(minuto, watts)`` do maior valor; empate fica com o primeiro."""
    best: tuple[int, int] | None = None
    for minute, watts in points:
        if watts is not None and (best is None or watts > best[1]):
            best = (minute, watts)
    return best
