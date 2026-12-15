from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from mplacas.alerts.models import AlertCandidate, AlertSeverity
from mplacas.messaging.format import (
    format_kwh,
    format_percent,
    format_reference_month,
    format_short_date,
)
from mplacas.intelligence.anomaly_engine import AnomalyLevel
from mplacas.intelligence.anomaly_service import PersistedAnomalySummary
from mplacas.intelligence.executive_service import ExecutiveEnergyDashboard, ExecutiveStatus


def _executive_severity(status: ExecutiveStatus) -> AlertSeverity:
    return {
        ExecutiveStatus.HEALTHY: AlertSeverity.INFO,
        ExecutiveStatus.ATTENTION: AlertSeverity.WARNING,
        ExecutiveStatus.CRITICAL: AlertSeverity.CRITICAL,
    }[status]


def _anomaly_severity(level: AnomalyLevel) -> AlertSeverity:
    # ATTENTION vira INFO de propósito: é o nível de "pouco sol explica a
    # queda", "dados do dia incompletos" e desvios pequenos. Isso já aparece
    # no resumo diário; mandar um alerta à parte só repete o resumo e treina
    # o cliente a ignorar o Telegram (o motor já documenta que ATTENTION
    # "não levanta alerta sozinho", E-05). Alerta separado fica para ANOMALY
    # e CRITICAL, que pedem ação.
    return {
        AnomalyLevel.NORMAL: AlertSeverity.INFO,
        AnomalyLevel.ATTENTION: AlertSeverity.INFO,
        AnomalyLevel.ANOMALY: AlertSeverity.WARNING,
        AnomalyLevel.CRITICAL: AlertSeverity.CRITICAL,
    }[level]


#: Texto para o cliente por código de diagnóstico: (título, próximo passo).
#: O fato com os números é montado em `_anomaly_fact`.
_ANOMALY_COPY: dict[str, tuple[str, str]] = {
    "LOW_PRODUCTION_NOT_EXPLAINED_BY_LOW_IRRADIATION": (
        "Produção abaixo do esperado",
        "Confira no painel se o inversor está ligado e conectado. Se a queda "
        "continuar, chame a assistência técnica.",
    ),
    "LOW_PRODUCTION_WITHOUT_CLIMATE_CONTEXT": (
        "Produção abaixo do esperado",
        "Confira no painel se o inversor está ligado e conectado.",
    ),
    "LOW_PRODUCTION_WITH_LOW_IRRADIATION": (
        "Pouco sol, produção menor",
        "Nada a fazer agora. O Mplacas avisa se a queda continuar com sol normal.",
    ),
    "INCOMPLETE_INPUT_DATA": (
        "Dados do dia incompletos",
        "Nada a fazer agora. O Mplacas busca as leituras de novo no próximo ciclo.",
    ),
    "EXPECTED_PRODUCTION_UNAVAILABLE": (
        "Produção esperada ainda indisponível",
        "Nada a fazer agora. A comparação aparece quando houver histórico suficiente.",
    ),
    "PERFORMANCE_WITHIN_EXPECTED_RANGE": (
        "Produção dentro do esperado",
        "Nada a fazer.",
    ),
}


def executive_alert_candidate(
    dashboard: ExecutiveEnergyDashboard,
    *,
    occurred_at: datetime | None = None,
    plant_name: str | None = None,
) -> AlertCandidate:
    cycle = dashboard.current_cycle
    action = dashboard.priority_actions[0] if dashboard.priority_actions else (
        "Acompanhe os indicadores da conta no painel."
    )
    month = format_reference_month(cycle.reference_month)
    score = cycle.intelligence.health_score
    if dashboard.status is ExecutiveStatus.CRITICAL:
        title = f"A conta de {month} precisa de ação"
    elif dashboard.status is ExecutiveStatus.ATTENTION:
        title = f"A conta de {month} pede atenção"
    else:
        title = f"A conta de {month} está dentro do esperado"
    return AlertCandidate(
        fingerprint=(
            f"executive:{dashboard.plant_id}:{cycle.bill_id}:{dashboard.status.value}"
        ),
        severity=_executive_severity(dashboard.status),
        title=title,
        message=f"Índice de saúde da usina neste ciclo: {score} de 100.",
        recommended_action=action,
        occurred_at=occurred_at or datetime.now(UTC),
        plant_name=plant_name,
    )


