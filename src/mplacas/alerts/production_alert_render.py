"""Pure HTML formatting, fingerprint and severity for production alerts."""

from __future__ import annotations

import html
from decimal import ROUND_HALF_UP, Decimal

from mplacas.alerts.models import AlertSeverity
from mplacas.intelligence.integrity import DeviceDayQuality
from mplacas.alerts.production_alert_policy import (
    HIGH_CLOUD_COVER_PERCENT,
    RENDIMENTO_NORMAL_THRESHOLD,
    ProductionAlertAssessment,
    ProductionAlertContent,
    ProductionAlertMetrics,
    ProductionAlertReason,
)

DASHBOARD_URL = "https://mplacas-frontend.pages.dev/dashboard"


def render_production_alert(
    metrics: ProductionAlertMetrics,
    assessment: ProductionAlertAssessment,
    *,
    consecutive_days: int,
    dashboard_url: str = DASHBOARD_URL,
) -> ProductionAlertContent:
    """Render `metrics`/`assessment` into the HTML message, pure of I/O.

    `consecutive_days` must count the target day itself, so `1` means "first
    day this happened" and `2+` triggers the 🚨 escalation.
    """
    if assessment.reason is ProductionAlertReason.NONE:
        raise ValueError("cannot render a message for a non-alerting assessment")
    if consecutive_days < 1:
        raise ValueError("consecutive_days must count the target day itself (>= 1)")

    partial = assessment.reason == ProductionAlertReason.PARTIAL_TELEMETRY
    escalated = consecutive_days >= 2 and not partial
    icon = "🚨" if escalated else "⚠️"
    severity = AlertSeverity.CRITICAL if escalated else AlertSeverity.WARNING

    title = _title(assessment.reason, escalated, consecutive_days)
    lines: list[str] = [f"{icon} {html.escape(title)}"]
    lines.append("")
    lines.append(f"     <b>{_format_number(metrics.production_kwh, 1)} kWh</b>")
    if partial:
        lines.append("     Subtotal registrado; produção total não confirmada.")
        lines.extend(_telemetry_lines(metrics))
        lines.append("\nVerifique a coleta dos dados antes de avaliar o equipamento.")
        return ProductionAlertContent(
            text="\n".join(lines),
            reply_markup={"inline_keyboard": [[{"text": "Abrir painel", "url": dashboard_url}]]},
            severity=AlertSeverity.WARNING,
            fingerprint=_fingerprint(metrics, assessment, 1),
        )
    if metrics.expected_daily_production_kwh > 0:
        percent = (
            metrics.production_kwh / metrics.expected_daily_production_kwh * Decimal(100)
        )
        lines.append(f"     {_format_number(percent, 0)}% do esperado ▼")
    lines.append("")

    climate_lines = _climate_lines(metrics, assessment)
    if climate_lines:
        lines.extend(climate_lines)
        lines.append("")

    yield_lines = _yield_lines(metrics, assessment)
    if yield_lines:
        lines.extend(yield_lines)
        lines.append("")

    device_lines = _device_lines(assessment)
    if device_lines:
        lines.extend(device_lines)
        lines.append("")

    lines.append(html.escape(_closing_line(assessment.reason, escalated, consecutive_days)))

    while lines and lines[-1] == "":
        lines.pop()

    text = "\n".join(lines)
    reply_markup = {"inline_keyboard": [[{"text": "Abrir painel", "url": dashboard_url}]]}
    fingerprint = _fingerprint(metrics, assessment, consecutive_days)
    return ProductionAlertContent(
        text=text, reply_markup=reply_markup, severity=severity, fingerprint=fingerprint
    )


def _fingerprint(
    metrics: ProductionAlertMetrics,
    assessment: ProductionAlertAssessment,
    consecutive_days: int,
) -> str:
    escalation_stage = "escalated" if consecutive_days >= 2 else "first"
    return (
        f"production:{metrics.plant_id}:{metrics.target_date.isoformat()}:"
        f"{assessment.reason.value}:{escalation_stage}"
    )


