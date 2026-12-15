"""Frases da estimativa de sujeira para o Telegram (texto simples, sem HTML)."""

from __future__ import annotations

from decimal import Decimal

from mplacas.messaging.format import (
    format_brl,
    format_kwh,
    format_number,
    format_percent,
    format_short_date,
)
from mplacas.soiling.estimate import (
    HORIZON_DAYS,
    KIND_MANUAL,
    MIN_DRY_DAYS_FOR_EVENT,
    MIN_EVENTS,
    NORMAL_WEEKLY_VARIATION_PERCENT,
    STATUS_ESTIMATED,
    STATUS_NOT_DETECTED,
    STATUS_RAIN_CLEANING,
    STATUS_RAIN_UNKNOWN,
    Cleaning,
    SoilingStatus,
)

COMMAND_HELP = "/sujeira — quanto a sujeira tira da produção e se vale limpar"

#: Dias sem chuva forte em que o resumo diário traz a linha da sujeira.
DIGEST_MILESTONE_DAYS = (30, 60, 90, 120, 150, 180)


def _days(count: int) -> str:
    return "1 dia" if count == 1 else f"{count} dias"


def _value(kwh: Decimal, brl: Decimal | None) -> str:
    return format_brl(brl) if brl is not None else format_kwh(kwh)


def _last_cleaning(cleaning: Cleaning, dry_days: int) -> str:
    what = "limpeza registrada" if cleaning.kind == KIND_MANUAL else "chuva forte"
    when = format_short_date(cleaning.day)
    if dry_days == 0:
        return f"Última lavagem das placas: {what} em {when}."
    return f"Última lavagem das placas: {what} em {when}, há {_days(dry_days)}."


def _method(status: SoilingStatus) -> str:
    assert status.rate_percent_per_day is not None
    rate = format_number(status.rate_percent_per_day, 2)
    month = format_number(status.rate_percent_per_day * 30, 0)
    return (
        f"Como medi: em {len(status.events)} lavagens depois de secas longas, a produção "
        f"subiu em média {rate}% por dia seco antes delas (cerca de {month}% a cada mês sem "
        "chuva). É uma estimativa aproximada: de uma semana para outra a produção já varia "
        f"até {format_percent(NORMAL_WEEKLY_VARIATION_PERCENT)} sem ninguém mexer na usina."
    )


def status_message(status: SoilingStatus) -> str:
    """Resposta do /sujeira."""
    if status.status == STATUS_ESTIMATED:
        assert status.last_cleaning is not None and status.dry_days is not None
        assert status.loss_percent is not None
        lines = ["Sujeira nas placas", "", _last_cleaning(status.last_cleaning, status.dry_days)]
        loss = f"Perda estimada hoje: {format_percent(status.loss_percent)} da produção"
        if status.lost_kwh_per_day is not None:
            loss += f", cerca de {format_kwh(status.lost_kwh_per_day)} por dia"
            if status.lost_brl_per_day is not None:
                loss += f" ({format_brl(status.lost_brl_per_day)})"
        lines.append(loss + ".")
        if status.lost_since_cleaning_kwh is not None and status.lost_since_cleaning_kwh > 0:
            lines.append(
                "Desde a última lavagem, a sujeira já tirou cerca de "
                f"{format_kwh(status.lost_since_cleaning_kwh, 0)}"
                + (
                    f" ({format_brl(status.lost_since_cleaning_brl)})."
                    if status.lost_since_cleaning_brl is not None
                    else "."
                )
            )
        if status.cleaning_value_kwh is not None:
            value = _value(status.cleaning_value_kwh, status.cleaning_value_brl)
            lines.append(
                f"Uma limpeza hoje recupera cerca de {value} nos próximos {HORIZON_DAYS} dias "
                "(menos, se chover forte antes). Vale a pena se custar menos que isso."
            )
        lines.extend(("", _method(status)))
        return "\n".join(lines)

    if status.status == STATUS_RAIN_UNKNOWN:
        assert status.last_cleaning is not None and status.dry_days is not None
        return "\n".join(
            (
                "Sujeira nas placas",
                "",
                _last_cleaning(status.last_cleaning, status.dry_days),
                "Falta a chuva de algum dia desde então, então não sei se as placas já foram "
                "lavadas. Mande /sujeira de novo daqui a um ou dois dias.",
            )
        )

    if status.status == STATUS_RAIN_CLEANING:
        assert status.last_cleaning is not None and status.dry_days is not None
        return "\n".join(
            (
                "Sujeira nas placas",
                "",
                _last_cleaning(status.last_cleaning, status.dry_days),
                "A chuva está lavando as placas: não precisa limpar agora.",
                "",
                _method(status),
            )
        )

    if status.status == STATUS_NOT_DETECTED:
        return (
            "Sujeira nas placas\n\n"
            f"Em {len(status.events)} lavagens depois de secas longas, a produção não subiu "
            "depois da lavagem. A sujeira não aparece nos dados, então pagar uma limpeza só "
            "pela produção não compensa."
        )

    measured = len(status.events)
    return (
        "Sujeira nas placas\n\n"
        "Ainda não dá para medir a sujeira. Preciso de pelo menos "
        f"{MIN_EVENTS} chuvas fortes (ou limpezas) depois de {MIN_DRY_DAYS_FOR_EVENT} dias "
        f"secos ou mais, com leitura completa na semana antes e na semana depois. "
        f"Tenho {measured}."
    )


def digest_line(status: SoilingStatus) -> str | None:
    """Linha do resumo diário, só nos marcos de dias sem chuva forte."""
    if status.status != STATUS_ESTIMATED or status.dry_days not in DIGEST_MILESTONE_DAYS:
        return None
    assert status.loss_percent is not None
    line = (
        f"Sujeira: {_days(status.dry_days)} sem chuva forte, perda estimada de "
        f"{format_percent(status.loss_percent)}."
    )
    if status.cleaning_value_kwh is not None:
        value = _value(status.cleaning_value_kwh, status.cleaning_value_brl)
        line += (
            f" Uma limpeza agora recupera cerca de {value} em {HORIZON_DAYS} dias. "
            "Detalhes: /sujeira"
        )
    return line
