"""Frases da previsão de produção para o Telegram (texto simples, sem HTML)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from mplacas.climate.open_meteo_forecast import DayWeather
from mplacas.dayahead.estimate import DayForecast, LiveToday, MonthProjection
from mplacas.dayahead.service import (
    STATUS_LOCATION_MISSING,
    STATUS_NOT_ENOUGH_DAYS,
    STATUS_OK,
    DayOutlook,
)
from mplacas.messaging.format import (
    format_kwh,
    format_number,
    format_short_date,
    month_name,
)

COMMANDS_HELP = (
    "/hoje — quanto a usina gerou até agora e a previsão do dia\n"
    "/amanha — previsão de produção para amanhã\n"
    "/mes — total do mês e quanto deve fechar"
)

WEATHER_SOURCE = "Previsão do tempo: Open-Meteo."
ACCURACY_NOTE = (
    "Com o sol de cada dia já conhecido, essa conta erra uns 7% num dia típico. "
    "O erro da previsão do tempo vem por cima."
)

_WEEKDAYS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


def _day(value: date) -> str:
    return f"{_WEEKDAYS[value.weekday()]} {format_short_date(value)}"


def sky_label(cloud_cover_percent: Decimal | None) -> str | None:
    """Mesmas faixas do resumo diário."""
    if cloud_cover_percent is None:
        return None
    if cloud_cover_percent <= 20:
        return "dia claro"
    if cloud_cover_percent <= 60:
        return "parcialmente nublado"
    return "dia nublado"


def _range(forecast: DayForecast) -> str:
    return (
        f"{format_kwh(forecast.kwh)}, entre {format_number(forecast.low_kwh, 1)} "
        f"e {format_kwh(forecast.high_kwh)}"
    )


def weather_line(weather: DayWeather) -> str:
    parts = [f"sol de {format_number(weather.irradiation_kwh_m2, 1)} kWh/m²"]
    sky = sky_label(weather.cloud_cover_percent)
    if sky:
        parts.append(sky)
    rain = weather.precipitation_mm
    if rain is not None:
        dry = rain < Decimal("0.5")
        parts.append("sem chuva" if dry else f"chuva de {format_number(rain, 0)} mm")
    return "Tempo previsto: " + ", ".join(parts) + "."


def unavailable_sentence(status: str, *, command: str) -> str:
    if status == STATUS_NOT_ENOUGH_DAYS:
        return (
            "Ainda não há dias medidos suficientes no último mês para prever a produção."
        )
    if status == STATUS_LOCATION_MISSING:
        return "A usina não tem localização cadastrada, então não consigo buscar o tempo."
    return f"Não consegui a previsão do tempo agora. Tente {command} de novo daqui a pouco."


def tomorrow_message(day: date, outlook: DayOutlook) -> str:
    if outlook.status != STATUS_OK or outlook.forecast is None:
        return unavailable_sentence(outlook.status, command="/amanha")
    forecast = outlook.forecast
    return "\n".join(
        (
            f"Amanhã ({_day(day)}) a previsão é de {_range(forecast)}.",
            weather_line(forecast.weather),
            "",
            ACCURACY_NOTE,
            WEATHER_SOURCE,
        )
    )


def _live_sentence(live: LiveToday | None, today: date) -> str:
    if live is None:
        return "Não consegui ler a NEPViewer agora, então vai só a previsão."
    stamp = live.last_update
    if stamp is not None and stamp.date() < today:
        return (
            "Os inversores ainda não mandaram leitura hoje "
            f"(a última foi em {format_short_date(stamp.date())} às {stamp:%H:%M})."
        )
    when = f" ({stamp:%H:%M})" if stamp is not None else ""
    return (
        f"Hoje até agora{when}: {format_kwh(live.today_kwh)}, "
        f"gerando {format_number(live.power_kw, 1)} kW."
    )


def today_message(today: date, live: LiveToday | None, outlook: DayOutlook) -> str:
    lines = [_live_sentence(live, today)]
    if outlook.status == STATUS_OK and outlook.forecast is not None:
        forecast = outlook.forecast
        lines.append(f"A previsão para o dia inteiro é de {_range(forecast)}.")
        lines.append(weather_line(forecast.weather))
        lines.extend(("", ACCURACY_NOTE, WEATHER_SOURCE))
    else:
        lines.append(unavailable_sentence(outlook.status, command="/hoje"))
    return "\n".join(lines)


def _days(count: int) -> str:
    return "1 dia" if count == 1 else f"{count} dias"


def month_message(
    today: date,
    projection: MonthProjection | None,
    status: str,
    *,
    pvgis_expected_kwh: Decimal | None = None,
) -> str:
    month = month_name(today.month)
    pvgis_line = (
        f"Num ano médio, o PVGIS espera {format_kwh(pvgis_expected_kwh, 0)} em {month}."
        if pvgis_expected_kwh is not None
        else None
    )
    if projection is None:
        first = f"Ainda não há dia completo medido em {month}."
        return f"{first}\n{pvgis_line}" if pvgis_line else first
    average = projection.total_kwh / projection.days_measured
    lines = [
        f"{month.capitalize()} até ontem: {format_kwh(projection.total_kwh)} "
        f"em {_days(projection.days_measured)}, média de {format_kwh(average)} por dia."
    ]
    remaining = projection.forecast_days + projection.average_days
    if remaining == 0:
        pass
    elif projection.forecast_days and projection.average_days:
        lines.append(
            f"Deve fechar perto de {format_kwh(projection.projected_kwh, 0)}, com a previsão "
            f"do tempo em {_days(projection.forecast_days)} e a média do mês em "
            f"{_days(projection.average_days)}."
        )
    elif projection.forecast_days:
        lines.append(
            f"Deve fechar perto de {format_kwh(projection.projected_kwh, 0)}, com a previsão "
            f"do tempo nos {_days(projection.forecast_days)} que faltam."
        )
    else:
        reason = (
            "sem previsão do tempo agora"
            if status != STATUS_OK
            else "pela média do mês"
        )
        lines.append(
            f"Deve fechar perto de {format_kwh(projection.projected_kwh, 0)}, "
            f"contando os {_days(projection.average_days)} que faltam {reason}."
        )
    if projection.last_year_kwh is not None:
        lines.append(
            f"Em {month} de {today.year - 1} foram {format_kwh(projection.last_year_kwh, 0)}."
        )
    if pvgis_line:
        lines.append(pvgis_line)
    if projection.forecast_days:
        lines.append(WEATHER_SOURCE)
    return "\n".join(lines)


def digest_line(forecast: DayForecast) -> str:
    """Linha do resumo das 6h07: a previsão para o dia em que o resumo chega."""
    sky = sky_label(forecast.weather.cloud_cover_percent)
    tail = f", {sky}" if sky else ""
    return f"Previsão para hoje: {_range(forecast)}{tail}."
