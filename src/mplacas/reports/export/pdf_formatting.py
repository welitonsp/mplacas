"""Presentation-only conversion of audited snapshot values."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from html import escape
from typing import Final

from mplacas.reports.contract import ReportMetric

_MONTHS_PT: Final = (
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
)


# Texto vindo do snapshot (diagnóstico, ação) é cortado neste limite: um bloco
# único maior que uma página faria o reportlab abortar a exportação inteira.
_MAX_BLOCK_CHARS: Final = 1200


def _winansi(text: str) -> str:
    """A Helvetica embutida só cobre WinAnsi; o resto viraria caixa preta."""
    return text.encode("cp1252", "replace").decode("cp1252")


def _safe_text(value: object) -> str:
    return escape(_winansi(str(value)), quote=False).replace("\n", "<br/>")


def _clip(text: str, limit: int = _MAX_BLOCK_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    try:
        parsed = Decimal(value)
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _places(number: Decimal, cap: int = 2) -> int:
    """Casas decimais do próprio valor gravado, até ``cap`` — não inventa precisão."""
    exponent = number.as_tuple().exponent
    if not isinstance(exponent, int):
        return 0
    return min(cap, max(0, -exponent))


def _number_br(value: Decimal, places: int = 2) -> str | None:
    """Número em formato brasileiro, ou ``None`` se não couber no contexto decimal."""
    try:
        rounded = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None
    if rounded == 0:
        rounded = abs(rounded)  # nunca "-0,00"
    text = f"{rounded:,.{places}f}"
    return text.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def _signed_br(value: Decimal, places: int) -> str | None:
    text = _number_br(value, places)
    if text is None:
        return None
    shows_nonzero = any(char in "123456789" for char in text)
    return f"+{text}" if value > 0 and shows_nonzero else text


def _month_label(reference_month: str) -> str:
    year, _, month = reference_month.partition("-")
    if year.isdecimal() and month.isdecimal() and 1 <= int(month) <= 12:
        return f"{_MONTHS_PT[int(month) - 1]}/{year}"
    return reference_month


def _find(metrics: Sequence[ReportMetric], key: str) -> ReportMetric | None:
    for metric in metrics:
        if metric.key == key:
            return metric
    return None


def _format_value(value: str, unit: str | None) -> str | None:
    """Valor legível com unidade, ou ``None`` quando indisponível.

    Qualquer valor que não dê para formatar com segurança volta como foi
    gravado — a exportação nunca falha por causa da apresentação.
    """
    if value == "":
        return None
    number = _decimal(value)
    if number is None:
        return value
    if unit == "BRL":
        text = _number_br(abs(number), 2)
        if text is None:
            return value
        return f"-R$ {text}" if number < 0 and text.strip("0,.") else f"R$ {text}"
    if unit == "days":
        days = _number_br(number, 0)
        if days is None:
            return value
        return f"{days} dia" if days == "1" else f"{days} dias"
    if unit == "score_0_100":
        score = _number_br(number, 0 if number == number.to_integral_value() else 1)
        return f"{score}/100" if score is not None else value
    text = _number_br(number, _places(number))
    if text is None:
        return value
    if unit == "%":
        return f"{text}%"
    return f"{text} {unit}" if unit else text


def _format_metric(metric: ReportMetric | None) -> str | None:
    if metric is None:
        return None
    return _format_value(metric.value, metric.unit)