# --- Rendering helpers -------------------------------------------------------


def _title(reason: ProductionAlertReason, escalated: bool, consecutive_days: int) -> str:
    suffix = f" — {consecutive_days}º dia seguido" if escalated else " ontem"
    if reason is ProductionAlertReason.PARTIAL_TELEMETRY:
        return "Dados de geração incompletos ontem"
    if reason is ProductionAlertReason.REAL_DROP_SINGLE:
        return f"Um inversor rendendo abaixo do normal{suffix}"
    if reason is ProductionAlertReason.LOW_SUN_AND_LOW_YIELD:
        return f"Pouco sol e rendimento abaixo do normal{suffix}"
    if reason is ProductionAlertReason.UNEXPLAINED_LOW_PRODUCTION:
        return f"Produção abaixo do esperado{suffix}"
    return f"Queda de rendimento{suffix}"


def _telemetry_lines(metrics: ProductionAlertMetrics) -> list[str]:
    quality = metrics.telemetry_quality
    if quality is None:
        return []
    labels = {
        DeviceDayQuality.MISSING: "sem dados",
        DeviceDayQuality.UNAVAILABLE: "dados indisponíveis",
        DeviceDayQuality.INVALID: "dados inválidos",
        DeviceDayQuality.DUPLICATE: "dados duplicados",
        DeviceDayQuality.INCOMPLETE: "dados incompletos",
        DeviceDayQuality.PROVISIONAL: "dados provisórios",
    }
    serials = {device.device_id: device.serial_number for device in metrics.devices}
    lines = [
        f"  {html.escape(serials.get(entry.device_id, str(entry.device_id)))}: "
        f"{labels[entry.quality]}"
        for entry in quality.expected if entry.quality in labels
    ]
    if quality.unexpected:
        lines.append("Há leituras fora da vigência esperada.")
    return lines


def _climate_lines(
    metrics: ProductionAlertMetrics, assessment: ProductionAlertAssessment
) -> list[str]:
    irradiation = metrics.irradiation_kwh_m2
    if irradiation is None:
        return []

    if assessment.low_irradiation:
        # The day was actually classified as low-sun by `is_low_irradiation`
        # (see module docstring rule 1) — always say so honestly, even when
        # the alerting reason ended up being a per-device drop rather than
        # the weather itself (see `assess_production_alert`).
        line = f"Pouco sol ontem ({_format_number(irradiation, 2)} kWh/m²)."
        return [line]

    cloud_cover = metrics.cloud_cover_percent
    contradicts_weather = cloud_cover is not None and cloud_cover > HIGH_CLOUD_COVER_PERCENT
    if contradicts_weather:
        # Rule 2 (see module docstring): never show a cloud number that
        # would look like a false excuse for a real equipment problem.
        return [
            f"O sol chegou normal ({_format_number(irradiation, 2)} kWh/m²).",
            "A queda não foi o tempo.",
        ]

    if cloud_cover is not None:
        sky_label = "Céu limpo" if cloud_cover <= 20 else "Parcialmente nublado"
        return [
            f"{sky_label} ({_format_number(cloud_cover, 0)}% de nuvens, "
            f"{_format_number(irradiation, 2)} kWh/m²)."
        ]

    return [f"O sol chegou normal ({_format_number(irradiation, 2)} kWh/m²)."]