def anomaly_alert_candidate(
    summary: PersistedAnomalySummary,
    *,
    occurred_at: datetime | None = None,
    plant_name: str | None = None,
) -> AlertCandidate:
    severity_order = {
        AnomalyLevel.NORMAL: 0,
        AnomalyLevel.ATTENTION: 1,
        AnomalyLevel.ANOMALY: 2,
        AnomalyLevel.CRITICAL: 3,
    }
    worst_level = summary.worst_level
    if worst_level is None:
        raise ValueError("anomaly summary has no worst_level to build an alert from")
    assessed_daily = [
        (item, item.assessment) for item in summary.daily if item.assessment is not None
    ]
    if not assessed_daily:
        raise ValueError("anomaly summary has no assessed days to build an alert from")
    representative, representative_assessment = max(
        assessed_daily,
        key=lambda pair: severity_order[pair[1].level],
    )
    if not representative_assessment.diagnostics:
        raise ValueError("anomaly assessment has no diagnostics to build an alert from")
    diagnostic = representative_assessment.diagnostics[0]
    title, action = _ANOMALY_COPY.get(
        diagnostic.code, ("Produção fora do esperado", diagnostic.recommended_action)
    )
    message = _anomaly_fact(
        diagnostic.code,
        day=representative.observation_date,
        actual_kwh=representative.actual_production_kwh,
        expected_kwh=representative.expected_production_kwh,
        deviation_percent=representative_assessment.deviation_percent,
        fallback=diagnostic.message,
    )
    streak = summary.current_streak_days
    if streak >= 2:
        message = f"{message} Já são {streak} dias seguidos."
    return AlertCandidate(
        fingerprint=(
            f"anomaly:{summary.plant_id}:{summary.end_date}:"
            f"{worst_level.value}:{summary.current_streak_days}"
        ),
        severity=_anomaly_severity(worst_level),
        title=title,
        message=message,
        recommended_action=action,
        occurred_at=occurred_at or datetime.now(UTC),
        plant_name=plant_name,
    )


def _anomaly_fact(
    code: str,
    *,
    day: date,
    actual_kwh: Decimal | None,
    expected_kwh: Decimal | None,
    deviation_percent: Decimal | None,
    fallback: str,
) -> str:
    """A frase com os números do dia, sem jargão (irradiação, linha de base...)."""
    if actual_kwh is None or expected_kwh is None or deviation_percent is None:
        return fallback
    when = f"Em {format_short_date(day)}"
    below = format_percent(abs(deviation_percent))
    base = (
        f"{when} a usina gerou {format_kwh(actual_kwh)}, {below} abaixo do "
        f"esperado ({format_kwh(expected_kwh)})."
    )
    if code == "LOW_PRODUCTION_NOT_EXPLAINED_BY_LOW_IRRADIATION":
        return f"{base} O sol foi normal, então o tempo não explica a queda."
    if code == "LOW_PRODUCTION_WITHOUT_CLIMATE_CONTEXT":
        return f"{base} Ainda não há dados de sol desse dia para saber se foi o tempo."
    if code == "LOW_PRODUCTION_WITH_LOW_IRRADIATION":
        return f"{base} Foi um dia de pouco sol."
    return fallback


def build_alert_candidates(
    *,
    executive: ExecutiveEnergyDashboard | None,
    anomalies: PersistedAnomalySummary | None,
    occurred_at: datetime | None = None,
    plant_name: str | None = None,
) -> tuple[AlertCandidate, ...]:
    candidates: list[AlertCandidate] = []
    if executive is not None:
        candidates.append(
            executive_alert_candidate(
                executive, occurred_at=occurred_at, plant_name=plant_name
            )
        )
    if anomalies is not None and anomalies.worst_level is not None:
        candidates.append(
            anomaly_alert_candidate(
                anomalies, occurred_at=occurred_at, plant_name=plant_name
            )
        )
    return tuple(candidates)
