"""PDF do relatório mensal.

Renderiza o snapshot auditado (:class:`MonthlyEnergyReport`) sem recalcular
nenhum indicador: tudo o que aparece aqui é um valor já persistido, apenas
formatado para leitura (separador decimal, unidade, rótulo em português). As
barras de divisão de energia desenham proporções visuais entre valores do
próprio snapshot e não exibem percentuais derivados.

Linguagem visual (2026-10): cabeçalho com régua marinho, bloco de
identificação, seções numeradas com barra lateral, cartões de número grande e
um anexo de auditoria com os valores exatos, a natureza e a fonte de cada
indicador.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Sequence
from typing import Any, Final

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from mplacas.reports.contract import (
    MonthlyEnergyReport,
    ReportDiagnostic,
    ReportMetric,
)
from mplacas.reports.lineage_codec import lineage_rows
from mplacas.reports.export import theme
from mplacas.reports.export.pdf_style import (
    _PAGE_WIDTH as _PAGE_WIDTH,
    _PAGE_HEIGHT as _PAGE_HEIGHT,
    _MARGIN_X as _MARGIN_X,
    _FRAME_PADDING as _FRAME_PADDING,
    _CONTENT_LEFT as _CONTENT_LEFT,
    _CONTENT_RIGHT as _CONTENT_RIGHT,
    _CONTENT_WIDTH as _CONTENT_WIDTH,
    _REGULAR as _REGULAR,
    _BOLD as _BOLD,
    _GREEN as _GREEN,
    _GREEN_TINT as _GREEN_TINT,
    _NAVY as _NAVY,
    _NAVY_SOFT as _NAVY_SOFT,
    _INK as _INK,
    _MUTED as _MUTED,
    _SURFACE as _SURFACE,
    _SURFACE_SOFT as _SURFACE_SOFT,
    _BORDER as _BORDER,
    _TRACK as _TRACK,
    _ORANGE as _ORANGE,
    _RED as _RED,
    _WHITE as _WHITE,
    _styles as _styles,
)
from mplacas.reports.export.pdf_formatting import (
    _MONTHS_PT as _MONTHS_PT,
    _MAX_BLOCK_CHARS as _MAX_BLOCK_CHARS,
    _winansi as _winansi,
    _safe_text as _safe_text,
    _clip as _clip,
    _decimal as _decimal,
    _places as _places,
    _number_br as _number_br,
    _signed_br as _signed_br,
    _month_label as _month_label,
    _find as _find,
    _format_value as _format_value,
    _format_metric as _format_metric,
)
from mplacas.reports.export.pdf_components import (
    _Kpi as _Kpi,
    _fit_font_size as _fit_font_size,
    _KpiRow as _KpiRow,
    _Segment as _Segment,
    _Split as _Split,
    _SplitBars as _SplitBars,
    _Pill as _Pill,
    _QualityRow as _QualityRow,
    _HistoryBar as _HistoryBar,
)

PDF_MEDIA_TYPE: Final = "application/pdf"

_STATUS_LABELS: Final = {
    "HEALTHY": ("Saudável", _GREEN),
    "ATTENTION": ("Atenção", _ORANGE),
    "CRITICAL": ("Crítico", _RED),
}

_SEVERITY_LABELS: Final = {
    "critical": ("Crítico", _RED, colors.HexColor(theme.CRITICAL_HEX)),
    "warning": ("Atenção", _ORANGE, colors.HexColor(theme.WARNING_HEX)),
    "healthy": ("Saudável", _GREEN, _GREEN_TINT),
    "info": ("Informativo", _NAVY, _SURFACE),
}

_NATURE_LABELS: Final = {
    "MEASURED": "Medido",
    "MEASURED_AGGREGATE": "Medido (soma diária)",
    "CALCULATED": "Calculado",
    "CALCULATED_SCORE": "Pontuação calculada",
    "QUALITY_COUNT": "Contagem de qualidade",
    "UNAVAILABILITY_REASON": "Motivo de indisponibilidade",
    "ASSUMPTION": "Premissa do cálculo",
    "ESTIMATED": "Estimado",
}

_SOURCE_LABELS: Final = {
    "DAILY_ENERGY_AGGREGATE": "Leituras diárias do inversor",
    "UTILITY_BILL_CONFIRMED": "Fatura confirmada",
    "MPLACAS_DETERMINISTIC_ENGINE": "Motor determinístico MPlacas",
}

_UNAVAILABILITY_LABELS: Final = {
    "TARIFF_NOT_AVAILABLE": "a fatura confirmada não registra a tarifa com impostos por kWh",
    "NO_CONSUMPTION_DATA": "o consumo total estimado do ciclo é zero",
}

_DIRECTION_LABELS: Final = {
    "UP": "Alta",
    "DOWN": "Queda",
    "STABLE": "Estável",
    "DELTA": "Variação",
}

_TREND_UNIT_LABELS: Final = {
    "percentage_points": "p.p.",
    "score_points": "pontos",
}

_AUDIT_UNIT_LABELS: Final = {
    "days": "dias",
    "score_0_100": "(escala 0–100)",
}


# ---------------------------------------------------------------------------
# Formatação (apresentação apenas — nenhum valor novo é calculado)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Estilos
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Componentes desenhados
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Blocos de layout
# ---------------------------------------------------------------------------


def _header(styles: dict[str, ParagraphStyle]) -> Table:
    table = Table(
        [
            [
                Paragraph(
                    f'M<font color="{theme.REPORT_GREEN_HEX}">Placas</font>', styles["brand"]
                ),
                Paragraph("RELATÓRIO MENSAL DE ENERGIA", styles["doc_title"]),
            ]
        ],
        colWidths=[_CONTENT_WIDTH * 0.4, _CONTENT_WIDTH * 0.6],
    )
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LINEBELOW", (0, 0), (-1, 0), 1.6, _NAVY),
            ]
        )
    )
    return table


def _id_cell(
    label: str, value: str, style: ParagraphStyle, styles: dict[str, ParagraphStyle]
) -> list[Paragraph]:
    return [Paragraph(_safe_text(label), styles["id_label"]), Paragraph(value, style)]


def _identification(report: MonthlyEnergyReport, styles: dict[str, ParagraphStyle]) -> Table:
    status_label, status_color = _STATUS_LABELS.get(report.status.upper(), (report.status, _NAVY))
    status_html = (
        f'<font color="{status_color.hexval().replace("0x", "#")}">•</font> '
        f"{_safe_text(status_label)}"
    )
    cycle_html = (
        f"{_safe_text(_month_label(report.reference_month))} "
        f'<font name="{_REGULAR}" color="{theme.REPORT_MUTED_HEX}">'
        f"({_safe_text(report.reference_month)})</font>"
    )
    half = _CONTENT_WIDTH / 2
    table = Table(
        [
            [
                _id_cell("CICLO DE REFERÊNCIA", cycle_html, styles["id_value"], styles),
                _id_cell("SITUAÇÃO DO CICLO", status_html, styles["id_value"], styles),
            ],
            [
                _id_cell("USINA", _safe_text(report.plant_id), styles["id_value_small"], styles),
                _id_cell("FATURA", _safe_text(report.bill_id), styles["id_value_small"], styles),
            ],
        ],
        colWidths=[half, half],
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), _SURFACE_SOFT),
                ("BOX", (0, 0), (-1, -1), 0.7, _BORDER),
                ("LINEBELOW", (0, 0), (-1, 0), 0.5, _BORDER),
                ("ROUNDEDCORNERS", [5, 5, 5, 5]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
                ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def _section(number: int, title: str, styles: dict[str, ParagraphStyle], note: str = "") -> Table:
    table = Table(
        [
            [
                Paragraph(_safe_text(f"{number}. {title.upper()}"), styles["section"]),
                Paragraph(_safe_text(note), styles["section_note"]),
            ]
        ],
        colWidths=[_CONTENT_WIDTH * 0.66, _CONTENT_WIDTH * 0.34],
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), _SURFACE),
                ("LINEBEFORE", (0, 0), (0, 0), 3, _NAVY),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (0, 0), 8),
                ("LEFTPADDING", (1, 0), (1, 0), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
            ]
        )
    )
    table.keepWithNext = True
    return table


def _callout(content: list[Flowable], *, border: Any, background: Any) -> LongTable:
    """Caixa arredondada; um item por linha para poder quebrar entre páginas."""
    table = LongTable([[item] for item in content], colWidths=[_CONTENT_WIDTH], splitByRow=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), background),
                ("BOX", (0, 0), (-1, -1), 0.8, border),
                ("ROUNDEDCORNERS", [5, 5, 5, 5]),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                ("TOPPADDING", (0, 0), (-1, 0), 7),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
            ]
        )
    )
    return table


def _diagnostic_card(diagnostic: ReportDiagnostic, styles: dict[str, ParagraphStyle]) -> Table:
    label, accent, background = _SEVERITY_LABELS[theme.severity_token(diagnostic.severity)]
    accent_hex = accent.hexval().replace("0x", "#")
    table = Table(
        [
            [
                [
                    Paragraph(
                        f'<font color="{accent_hex}">{_safe_text(label.upper())}</font>'
                        f"  ·  {_safe_text(_clip(diagnostic.code, 120))}",
                        styles["card_kicker"],
                    ),
                    Paragraph(_safe_text(_clip(diagnostic.message)), styles["card_title"]),
                    Paragraph(
                        "<b>Ação recomendada:</b> "
                        f"{_safe_text(_clip(diagnostic.recommended_action))}",
                        styles["body"],
                    ),
                ]
            ]
        ],
        colWidths=[_CONTENT_WIDTH],
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), background),
                ("LINEBEFORE", (0, 0), (0, 0), 3, accent),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def _data_table(
    headers: tuple[str, ...],
    rows: list[list[Flowable]],
    *,
    widths: tuple[float, ...],
    styles: dict[str, ParagraphStyle],
    center_columns: tuple[int, ...] = (),
) -> LongTable:
    data: list[list[Flowable]] = [
        [Paragraph(_safe_text(header), styles["table_header"]) for header in headers]
    ]
    data.extend(rows)
    table = LongTable(data, colWidths=list(widths), repeatRows=1, hAlign="LEFT", splitByRow=1)
    commands: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), _NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [_WHITE, _SURFACE_SOFT]),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, _BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, 0), 5),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 5),
        ("TOPPADDING", (0, 1), (-1, -1), 5.5),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 5.5),
    ]
    for column in center_columns:
        commands.append(("ALIGN", (column, 0), (column, -1), "CENTER"))
    table.setStyle(TableStyle(commands))
    return table


def _cell(value: object, styles: dict[str, ParagraphStyle], *, strong: bool = False) -> Paragraph:
    return Paragraph(_safe_text(value), styles["table_cell_strong" if strong else "table_cell"])


# ---------------------------------------------------------------------------
# Seções
# ---------------------------------------------------------------------------


def _energy_section(
    report: MonthlyEnergyReport, styles: dict[str, ParagraphStyle]
) -> list[Flowable]:
    metrics = report.metrics
    savings = _find(metrics, "estimated_savings_brl")
    savings_unavailable = savings is not None and savings.value == ""
    flowables: list[Flowable] = [
        _KpiRow(
            (
                _Kpi(
                    "Produção do ciclo",
                    _format_metric(_find(metrics, "cycle_production_kwh")),
                    "green",
                ),
                _Kpi(
                    "Consumo total estimado",
                    _format_metric(_find(metrics, "estimated_total_consumption_kwh")),
                    "navy",
                ),
                _Kpi(
                    "Economia estimada",
                    _format_metric(savings),
                    "green",
                    unavailable_text="Indisponível" if savings_unavailable else "—",
                ),
            )
        )
    ]
    if savings_unavailable:
        reason = _find(metrics, "savings_unavailable_reason")
        reason_text = (
            _UNAVAILABILITY_LABELS.get(reason.value, reason.value)
            if reason is not None and reason.value
            else "o motivo não foi registrado neste relatório"
        )
        flowables.extend(
            [
                Spacer(1, 1.8 * mm),
                Paragraph(
                    f"Economia não exibida porque {_safe_text(reason_text)} — "
                    "o MPlacas não estima valores sem a base necessária.",
                    styles["caption"],
                ),
            ]
        )

    production = _decimal(_metric_value(metrics, "cycle_production_kwh"))
    injected = _decimal(_metric_value(metrics, "injected_kwh"))
    # Produção vem do inversor e injeção da fatura: quando a injeção supera a
    # produção (descasamento entre medidores), o motor zera o autoconsumo e a
    # barra mostraria mais energia "destinada" do que a produzida. Em vez de
    # desenhar uma partição falsa, omitimos a barra e dizemos por quê.
    production_split_consistent = not (
        production is not None and injected is not None and injected > production
    )
    splits = [
        split
        for split in (
            _split(
                "Destino da produção",
                metrics,
                (
                    (
                        "estimated_self_consumption_kwh",
                        "Consumida na própria casa (estimado)",
                        _GREEN,
                    ),
                    ("injected_kwh", "Injetada na rede", _NAVY),
                ),
            )
            if production_split_consistent
            else None,
            _split(
                "De onde veio o consumo",
                metrics,
                (
                    ("estimated_self_consumption_kwh", "Da própria usina (estimado)", _GREEN),
                    ("imported_kwh", "Importada da rede", _NAVY_SOFT),
                ),
            ),
        )
        if split is not None
    ]
    if splits:
        flowables.extend([Spacer(1, 5 * mm), _SplitBars(splits)])
    if not production_split_consistent:
        flowables.extend(
            [
                Spacer(1, 2 * mm),
                Paragraph(
                    "Destino da produção não desenhado: a energia injetada registrada na "
                    f"fatura ({_safe_text(_format_metric(_find(metrics, 'injected_kwh')))}) "
                    "supera a produção lida do inversor "
                    f"({_safe_text(_format_metric(_find(metrics, 'cycle_production_kwh')))}), "
                    "o que indica diferença de medição entre as duas fontes.",
                    styles["caption"],
                ),
            ]
        )
    return flowables


def _metric_value(metrics: Sequence[ReportMetric], key: str) -> str | None:
    metric = _find(metrics, key)
    return metric.value if metric is not None else None


def _split(
    title: str,
    metrics: Sequence[ReportMetric],
    parts: tuple[tuple[str, str, Any], ...],
) -> _Split | None:
    segments: list[_Segment] = []
    for key, label, color in parts:
        metric = _find(metrics, key)
        if metric is None:
            return None
        number = _decimal(metric.value)
        display = _format_value(metric.value, metric.unit)
        if number is None or number < 0 or display is None:
            return None
        segments.append(_Segment(label, number, display, color))
    return _Split(title, tuple(segments))


def _efficiency_section(report: MonthlyEnergyReport) -> list[Flowable]:
    metrics = report.metrics
    return [
        _KpiRow(
            (
                _Kpi(
                    "Autoconsumo",
                    _format_metric(_find(metrics, "self_consumption_rate_percent")),
                    "navy",
                ),
                _Kpi(
                    "Autossuficiência",
                    _format_metric(_find(metrics, "self_sufficiency_rate_percent")),
                    "navy",
                ),
                _Kpi(
                    "Cobertura por créditos",
                    _format_metric(_find(metrics, "credit_coverage_rate_percent")),
                    "navy",
                ),
                _Kpi("Índice de saúde", _format_metric(_find(metrics, "health_score")), "navy"),
            ),
            height=14 * mm,
            value_size=12.5,
            gap=3 * mm,
        )
    ]


def _actions_block(
    report: MonthlyEnergyReport, styles: dict[str, ParagraphStyle]
) -> list[Flowable]:
    flowables: list[Flowable] = []
    for diagnostic in report.diagnostics:
        flowables.extend([_diagnostic_card(diagnostic, styles), Spacer(1, 2.5 * mm)])
    if report.priority_actions:
        items: list[Flowable] = [Paragraph("<b>Ações prioritárias</b>", styles["card_title"])]
        items.extend(
            Paragraph(f"{index}. {_safe_text(_clip(action))}", styles["body"])
            for index, action in enumerate(report.priority_actions, start=1)
        )
        flowables.append(_callout(items, border=_NAVY, background=_SURFACE_SOFT))
    return flowables


def _trend_block(report: MonthlyEnergyReport, styles: dict[str, ParagraphStyle]) -> list[Flowable]:
    trend = report.trend
    assert trend is not None
    rows: list[list[Flowable]] = []
    for metric in trend.metrics:
        unit = _TREND_UNIT_LABELS.get(metric.unit, metric.unit)
        delta = _decimal(metric.absolute_delta)
        signed_delta = _signed_br(delta, _places(delta)) if delta is not None else None
        delta_text = f"{signed_delta or metric.absolute_delta} {unit}"
        percent = _decimal(metric.percent_delta)
        signed_percent = _signed_br(percent, _places(percent)) if percent is not None else None
        percent_text = (
            f"{signed_percent}%" if signed_percent is not None else (metric.percent_delta or "—")
        )
        rows.append(
            [
                _cell(metric.label, styles, strong=True),
                _cell(delta_text, styles),
                _cell(percent_text, styles),
                (
                    _Pill(_DIRECTION_LABELS[metric.direction], _NAVY_SOFT)
                    if metric.direction in ("UP", "DOWN", "STABLE")
                    else _cell("—", styles)
                ),
            ]
        )
    flowables: list[Flowable] = [
        _data_table(
            ("Indicador", "Variação", "Variação %", "Direção"),
            rows,
            widths=(
                _CONTENT_WIDTH * 0.38,
                _CONTENT_WIDTH * 0.24,
                _CONTENT_WIDTH * 0.18,
                _CONTENT_WIDTH * 0.20,
            ),
            styles=styles,
            center_columns=(3,),
        )
    ]
    for diagnostic in trend.diagnostics:
        flowables.extend([Spacer(1, 2.5 * mm), _diagnostic_card(diagnostic, styles)])
    return flowables


def _audit_unit(unit: str | None, value: str) -> str:
    if unit is None:
        return ""
    if unit == "days" and value == "1":
        return "dia"
    return _AUDIT_UNIT_LABELS.get(unit, unit)


def _audit_rows(
    metrics: Sequence[ReportMetric], styles: dict[str, ParagraphStyle]
) -> list[list[Flowable]]:
    return [
        [
            _cell(metric.label, styles, strong=True),
            _cell(
                (
                    f"{metric.value} {_audit_unit(metric.unit, metric.value)}".strip()
                    if metric.value != ""
                    else "(indisponível)"
                ),
                styles,
            ),
            _cell(_NATURE_LABELS.get(metric.nature, metric.nature), styles),
            _cell(_SOURCE_LABELS.get(metric.source, metric.source), styles),
        ]
        for metric in metrics
    ]


def _audit_block(report: MonthlyEnergyReport, styles: dict[str, ParagraphStyle]) -> list[Flowable]:
    widths = (
        _CONTENT_WIDTH * 0.34,
        _CONTENT_WIDTH * 0.19,
        _CONTENT_WIDTH * 0.23,
        _CONTENT_WIDTH * 0.24,
    )
    headers = ("Indicador", "Valor registrado", "Natureza", "Fonte")
    metadata = (
        ("Mês de referência", report.reference_month),
        ("Situação", report.status),
        ("Usina", str(report.plant_id)),
        ("Fatura", str(report.bill_id)),
        ("Versão do esquema", report.schema_version),
        ("Versão do cálculo", report.calculation_version),
    )
    return [
        Paragraph(
            "Valores exatamente como gravados no relatório deste ciclo, "
            "com a natureza e a origem de cada um.",
            styles["caption"],
        ),
        Spacer(1, 2.5 * mm),
        _data_table(headers, _audit_rows(report.metrics, styles), widths=widths, styles=styles),
        Spacer(1, 3 * mm),
        _data_table(
            ("Qualidade dos dados", "Valor registrado", "Natureza", "Fonte"),
            _audit_rows(report.quality, styles),
            widths=widths,
            styles=styles,
        ),
        Spacer(1, 3 * mm),
        _data_table(
            ("Registro", "Valor"),
            [
                [_cell(label, styles, strong=True), _cell(value, styles)]
                for label, value in metadata
            ],
            widths=(_CONTENT_WIDTH * 0.36, _CONTENT_WIDTH * 0.64),
            styles=styles,
        ),
        *_lineage_block(report, styles),
    ]


def _digest_text(value: str) -> str:
    # A 64-char SHA-256 has no break point; split it in two halves for the
    # table cell. The full value is unchanged in the CSV and XLSX exports.
    if len(value) == 64 and all(char in "0123456789abcdef" for char in value):
        return f"{value[:32]}\n{value[32:]}"
    return value


def _lineage_block(
    report: MonthlyEnergyReport, styles: dict[str, ParagraphStyle]
) -> list[Flowable]:
    """DQ-004: which inputs produced this report. Absent for older reports."""
    if report.lineage is None:
        return []
    return [
        Spacer(1, 3 * mm),
        Paragraph(
            "Linhagem das entradas: identifica os dados exatos que geraram este relatório. "
            "O digest muda se qualquer leitura, irradiação ou tarifa usada mudar.",
            styles["caption"],
        ),
        Spacer(1, 2 * mm),
        _data_table(
            ("Linhagem", "Valor"),
            [
                [_cell(label, styles, strong=True), _cell(_digest_text(value), styles)]
                for _, label, value in lineage_rows(report.lineage)
            ],
            widths=(_CONTENT_WIDTH * 0.46, _CONTENT_WIDTH * 0.54),
            styles=styles,
        ),
    ]


# ---------------------------------------------------------------------------
# Histórico de ciclos (snapshots já gravados — nada é recalculado)
# ---------------------------------------------------------------------------

_QUALITY_KEYS: Final = ("missing_days", "provisional_days", "incomplete_days", "unavailable_days")


def _quality_status(report: MonthlyEnergyReport) -> tuple[str, Any]:
    """Selo de qualidade do ciclo a partir das contagens gravadas, sem somá-las."""
    values = [_decimal(_metric_value(report.quality, key)) for key in _QUALITY_KEYS]
    known = [value for value in values if value is not None]
    if not known:
        return "Sem registro", _MUTED
    if any(value > 0 for value in known):
        return "Com ressalvas", _ORANGE
    if len(known) < len(_QUALITY_KEYS):
        return "Parcial", _NAVY_SOFT
    return "Completa", _GREEN


_HISTORY_LIMIT: Final = 12  # mesmo valor de history_service.DEFAULT_HISTORY_CYCLES


def _month_sort_key(reference_month: str) -> tuple[int, str]:
    """``AAAA-MM`` válido ordena cronologicamente; qualquer outro vai para o fim."""
    year, _, month = reference_month.partition("-")
    valid = year.isdecimal() and month.isdecimal() and len(month) == 2
    return (1 if valid else 0, reference_month)


def _unique_cycles(
    current: MonthlyEnergyReport, history: Sequence[MonthlyEnergyReport]
) -> list[MonthlyEnergyReport]:
    """Um relatório por mês, mais novo primeiro, sempre incluindo o atual."""
    by_month: dict[str, MonthlyEnergyReport] = {}
    for item in history:
        by_month[item.reference_month] = item
    by_month.pop(current.reference_month, None)
    others = sorted(
        by_month.values(), key=lambda r: _month_sort_key(r.reference_month), reverse=True
    )
    return sorted(
        [current, *others[: _HISTORY_LIMIT - 1]],
        key=lambda r: _month_sort_key(r.reference_month),
        reverse=True,
    )


def _history_block(
    current: MonthlyEnergyReport,
    history: Sequence[MonthlyEnergyReport],
    styles: dict[str, ParagraphStyle],
) -> list[Flowable]:
    cycles = _unique_cycles(current, history)
    productions = [
        _decimal(_metric_value(cycle.metrics, "cycle_production_kwh")) for cycle in cycles
    ]
    positive = [value for value in productions if value is not None and value > 0]
    peak = max(positive) if positive else None

    rows: list[list[Flowable]] = []
    for cycle, production in zip(cycles, productions, strict=True):
        is_current = cycle.reference_month == current.reference_month
        fraction = (
            float(production / peak)
            if production is not None and peak is not None and production >= 0
            else None
        )
        label, color = _quality_status(cycle)
        metric = _find(cycle.metrics, "cycle_production_kwh")
        rows.append(
            [
                _cell(_month_label(cycle.reference_month), styles, strong=is_current),
                _HistoryBar(fraction, highlight=is_current),
                _cell(_format_metric(metric) or "—", styles, strong=is_current),
                _Pill(label, color),
            ]
        )

    caption = Paragraph(
        "Produção de cada ciclo com relatório gravado, do mais recente para o mais "
        "antigo. A barra compara os ciclos entre si (a maior produção da lista "
        "ocupa a barra inteira); o ciclo deste relatório aparece em verde.",
        styles["caption"],
    )
    caption.keepWithNext = True
    return [
        caption,
        Spacer(1, 2.5 * mm),
        _data_table(
            ("Ciclo", "Comparativo visual", "Produção", "Qualidade da leitura"),
            rows,
            widths=(
                _CONTENT_WIDTH * 0.20,
                _CONTENT_WIDTH * 0.40,
                _CONTENT_WIDTH * 0.18,
                _CONTENT_WIDTH * 0.22,
            ),
            styles=styles,
            center_columns=(3,),
        ),
    ]


# ---------------------------------------------------------------------------
# Página
# ---------------------------------------------------------------------------


def _page_decorator(report: MonthlyEnergyReport) -> Callable[[Any, Any], None]:
    def draw_page(canvas: Any, document: Any) -> None:
        canvas.saveState()
        canvas.setTitle(f"Mplacas - Relatório mensal {report.reference_month}")
        canvas.setAuthor("Mplacas")
        canvas.setSubject("Relatório mensal auditável de energia")

        if document.page > 1:
            canvas.setFillColor(_NAVY)
            canvas.setFont(_BOLD, 8)
            canvas.drawString(_CONTENT_LEFT, _PAGE_HEIGHT - 12 * mm, "MPlacas")
            canvas.drawRightString(
                _CONTENT_RIGHT,
                _PAGE_HEIGHT - 12 * mm,
                f"RELATÓRIO MENSAL · {_month_label(report.reference_month).upper()}",
            )
            canvas.setStrokeColor(_NAVY)
            canvas.setLineWidth(1)
            canvas.line(
                _CONTENT_LEFT, _PAGE_HEIGHT - 14 * mm, _CONTENT_RIGHT, _PAGE_HEIGHT - 14 * mm
            )

        canvas.setStrokeColor(_BORDER)
        canvas.setLineWidth(0.5)
        canvas.line(_CONTENT_LEFT, 15 * mm, _CONTENT_RIGHT, 15 * mm)
        canvas.setFont(_REGULAR, 7)
        canvas.setFillColor(_MUTED)
        canvas.drawString(
            _CONTENT_LEFT,
            10.5 * mm,
            f"MPlacas  |  esquema {report.schema_version}  |  cálculo {report.calculation_version}",
        )
        canvas.drawRightString(_CONTENT_RIGHT, 10.5 * mm, f"Página {document.page}")
        canvas.restoreState()

    return draw_page


def build_monthly_report_pdf(
    report: MonthlyEnergyReport,
    *,
    history: Sequence[MonthlyEnergyReport] = (),
) -> bytes:
    """Render the audited monthly report without recalculating indicators.

    ``history`` são relatórios de ciclos anteriores já gravados (snapshots);
    quando informado, o PDF ganha a tabela dos últimos 12 ciclos.
    """

    output = io.BytesIO()
    styles = _styles()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=_MARGIN_X,
        leftMargin=_MARGIN_X,
        topMargin=19 * mm,
        bottomMargin=21 * mm,
        title=f"Mplacas - Relatório mensal {report.reference_month}",
        author="Mplacas",
        subject="Relatório mensal auditável de energia",
    )

    number = 0

    def section(title: str, note: str = "") -> Table:
        nonlocal number
        number += 1
        return _section(number, title, styles, note)

    gap = Spacer(1, 3 * mm)
    block_gap = Spacer(1, 6 * mm)
    story: list[Flowable] = [
        _header(styles),
        Spacer(1, 2.5 * mm),
        Paragraph(
            "Exportação auditável: este documento não recalcula indicadores — "
            "mostra os valores gravados no fechamento do ciclo.",
            styles["notice"],
        ),
        Spacer(1, 4 * mm),
        _identification(report, styles),
        block_gap,
        section("Síntese do ciclo"),
        gap,
        _callout(
            [Paragraph(_safe_text(_clip(report.headline)), styles["headline"])],
            border=_BORDER,
            background=_SURFACE_SOFT,
        ),
        block_gap,
        section("Energia do ciclo", "Leituras do inversor e fatura confirmada"),
        gap,
        *_energy_section(report, styles),
        block_gap,
        section("Eficiência e saúde"),
        gap,
        *_efficiency_section(report),
        block_gap,
        KeepTogether(
            [
                section("Qualidade dos dados", "Dias do ciclo com leitura problemática"),
                gap,
                _QualityRow(report.quality),
            ]
        ),
    ]

    if report.diagnostics or report.priority_actions:
        story.extend(
            [block_gap, section("Diagnósticos e ações"), gap, *_actions_block(report, styles)]
        )

    if report.trend is not None:
        story.extend(
            [
                block_gap,
                section(
                    "Tendência entre ciclos",
                    f"De {_month_label(report.trend.previous_reference_month)} para "
                    f"{_month_label(report.trend.current_reference_month)}",
                ),
                gap,
                *_trend_block(report, styles),
            ]
        )

    # Com um só ciclo não há o que comparar: a seção só aparece a partir de dois.
    if len(_unique_cycles(report, history)) >= 2:
        story.extend(
            [
                block_gap,
                section("Histórico dos últimos ciclos", "Até 12 ciclos com relatório gravado"),
                gap,
                *_history_block(report, history, styles),
            ]
        )

    story.extend([block_gap, section("Anexo de auditoria"), gap, *_audit_block(report, styles)])

    decorate = _page_decorator(report)
    document.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return output.getvalue()
