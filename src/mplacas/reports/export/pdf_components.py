"""Reusable ReportLab flowables, without report assembly or data fetching."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable

from mplacas.reports.contract import ReportMetric
from mplacas.reports.export import theme
from mplacas.reports.export.pdf_formatting import (
    _find,
    _decimal,
    _number_br,
)
from mplacas.reports.export.pdf_style import (
    _CONTENT_WIDTH,
    _REGULAR,
    _BOLD,
    _GREEN,
    _GREEN_TINT,
    _NAVY,
    _NAVY_SOFT,
    _INK,
    _MUTED,
    _SURFACE_SOFT,
    _BORDER,
    _TRACK,
    _ORANGE,
    _WHITE,
)


@dataclass(frozen=True, slots=True)
class _Kpi:
    label: str
    value: str | None
    tone: str  # "green" | "navy"
    unavailable_text: str = "—"


def _fit_font_size(text: str, font: str, preferred: float, minimum: float, width: float) -> float:
    size = preferred
    while size > minimum and stringWidth(text, font, size) > width:
        size -= 0.5
    return size


class _KpiRow(Flowable):
    """Cartões lado a lado: rótulo pequeno em caixa alta + número grande."""

    def __init__(
        self,
        cards: Sequence[_Kpi],
        *,
        height: float = 17 * mm,
        value_size: float = 16,
        gap: float = 4 * mm,
    ) -> None:
        super().__init__()
        self._cards = tuple(cards)
        self._height = height
        self._value_size = value_size
        self._gap = gap
        self._width = _CONTENT_WIDTH

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self._width = availWidth
        return availWidth, self._height

    def draw(self) -> None:
        canvas = self.canv
        count = len(self._cards)
        card_width = (self._width - self._gap * (count - 1)) / count
        for index, card in enumerate(self._cards):
            x = index * (card_width + self._gap)
            accent = _GREEN if card.tone == "green" else _NAVY
            border = _GREEN if card.tone == "green" else _BORDER
            canvas.setFillColor(_WHITE)
            canvas.setStrokeColor(border)
            canvas.setLineWidth(0.8)
            canvas.roundRect(x, 0, card_width, self._height, 2.2 * mm, stroke=1, fill=1)

            center = x + card_width / 2
            label = card.label.upper()
            label_size = _fit_font_size(
                label, _BOLD, 6.2, 5, card_width - 4 * mm - len(label) * 0.35
            )
            canvas.setFillColor(accent)
            canvas.setFont(_BOLD, label_size)
            canvas.drawCentredString(center, self._height - 5 * mm, label, charSpace=0.35)

            available = card.value is not None
            text = card.value if card.value is not None else card.unavailable_text
            font_size = _fit_font_size(text, _BOLD, self._value_size, 8, card_width - 6 * mm)
            canvas.setFillColor(accent if available else _MUTED)
            canvas.setFont(_BOLD, font_size)
            baseline = (self._height - 5 * mm) / 2 - font_size * 0.32
            canvas.drawCentredString(center, max(baseline, 2.2 * mm), text)


@dataclass(frozen=True, slots=True)
class _Segment:
    label: str
    value: Decimal
    display: str
    color: Any


@dataclass(frozen=True, slots=True)
class _Split:
    title: str
    segments: tuple[_Segment, ...]


class _SplitBars(Flowable):
    """Barras horizontais empilhadas, uma por coluna.

    As larguras são proporcionais aos valores do snapshot; nenhuma
    porcentagem derivada é exibida — a legenda mostra o valor registrado.
    """

    _TITLE_GAP = 4.5 * mm
    _BAR_HEIGHT = 4 * mm
    _LINE = 4.2 * mm

    def __init__(self, splits: Sequence[_Split], *, gap: float = 9 * mm) -> None:
        super().__init__()
        self._splits = tuple(splits)
        self._gap = gap
        self._width = _CONTENT_WIDTH
        lines = max(len(split.segments) for split in self._splits)
        self._height = self._TITLE_GAP + self._BAR_HEIGHT + 2.2 * mm + lines * self._LINE

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self._width = availWidth
        return availWidth, self._height

    def draw(self) -> None:
        canvas = self.canv
        count = len(self._splits)
        column = (self._width - self._gap * (count - 1)) / count
        for index, split in enumerate(self._splits):
            x0 = index * (column + self._gap)
            top = self._height
            canvas.setFillColor(_INK)
            canvas.setFont(_BOLD, 7.6)
            canvas.drawString(x0, top - 3 * mm, split.title)

            bar_y = top - self._TITLE_GAP - self._BAR_HEIGHT
            radius = self._BAR_HEIGHT / 2
            total = sum((segment.value for segment in split.segments), Decimal(0))
            canvas.saveState()
            path = canvas.beginPath()
            path.roundRect(x0, bar_y, column, self._BAR_HEIGHT, radius)
            canvas.clipPath(path, stroke=0, fill=0)
            canvas.setFillColor(_TRACK)
            canvas.rect(x0, bar_y, column, self._BAR_HEIGHT, stroke=0, fill=1)
            cursor = x0
            if total > 0:
                for segment in split.segments:
                    width = float(segment.value / total) * column
                    canvas.setFillColor(segment.color)
                    canvas.rect(cursor, bar_y, width, self._BAR_HEIGHT, stroke=0, fill=1)
                    cursor += width
            canvas.restoreState()

            y = bar_y - 2.2 * mm - 2.6 * mm
            for segment in split.segments:
                canvas.setFillColor(segment.color)
                canvas.roundRect(x0, y - 0.2 * mm, 2.4 * mm, 2.4 * mm, 0.5 * mm, stroke=0, fill=1)
                canvas.setFillColor(_MUTED)
                canvas.setFont(_REGULAR, 7.2)
                canvas.drawString(x0 + 4 * mm, y, segment.label)
                canvas.setFillColor(_INK)
                canvas.setFont(_BOLD, 7.4)
                canvas.drawRightString(x0 + column, y, segment.display)
                y -= self._LINE


class _Pill(Flowable):
    """Selo arredondado com texto branco (ex.: direção da tendência)."""

    def __init__(self, text: str, color: Any) -> None:
        super().__init__()
        self._text = text
        self._color = color
        self._height = 4.6 * mm
        self._width = stringWidth(text, _BOLD, 6.6) + 6 * mm
        self.hAlign = "CENTER"

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        return self._width, self._height

    def draw(self) -> None:
        canvas = self.canv
        canvas.setFillColor(self._color)
        canvas.roundRect(0, 0, self._width, self._height, self._height / 2, stroke=0, fill=1)
        canvas.setFillColor(_WHITE)
        canvas.setFont(_BOLD, 6.6)
        canvas.drawCentredString(self._width / 2, self._height / 2 - 2.3, self._text)


class _QualityRow(Flowable):
    """Quatro contadores de qualidade; zero em verde, ocorrência em laranja."""

    _KEYS: Final = (
        ("missing_days", "Dias ausentes"),
        ("provisional_days", "Dias provisórios"),
        ("incomplete_days", "Dias incompletos"),
        ("unavailable_days", "Dias indisponíveis"),
    )

    def __init__(self, quality: Sequence[ReportMetric]) -> None:
        super().__init__()
        self._quality = tuple(quality)
        self._height = 14 * mm
        self._width = _CONTENT_WIDTH

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self._width = availWidth
        return availWidth, self._height

    def draw(self) -> None:
        canvas = self.canv
        gap = 3 * mm
        width = (self._width - gap * 3) / 4
        for index, (key, label) in enumerate(self._KEYS):
            x = index * (width + gap)
            metric = _find(self._quality, key)
            number = _decimal(metric.value) if metric is not None else None
            if number is None:
                accent, fill, text = _MUTED, _SURFACE_SOFT, "—"
            elif number == 0:
                accent, fill, text = _GREEN, _GREEN_TINT, "0"
            else:
                accent, fill, text = (
                    _ORANGE,
                    colors.HexColor(theme.WARNING_HEX),
                    _number_br(number, 0) or (metric.value if metric else "?"),
                )
            canvas.setFillColor(fill)
            canvas.setStrokeColor(_BORDER)
            canvas.setLineWidth(0.6)
            canvas.roundRect(x, 0, width, self._height, 2 * mm, stroke=1, fill=1)
            canvas.setFillColor(accent)
            canvas.setFont(_BOLD, 15)
            canvas.drawString(x + 4 * mm, self._height / 2 - 2.2 * mm, text)
            canvas.setFillColor(_INK)
            canvas.setFont(_BOLD, 7)
            label_x = x + 4 * mm + stringWidth(text, _BOLD, 15) + 3 * mm
            canvas.drawString(label_x, self._height / 2 + 0.6 * mm, label)
            canvas.setFillColor(_MUTED)
            canvas.setFont(_REGULAR, 6.4)
            canvas.drawString(label_x, self._height / 2 - 2.6 * mm, "no ciclo")


class _HistoryBar(Flowable):
    """Barra horizontal proporcional à maior produção da janela exibida."""

    _HEIGHT = 3.6 * mm

    def __init__(self, fraction: float | None, *, highlight: bool) -> None:
        super().__init__()
        self._fraction = fraction
        self._highlight = highlight
        self._width = 60 * mm

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self._width = availWidth
        return availWidth, self._HEIGHT

    def draw(self) -> None:
        canvas = self.canv
        radius = self._HEIGHT / 2
        canvas.setFillColor(_TRACK)
        canvas.roundRect(0, 0, self._width, self._HEIGHT, radius, stroke=0, fill=1)
        if self._fraction is None or self._fraction <= 0:
            return
        width = max(self._HEIGHT, self._width * min(self._fraction, 1.0))
        canvas.setFillColor(_GREEN if self._highlight else _NAVY_SOFT)
        canvas.roundRect(0, 0, width, self._HEIGHT, radius, stroke=0, fill=1)
