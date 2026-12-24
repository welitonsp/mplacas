"""Frases da estimativa de sujeira para o Telegram (texto simples, sem HTML)."""

from __future__ import annotations

from collections.abc import Callable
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
    RANGE_CONFIDENCE_PERCENT,
    STATUS_ESTIMATED,
    STATUS_NOT_DETECTED,
    STATUS_RAIN_CLEANING,
    STATUS_RAIN_UNKNOWN,
    Cleaning,
    SoilingFigures,
    SoilingStatus,
)

COMMAND_HELP = "/sujeira — quanto a sujeira tira da produção e se vale limpar"

#: Dias sem chuva forte em que o resumo diário traz a linha da sujeira.
DIGEST_MILESTONE_DAYS = (30, 60, 90, 120, 150, 180)


def _days(count: int) -> str:
    return "1 dia" if count == 1 else f"{count} dias"


def _reais(value: Decimal) -> str:
    """Reais inteiros: centavos dariam uma precisão que a faixa não tem."""
    return f"R$ {format_number(value, 0)}"


def _whole_kwh(value: Decimal) -> str:
    return format_kwh(value, 0)


def _range(low: Decimal, high: Decimal, show: Callable[[Decimal], str]) -> str:
    """``entre X e Y``; ``até Y`` se a ponta de baixo é zero; ``X`` se dão igual."""
    first, last = show(low), show(high)
    if first == last:
        return last
    if first == show(Decimal(0)):
        return f"até {last}"
    return f"entre {first} e {last}"


def _pair(
    low_kwh: Decimal | None,
    high_kwh: Decimal | None,
    low_brl: Decimal | None,
    high_brl: Decimal | None,
) -> tuple[Decimal, Decimal, bool] | None:
    """Pontas em reais quando há tarifa, senão em kWh; o último diz se são reais."""
    if low_brl is not None and high_brl is not None:
        return low_brl, high_brl, True
    if low_kwh is not None and high_kwh is not None:
        return low_kwh, high_kwh, False
    return None


def _cleaning_value(low: SoilingFigures, high: SoilingFigures) -> tuple[str, str, str] | None:
    """Faixa do que uma limpeza recupera e as duas pontas já escritas."""
    pair = _pair(
        low.cleaning_value_kwh,
        high.cleaning_value_kwh,
        low.cleaning_value_brl,
        high.cleaning_value_brl,
    )
    if pair is None:
        return None
    show = _reais if pair[2] else _whole_kwh
    return _range(pair[0], pair[1], show), show(pair[0]), show(pair[1])


def _worth_it(first: str, last: str) -> str:
    if first == last:
        return f"Vale a pena se custar menos que {last}."
    if first in ("R$ 0", "0 kWh"):
        return f"Acima de {last} não compensa pela produção; abaixo disso, ainda é dúvida."
    return (
        f"Abaixo de {first} vale a pena; acima de {last} não compensa pela produção; "
        "entre os dois, é dúvida."
    )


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
    text = (
        f"Como medi: em {len(status.events)} lavagens depois de secas longas, a produção "
        f"subiu em média {rate}% por dia seco antes delas (cerca de {month}% a cada mês sem "
        "chuva). É uma estimativa aproximada: de uma semana para outra a produção já varia "
        f"até {format_percent(NORMAL_WEEKLY_VARIATION_PERCENT)} sem ninguém mexer na usina."
    )
    if status.status == STATUS_ESTIMATED:
        text += (
            " Por isso mostro uma faixa: ela deve conter o valor real em cerca de "
            f"{RANGE_CONFIDENCE_PERCENT // 10} de cada 10 casos."
        )
    return text


def status_message(status: SoilingStatus) -> str:
    """Resposta do /sujeira."""
    if status.status == STATUS_ESTIMATED:
        assert status.last_cleaning is not None and status.dry_days is not None
        low, high = status.low, status.high
        assert low is not None and high is not None
        lines = ["Sujeira nas placas", "", _last_cleaning(status.last_cleaning, status.dry_days)]
        loss = (
            "Perda estimada hoje: "
            f"{_range(low.loss_percent, high.loss_percent, format_percent)} da produção"
        )
        per_day = _pair(
            low.lost_kwh_per_day,
            high.lost_kwh_per_day,
            low.lost_brl_per_day,
            high.lost_brl_per_day,
        )
        if per_day is not None:
            show = format_brl if per_day[2] else format_kwh
            loss += f", {_range(per_day[0], per_day[1], show)} por dia"
        lines.append(loss + ".")
        since = _pair(
            low.lost_since_cleaning_kwh,
            high.lost_since_cleaning_kwh,
            low.lost_since_cleaning_brl,
            high.lost_since_cleaning_brl,
        )
        if since is not None and since[1] > 0:
            lines.append(
                "Desde a última lavagem, a sujeira já tirou "
                f"{_range(since[0], since[1], _reais if since[2] else _whole_kwh)}."
            )
        cleaning = _cleaning_value(low, high)
        if cleaning is not None:
            value, first, last = cleaning
            lines.append(
                f"Uma limpeza hoje recupera {value} nos próximos {HORIZON_DAYS} dias "
                "(menos, se chover forte antes)."
                + (f" {_worth_it(first, last)}" if status.tariff_brl_kwh is not None else "")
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
    low, high = status.low, status.high
    assert low is not None and high is not None
    line = (
        f"Sujeira: {_days(status.dry_days)} sem chuva forte. Perda estimada: "
        f"{_range(low.loss_percent, high.loss_percent, format_percent)}."
    )
    cleaning = _cleaning_value(low, high)
    if cleaning is not None:
        line += (
            f" Uma limpeza agora recupera {cleaning[0]} em {HORIZON_DAYS} dias. "
            "Detalhes: /sujeira"
        )
    return line
