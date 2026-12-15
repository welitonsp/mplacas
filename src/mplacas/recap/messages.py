"""Frases do resumo semanal, do mensal e dos recordes (texto simples, sem HTML)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from mplacas.messaging.format import (
    WEEKDAY_NAMES_PT,
    format_date,
    format_kwh,

    format_percent,
    format_short_date,
    month_name,
)
from mplacas.recap.estimate import (
    MonthlyRecap,
    PeriodStats,
    Records,
    WeeklyRecap,
    average_change_percent,
)

WEEK_COMMAND_HELP = "/semana — resumo da última semana fechada, de segunda a domingo"
RECORDS_COMMAND_HELP = "/recordes — melhor dia, melhor semana e melhor mês da usina"

#: Abaixo disso (em pontos percentuais) a média é tratada como igual.
_SAME_THRESHOLD = Decimal("0.5")


def _month_label(value: date) -> str:
    return f"{month_name(value.month)}/{value.year}"


def _since(records: Records) -> str:
    return f"desde {month_name(records.first_day.month)} de {records.first_day.year}"


def _day_label(day: date) -> str:
    return f"{WEEKDAY_NAMES_PT[day.weekday()]}, {format_short_date(day)}"


def _half_measured(stats: PeriodStats) -> bool:
    return stats.days_measured * 2 >= stats.days_in_period


def _change_sentence(current: PeriodStats, other: PeriodStats, of_label: str) -> str | None:
    """``A média por dia ficou 8% acima da semana anterior.`` ou ``None``.

    ``of_label`` já traz a preposição: ``da semana anterior``, ``de outubro/2026``.
    """
    if not (_half_measured(current) and _half_measured(other)):
        return None
    change = average_change_percent(current, other)
    if change is None:
        return None
    if abs(change) < _SAME_THRESHOLD:
        return f"A média por dia ficou igual à {of_label}."
    direction = "acima" if change > 0 else "abaixo"
    return f"A média por dia ficou {format_percent(abs(change))} {direction} {of_label}."


def _best_worst_lines(stats: PeriodStats) -> list[str]:
    if stats.best_day is None or stats.best_kwh is None:
        return []
    lines = [f"Melhor dia: {_day_label(stats.best_day)}, com {format_kwh(stats.best_kwh)}."]
    if (
        stats.worst_day is not None
        and stats.worst_kwh is not None
        and stats.worst_day != stats.best_day
    ):
        lines.append(f"Pior dia: {_day_label(stats.worst_day)}, com {format_kwh(stats.worst_kwh)}.")
    return lines


def _total_line(stats: PeriodStats) -> str:
    average = stats.average_kwh or Decimal(0)
    partial = (
        f", {stats.days_measured} de {stats.days_in_period} dias medidos"
        if not stats.complete
        else ""
    )
    return (
        f"Total: {format_kwh(stats.total_kwh)} "
        f"({format_kwh(average)} por dia{partial})."
    )


def weekly_message(recap: WeeklyRecap) -> str:
    week = recap.week
    lines = [
        f"Resumo da semana de {format_short_date(week.start)} a {format_date(week.end)}",
        "",
        _total_line(week),
    ]
    change = _change_sentence(week, recap.previous_week, "da semana anterior")
    if change:
        lines.append(change)
    lines.extend(_best_worst_lines(week))
    since = _since(recap.records)
    if recap.day_record and week.best_kwh is not None:
        lines.append(
            f"Recorde: {format_kwh(week.best_kwh)} é a maior produção num dia {since}."
        )
    if recap.week_record:
        lines.append(f"Recorde: é a melhor semana {since}.")
    return "\n".join(lines)


def monthly_message(recap: MonthlyRecap) -> str:
    month = recap.month
    lines = [f"Resumo de {_month_label(month.start)}", "", _total_line(month)]
    previous = _change_sentence(
        month, recap.previous_month, f"de {_month_label(recap.previous_month.start)}"
    )
    if previous:
        lines.append(previous)
    last_year = _change_sentence(
        month,
        recap.same_month_last_year,
        f"de {_month_label(recap.same_month_last_year.start)}",
    )
    if last_year:
        lines.append(last_year)
    pvgis = recap.pvgis_percent
    if pvgis is not None:
        lines.append(
            f"Num ano médio o PVGIS espera {format_kwh(recap.pvgis_month_kwh or Decimal(0), 0)} "
            f"em {month_name(month.start.month)}; contando os dias medidos, a usina fez "
            f"{format_percent(pvgis)} disso."
        )
    lines.extend(_best_worst_lines(month))
    since = _since(recap.records)
    if recap.day_record and month.best_kwh is not None:
        lines.append(
            f"Recorde: {format_kwh(month.best_kwh)} é a maior produção num dia {since}."
        )
    if recap.month_record:
        lines.append(f"Recorde: é o melhor mês {since}.")
    return "\n".join(lines)


def records_message(records: Records | None) -> str:
    if records is None:
        return "Ainda não há dias com todos os inversores medidos para montar os recordes."
    lines = [
        f"Recordes da usina {_since(records)}",
        "",
        (
            f"Melhor dia: {format_kwh(records.best_day_kwh)} em "
            f"{WEEKDAY_NAMES_PT[records.best_day.weekday()]}, {format_date(records.best_day)}."
        ),
    ]
    if records.best_week_start is not None and records.best_week_kwh is not None:
        week_end = records.best_week_start.toordinal() + 6
        lines.append(
            f"Melhor semana: {format_kwh(records.best_week_kwh)}, de "
            f"{format_short_date(records.best_week_start)} a "
            f"{format_date(date.fromordinal(week_end))}."
        )
    else:
        lines.append("Melhor semana: ainda não há semana com os 7 dias medidos.")
    if records.best_month_start is not None and records.best_month_kwh is not None:
        lines.append(
            f"Melhor mês: {format_kwh(records.best_month_kwh)} em "
            f"{_month_label(records.best_month_start)}."
        )
    else:
        lines.append("Melhor mês: ainda não há mês com todos os dias medidos.")
    lines.append("Só contam dias em que todos os inversores foram medidos.")
    return "\n".join(lines)


def no_data_message() -> str:
    return "Ainda não há dias medidos nessa semana para montar o resumo."

