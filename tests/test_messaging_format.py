"""Padrão de mensagens do Mplacas (``mplacas.messaging.format``)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from mplacas.messaging.format import (
    Notification,
    Tone,
    format_brl,
    format_date,
    format_kwh,
    format_number,
    format_percent,
    format_reference_month,
    format_short_date,
    format_weekday_date,
)


@pytest.mark.parametrize(
    ("value", "decimals", "expected"),
    [
        (Decimal("1234.5"), 1, "1.234,5"),
        (Decimal("15.85"), 1, "15,9"),
        (Decimal("203.5"), 0, "204"),
        (Decimal("-0.04"), 1, "0,0"),
        (Decimal("1234567.891"), 2, "1.234.567,89"),
    ],
)
def test_format_number_uses_brazilian_separators(value, decimals, expected) -> None:
    assert format_number(value, decimals) == expected


def test_units_and_dates_in_brazilian_format() -> None:
    assert format_kwh(Decimal("15.9")) == "15,9 kWh"
    assert format_kwh(Decimal("84"), 0) == "84 kWh"
    assert format_brl(Decimal("1234.56")) == "R$ 1.234,56"
    assert format_brl(Decimal("-70.09")) == "−R$ 70,09"
    assert format_percent(Decimal("91.6")) == "92%"
    assert format_date(date(2026, 12, 14)) == "14/12/2026"
    assert format_short_date(date(2026, 12, 4)) == "04/12"
    assert format_weekday_date(date(2026, 12, 14)) == "segunda, 14/12/2026"
    assert format_reference_month("2026-11") == "novembro/2026"
    assert format_reference_month("nov/26") == "nov/26"
    assert format_reference_month("2026-13") == "2026-13"


def test_notification_renders_title_context_facts_and_next_step() -> None:
    notification = Notification(
        tone=Tone.ATENCAO,
        title="Produção abaixo do esperado",
        context="Usina Weliton",
        facts=("Em 12/12 a usina gerou 9,0 kWh.", "  "),
        next_step="Confira o inversor.",
        footer="Mplacas",
        button_label="Abrir painel",
        button_url="https://example.test/painel",
    )

    assert notification.render() == (
        "🟡 <b>Produção abaixo do esperado</b>\n"
        "Usina Weliton\n"
        "\n"
        "Em 12/12 a usina gerou 9,0 kWh.\n"
        "\n"
        "<b>Próximo passo:</b> Confira o inversor.\n"
        "\n"
        "<i>Mplacas</i>"
    )
    assert notification.reply_markup() == {
        "inline_keyboard": [[{"text": "Abrir painel", "url": "https://example.test/painel"}]]
    }


def test_notification_escapes_every_dynamic_field() -> None:
    notification = Notification(
        tone=Tone.URGENTE,
        title="<b>x</b> & y",
        context="<i>usina</i>",
        facts=("1 < 2",),
        next_step="a > b",
    )

    text = notification.render()

    assert text == (
        "🔴 <b>&lt;b&gt;x&lt;/b&gt; &amp; y</b>\n"
        "&lt;i&gt;usina&lt;/i&gt;\n"
        "\n"
        "1 &lt; 2\n"
        "\n"
        "<b>Próximo passo:</b> a &gt; b"
    )


def test_notification_without_button_has_no_keyboard_and_blank_title_fails() -> None:
    assert Notification(tone=Tone.RESUMO, title="Oi").reply_markup() is None
    assert Notification(tone=Tone.RESUMO, title="Oi").render() == "☀️ <b>Oi</b>"
    with pytest.raises(ValueError):
        Notification(tone=Tone.RESUMO, title="  ").render()
