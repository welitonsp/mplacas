"""Shared PDF geometry, color tokens and paragraph styles."""

from __future__ import annotations

from typing import Final

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm

from mplacas.reports.export import theme

_PAGE_WIDTH, _PAGE_HEIGHT = A4
_MARGIN_X: Final = 16 * mm
# O Frame do SimpleDocTemplate tem 6 pt de padding em cada lado: a largura útil
# real é menor que a área entre margens. Tudo (tabelas, cartões, réguas do
# cabeçalho/rodapé) usa estas medidas para alinhar na mesma coluna.
_FRAME_PADDING: Final = 6
_CONTENT_LEFT: Final = _MARGIN_X + _FRAME_PADDING
_CONTENT_RIGHT: Final = _PAGE_WIDTH - _MARGIN_X - _FRAME_PADDING
_CONTENT_WIDTH: Final = _CONTENT_RIGHT - _CONTENT_LEFT

_REGULAR: Final = "Helvetica"
_BOLD: Final = "Helvetica-Bold"

_GREEN = colors.HexColor(theme.REPORT_GREEN_HEX)
_GREEN_TINT = colors.HexColor(theme.REPORT_GREEN_TINT_HEX)
_NAVY = colors.HexColor(theme.REPORT_NAVY_HEX)
_NAVY_SOFT = colors.HexColor(theme.REPORT_NAVY_SOFT_HEX)
_INK = colors.HexColor(theme.REPORT_INK_HEX)
_MUTED = colors.HexColor(theme.REPORT_MUTED_HEX)
_SURFACE = colors.HexColor(theme.REPORT_SURFACE_HEX)
_SURFACE_SOFT = colors.HexColor(theme.REPORT_SURFACE_SOFT_HEX)
_BORDER = colors.HexColor(theme.REPORT_BORDER_HEX)
_TRACK = colors.HexColor(theme.REPORT_TRACK_HEX)
_ORANGE = colors.HexColor(theme.REPORT_ORANGE_HEX)
_RED = colors.HexColor(theme.REPORT_RED_HEX)
_WHITE = colors.white


def _styles() -> dict[str, ParagraphStyle]:
    return {
        "brand": ParagraphStyle(
            "MplacasBrand", fontName=_BOLD, fontSize=20, leading=22, textColor=_NAVY
        ),
        "doc_title": ParagraphStyle(
            "MplacasDocTitle",
            fontName=_BOLD,
            fontSize=12.5,
            leading=15,
            textColor=_NAVY,
            alignment=TA_RIGHT,
        ),
        "notice": ParagraphStyle(
            "MplacasNotice",
            fontName=_REGULAR,
            fontSize=7.5,
            leading=10,
            textColor=_MUTED,
        ),
        "id_label": ParagraphStyle(
            "MplacasIdLabel",
            fontName=_BOLD,
            fontSize=6.3,
            leading=8,
            textColor=_MUTED,
        ),
        "id_value": ParagraphStyle(
            "MplacasIdValue",
            fontName=_BOLD,
            fontSize=9,
            leading=11.5,
            textColor=_INK,
        ),
        "id_value_small": ParagraphStyle(
            "MplacasIdValueSmall",
            fontName=_REGULAR,
            fontSize=7.4,
            leading=9.5,
            textColor=_INK,
        ),
        "section": ParagraphStyle(
            "MplacasSection",
            fontName=_BOLD,
            fontSize=9.3,
            leading=11,
            textColor=_NAVY,
        ),
        "section_note": ParagraphStyle(
            "MplacasSectionNote",
            fontName=_REGULAR,
            fontSize=6.8,
            leading=9,
            textColor=_MUTED,
            alignment=TA_RIGHT,
        ),
        "headline": ParagraphStyle(
            "MplacasHeadline",
            fontName=_REGULAR,
            fontSize=9.6,
            leading=13.5,
            textColor=_INK,
        ),
        "body": ParagraphStyle(
            "MplacasBody",
            fontName=_REGULAR,
            fontSize=8.4,
            leading=11.5,
            textColor=_INK,
            alignment=TA_LEFT,
        ),
        "caption": ParagraphStyle(
            "MplacasCaption",
            fontName=_REGULAR,
            fontSize=7.2,
            leading=9.5,
            textColor=_MUTED,
        ),
        "card_kicker": ParagraphStyle(
            "MplacasCardKicker",
            fontName=_BOLD,
            fontSize=6.5,
            leading=8.5,
            textColor=_MUTED,
        ),
        "card_title": ParagraphStyle(
            "MplacasCardTitle",
            fontName=_BOLD,
            fontSize=8.8,
            leading=11.5,
            textColor=_INK,
        ),
        "table_header": ParagraphStyle(
            "MplacasTableHeader",
            fontName=_BOLD,
            fontSize=6.8,
            leading=8.5,
            textColor=_WHITE,
        ),
        "table_cell": ParagraphStyle(
            "MplacasTableCell",
            fontName=_REGULAR,
            fontSize=7.5,
            leading=9.5,
            textColor=_INK,
            wordWrap="CJK",
        ),
        "table_cell_strong": ParagraphStyle(
            "MplacasTableCellStrong",
            fontName=_BOLD,
            fontSize=7.5,
            leading=9.5,
            textColor=_NAVY,
            wordWrap="CJK",
        ),
    }