def _yield_lines(
    metrics: ProductionAlertMetrics,
    assessment: ProductionAlertAssessment,
    *,
    rendimento_normal_threshold: Decimal = RENDIMENTO_NORMAL_THRESHOLD,
) -> list[str]:
    if assessment.reason not in (
        ProductionAlertReason.REAL_DROP_SET,
        ProductionAlertReason.REAL_DROP_SINGLE,
        ProductionAlertReason.LOW_SUN_AND_LOW_YIELD,
    ):
        return []
    if (
        metrics.rendimento is None
        or metrics.rendimento_median is None
        or metrics.rendimento_median <= 0
    ):
        return []
    relative = metrics.rendimento / metrics.rendimento_median
    # Must match the threshold `assess_production_alert` actually used to
    # call the plant-level rendimento "normal" — otherwise a day the
    # decision tree classified as normal (e.g. relative 0.90, alerting only
    # because one inverter dropped) renders a plant-wide "abaixo do normal"
    # line that contradicts the assessment.
    if relative >= rendimento_normal_threshold:
        return []
    drop_percent = (Decimal(1) - relative) * Decimal(100)
    return [f"Rendimento {_format_number(drop_percent, 0)}% abaixo do normal desta usina."]


def _device_lines(assessment: ProductionAlertAssessment) -> list[str]:
    if assessment.reason is ProductionAlertReason.UNEXPLAINED_LOW_PRODUCTION:
        return [
            f"  {html.escape(device.device.serial_number)}   sem dados hoje"
            for device in assessment.devices if device.device.production_kwh is None
        ]
    if assessment.reason not in (
        ProductionAlertReason.REAL_DROP_SET,
        ProductionAlertReason.REAL_DROP_SINGLE,
    ):
        return []
    if not assessment.devices:
        return []

    lines: list[str] = []
    for device in assessment.devices:
        serial = html.escape(device.device.serial_number)
        if device.device.production_kwh is None:
            # Lost communication for the whole day — never invent a kWh
            # figure that was not measured (see `DeviceProductionMetrics`).
            lines.append(f"  {serial}   sem dados hoje")
            continue
        production = _format_number(device.device.production_kwh, 1)
        if device.relative_to_own_median is None:
            status = "sem histórico"
        elif device.dropped:
            drop_percent = (Decimal(1) - device.relative_to_own_median) * Decimal(100)
            status = f"−{_format_number(drop_percent, 0)}% ▼"
        else:
            status = "normal"
        lines.append(f"  {serial}   {production} kWh   {status}")
    lines.append("")

    dropped = [device for device in assessment.devices if device.dropped]
    total = len(assessment.devices)
    if assessment.reason is ProductionAlertReason.REAL_DROP_SINGLE:
        lines.append(
            "Só um inversor caiu — padrão de falha de equipamento ou sombra "
            "localizada, não sujeira geral. Vale acionar a assistência."
        )
    elif total == 1:
        lines.append(
            "O único inversor caiu, o que aponta para sujeira ou sombra sobre "
            "o conjunto — não falha de equipamento."
        )
    else:
        drop_percents = [
            (Decimal(1) - device.relative_to_own_median) * Decimal(100)
            for device in dropped
            if device.relative_to_own_median is not None
        ]
        magnitude = (
            f" (−{_format_number(max(drop_percents), 0)}% cada)" if drop_percents else ""
        )
        lines.append(
            f"Os {total} inversores caíram junto{magnitude}, o que aponta para "
            "sujeira ou sombra sobre o conjunto — não falha de equipamento."
        )
    return lines


def _closing_line(reason: ProductionAlertReason, escalated: bool, consecutive_days: int) -> str:
    if reason is ProductionAlertReason.REAL_DROP_SINGLE:
        # The device breakdown already closes with an explicit call to
        # action, so keep this short and only add urgency once escalated.
        if escalated:
            return f"Já são {consecutive_days} dias seguidos — vale agir hoje."
        return "Se repetir amanhã, vale olhar os painéis."
    if escalated:
        return f"Já são {consecutive_days} dias seguidos — vale investigar hoje."
    return "Se repetir amanhã, vale olhar os painéis."


def _format_number(value: Decimal, decimals: int) -> str:
    quantum = Decimal(1).scaleb(-decimals)
    rounded = value.quantize(quantum, rounding=ROUND_HALF_UP)
    text = f"{rounded:,.{decimals}f}"
    text = text.replace(",", "\0").replace(".", ",").replace("\0", ".")
    return text
