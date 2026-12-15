"""Padrão das mensagens do Mplacas no Telegram.

Toda mensagem que sai para o cliente segue a mesma forma, para ser lida em
poucos segundos na tela de bloqueio do celular:

1. **Título** numa linha, em negrito, com no máximo um ícone de severidade na
   frente. O título sozinho diz o que aconteceu.
2. **Contexto** curto (usina e data, ou o número principal).
3. **Fatos** em frases inteiras, com números no padrão brasileiro
   (``15,9 kWh``, ``R$ 1.234,56``, ``14/12/2026``).
4. **Próximo passo**, só quando existe algo a fazer.

Severidade tem um vocabulário fixo e pequeno — nada de ``WARNING``/``CRITICAL``
em inglês, nada de vários emojis por mensagem:

- ``URGENTE``  🔴  — algo parou ou vai custar dinheiro; agir hoje.
- ``ATENCAO``  🟡  — fora do normal; vale olhar.
- ``RESUMO``   ☀️  — informativo, sem ação.
- ``RESOLVIDO`` ✅ — um problema avisado antes voltou ao normal.
- ``FATURA``   📄  — confirmação de fatura recebida.

Este módulo é puro (sem I/O) para ser testado por inteiro. Todo texto
dinâmico passa por ``html.escape`` porque as mensagens saem com
``parse_mode=HTML``.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

MONTH_NAMES_PT = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)

WEEKDAY_NAMES_PT = (
    "segunda",
    "terça",
    "quarta",
    "quinta",
    "sexta",
    "sábado",
    "domingo",
)


class Tone(StrEnum):
    URGENTE = "URGENTE"
    ATENCAO = "ATENCAO"
    RESUMO = "RESUMO"
    RESOLVIDO = "RESOLVIDO"
    FATURA = "FATURA"


TONE_ICON: dict[Tone, str] = {
    Tone.URGENTE: "🔴",
    Tone.ATENCAO: "🟡",
    Tone.RESUMO: "☀️",
    Tone.RESOLVIDO: "✅",
    Tone.FATURA: "📄",
}


# --- Números e datas -----------------------------------------------------------


def format_number(value: Decimal, decimals: int) -> str:
    """``1234.5`` → ``1.234,5`` (arredondamento comercial, meio para cima)."""
    quantum = Decimal(1).scaleb(-decimals)
    rounded = value.quantize(quantum, rounding=ROUND_HALF_UP)
    if rounded == 0:
        rounded = abs(rounded)  # nunca "-0,0"
    text = f"{rounded:,.{decimals}f}"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def format_kwh(value: Decimal, decimals: int = 1) -> str:
    return f"{format_number(value, decimals)} kWh"


def format_brl(value: Decimal) -> str:
    sign = "−" if value < 0 else ""
    return f"{sign}R$ {format_number(abs(value), 2)}"


def format_percent(value: Decimal) -> str:
    return f"{format_number(value, 0)}%"


def format_date(value: date) -> str:
    """``14/12/2026``."""
    return value.strftime("%d/%m/%Y")


def format_short_date(value: date) -> str:
    """``14/12``."""
    return value.strftime("%d/%m")


def format_weekday_date(value: date) -> str:
    """``domingo, 14/12/2026``."""
    return f"{WEEKDAY_NAMES_PT[value.weekday()]}, {format_date(value)}"


def month_name(month: int) -> str:
    return MONTH_NAMES_PT[month - 1]


def format_reference_month(reference_month: str) -> str:
    """``2026-11`` → ``novembro/2026``. Devolve o texto original se não for AAAA-MM."""
    try:
        year_text, month_text = reference_month.strip().split("-", 1)
        year, month = int(year_text), int(month_text)
    except ValueError:
        return reference_month
    if not 1 <= month <= 12 or year < 1000:
        return reference_month
    return f"{month_name(month)}/{year}"


# --- Montagem da mensagem -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class Notification:
    """Uma mensagem pronta para o Telegram (HTML + botão opcional).

    Campos de texto chegam **sem** escape; ``render`` escapa tudo, exceto as
    marcas de negrito que o próprio padrão coloca.
    """

    tone: Tone
    title: str
    context: str | None = None
    facts: tuple[str, ...] = ()
    next_step: str | None = None
    footer: str | None = None
    button_label: str | None = None
    button_url: str | None = None
    extra_blocks: tuple[tuple[str, ...], ...] = field(default=())

    def render(self) -> str:
        if not self.title.strip():
            raise ValueError("notification title cannot be blank")
        blocks: list[list[str]] = []
        head = [f"{TONE_ICON[self.tone]} <b>{_esc(self.title)}</b>"]
        if self.context:
            head.append(_esc(self.context))
        blocks.append(head)
        if self.facts:
            blocks.append([_esc(item) for item in self.facts if item.strip()])
        for block in self.extra_blocks:
            cleaned = [_esc(item) for item in block if item.strip()]
            if cleaned:
                blocks.append(cleaned)
        if self.next_step:
            blocks.append([f"<b>Próximo passo:</b> {_esc(self.next_step)}"])
        if self.footer:
            blocks.append([f"<i>{_esc(self.footer)}</i>"])
        return "\n\n".join("\n".join(block) for block in blocks if block)

    def reply_markup(self) -> dict[str, object] | None:
        if not self.button_label or not self.button_url:
            return None
        return {"inline_keyboard": [[{"text": self.button_label, "url": self.button_url}]]}


def _esc(value: str) -> str:
    return html.escape(value.strip(), quote=False)
