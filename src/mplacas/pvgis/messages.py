"""Frases da segunda opinião do PVGIS para o Telegram (texto simples, sem HTML)."""

from __future__ import annotations

from decimal import Decimal

from mplacas.messaging.format import format_kwh, format_number, format_percent, month_name
from mplacas.pvgis.client import DEFAULT_SYSTEM_LOSS_PERCENT, PvgisSystem
from mplacas.pvgis.compare import (
    SUMMARY_MONTHS,
    VERDICT_SLIGHTLY_BELOW,
    VERDICT_WITHIN,
    MonthComparison,
    PvgisComparison,
)
from mplacas.pvgis.service import STATUS_SETUP_MISSING

COMMAND_HELP = "/pvgis — segunda opinião: quanto a usina deveria gerar em cada mês"

_DIRECTIONS = (
    "norte",
    "nordeste",
    "leste",
    "sudeste",
    "sul",
    "sudoeste",
    "oeste",
    "noroeste",
)


def direction_label(azimuth_degrees: Decimal) -> str:
    index = int(((azimuth_degrees % 360) + Decimal("22.5")) // 45) % 8
    return _DIRECTIONS[index]


def unavailable_message(status: str) -> str:
    if status == STATUS_SETUP_MISSING:
        return (
            "Para pedir a segunda opinião do PVGIS, falta no cadastro da usina a "
            "localização, a potência, a inclinação ou a orientação das placas."
        )
    return "O PVGIS não respondeu agora. Tente /pvgis de novo mais tarde."


def _month_line(month: MonthComparison) -> str:
    label = f"{month_name(month.month_start.month)[:3]}/{month.month_start.year}"
    partial = (
        f", {month.days_measured} de {month.days_in_month} dias medidos"
        if month.days_measured < month.days_in_month
        else ""
    )
    return (
        f"{label}: {format_number(month.measured_kwh, 0)} / "
        f"{format_kwh(month.expected_kwh, 0)} ({format_percent(month.percent)}{partial})"
    )


def _verdict_sentence(comparison: PvgisComparison) -> str:
    if comparison.verdict == VERDICT_WITHIN:
        return "Está dentro do esperado."
    if comparison.verdict == VERDICT_SLIGHTLY_BELOW:
        return "Está um pouco abaixo do esperado."
    return "Está bem abaixo do esperado, vale mostrar isso à instaladora."


def _source_sentence(comparison: PvgisComparison) -> str:
    estimate = comparison.estimate
    sun = "sol medido por satélite"
    if estimate.radiation_db and estimate.year_min and estimate.year_max:
        sun += f" ({estimate.radiation_db}, {estimate.year_min} a {estimate.year_max})"
    return (
        f"Conta do PVGIS com {format_number(DEFAULT_SYSTEM_LOSS_PERCENT, 0)}% de perdas "
        f"do sistema e {sun}. Um mês de muita nuvem fica abaixo sem defeito nenhum; "
        "o que pesa é ficar abaixo vários meses seguidos."
    )


def comparison_message(
    comparison: PvgisComparison, system: PvgisSystem, *, current_month: int
) -> str:
    lines = [
        "Segunda opinião do PVGIS (Comissão Europeia), pela localização, inclinação de "
        f"{format_number(system.tilt_degrees, 0)}° voltada para "
        f"{direction_label(system.azimuth_degrees)} e sombra do relevo.",
        "",
    ]
    yearly = (
        f"Num ano médio a usina deveria gerar {format_kwh(comparison.estimate.yearly_kwh, 0)}."
    )
    percent = comparison.summary_percent
    if percent is None:
        lines.append(f"{yearly} Ainda não há mês fechado com medição suficiente para comparar.")
    else:
        period = (
            f"Nos últimos {SUMMARY_MONTHS} meses"
            if comparison.summary_months == SUMMARY_MONTHS
            else f"Nos {comparison.summary_months} meses medidos dos últimos {SUMMARY_MONTHS}"
        )
        lines.append(
            f"{yearly} {period} gerou {format_kwh(comparison.summary_measured_kwh, 0)}, "
            f"{format_percent(percent)} do que o PVGIS espera para eles. "
            f"{_verdict_sentence(comparison)}"
        )
    recent = comparison.months[-SUMMARY_MONTHS:]
    if recent:
        lines.append("")
        lines.append("Mês a mês (medido / PVGIS):")
        lines.extend(_month_line(month) for month in recent)
    lines.append("")
    lines.append(
        f"Para {month_name(current_month)} o PVGIS espera "
        f"{format_kwh(comparison.current_month_expected_kwh, 0)} num ano médio."
    )
    lines.append(_source_sentence(comparison))
    return "\n".join(lines)

