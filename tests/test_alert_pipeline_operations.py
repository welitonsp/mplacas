from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

from mplacas.alerts.candidates import (
    anomaly_alert_candidate,
    build_alert_candidates,
    executive_alert_candidate,
)
from mplacas.alerts.models import AlertSeverity
from mplacas.alerts.router import _destination_ref
from mplacas.intelligence.anomaly_engine import (
    AnomalyDiagnostic,
    AnomalyLevel,
    DailyAnomalyAssessment,
)
from mplacas.intelligence.executive_service import ExecutiveStatus


def test_executive_candidate_has_stable_fingerprint_and_action() -> None:
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000021")
    bill_id = uuid.UUID("00000000-0000-0000-0000-000000000120")
    dashboard = SimpleNamespace(
        plant_id=plant_id,
        status=ExecutiveStatus.ATTENTION,
        current_cycle=SimpleNamespace(
            bill_id=bill_id,
            reference_month="2026-11",
            intelligence=SimpleNamespace(health_score=80),
        ),
        priority_actions=("Verificar o desempenho do ciclo.",),
        headline="O ciclo requer acompanhamento.",
    )
    occurred_at = datetime(2026, 7, 13, 12, 0, tzinfo=UTC)

    candidate = executive_alert_candidate(
        dashboard, occurred_at=occurred_at, plant_name="Usina Weliton"
    )

    assert candidate.severity is AlertSeverity.WARNING
    assert candidate.title == "A conta de novembro/2026 pede atenção"
    assert candidate.message == "Índice de saúde da usina neste ciclo: 80 de 100."
    assert candidate.plant_name == "Usina Weliton"
    assert candidate.fingerprint == f"executive:{plant_id}:{bill_id}:ATTENTION"
    assert candidate.recommended_action == "Verificar o desempenho do ciclo."
    assert candidate.occurred_at == occurred_at


def test_anomaly_candidate_uses_worst_diagnostic_and_streak() -> None:
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000021")
    diagnostic = AnomalyDiagnostic(
        code="LOW_PRODUCTION_NOT_EXPLAINED_BY_LOW_IRRADIATION",
        level=AnomalyLevel.CRITICAL,
        message="A produção ficou abaixo do esperado.",
        recommended_action="Verificar o sistema fotovoltaico.",
    )
    assessment = DailyAnomalyAssessment(
        level=AnomalyLevel.CRITICAL,
        deviation_kwh=Decimal("-8.000"),
        deviation_percent=Decimal("-60.0"),
        climate_context_available=True,
        diagnostics=(diagnostic,),
    )
    summary = SimpleNamespace(
        plant_id=plant_id,
        end_date=date(2026, 7, 13),
        worst_level=AnomalyLevel.CRITICAL,
        current_streak_days=3,
        daily=(
            SimpleNamespace(
                observation_date=date(2026, 7, 13),
                actual_production_kwh=Decimal("5.3"),
                expected_production_kwh=Decimal("13.3"),
                assessment=assessment,
            ),
        ),
    )

    candidate = anomaly_alert_candidate(summary)

    assert candidate.severity is AlertSeverity.CRITICAL
    assert candidate.fingerprint == f"anomaly:{plant_id}:2026-07-13:CRITICAL:3"
    assert candidate.title == "Produção abaixo do esperado"
    assert candidate.message == (
        "Em 13/07 a usina gerou 5,3 kWh, 60% abaixo do esperado (13,3 kWh). "
        "O sol foi normal, então o tempo não explica a queda. Já são 3 dias seguidos."
    )
    assert candidate.recommended_action == (
        "Confira no painel se o inversor está ligado e conectado. Se a queda "
        "continuar, chame a assistência técnica."
    )


def test_low_sun_attention_is_info_so_it_is_not_sent_as_a_separate_alert() -> None:
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000021")
    diagnostic = AnomalyDiagnostic(
        code="LOW_PRODUCTION_WITH_LOW_IRRADIATION",
        level=AnomalyLevel.ATTENTION,
        message="A produção ficou abaixo do esperado em um dia de baixa irradiação.",
        recommended_action="Acompanhar os próximos dias antes de atribuir causa técnica.",
    )
    assessment = DailyAnomalyAssessment(
        level=AnomalyLevel.ATTENTION,
        deviation_kwh=Decimal("-3.000"),
        deviation_percent=Decimal("-18.0"),
        climate_context_available=True,
        diagnostics=(diagnostic,),
    )
    summary = SimpleNamespace(
        plant_id=plant_id,
        end_date=date(2026, 12, 13),
        worst_level=AnomalyLevel.ATTENTION,
        current_streak_days=1,
        daily=(
            SimpleNamespace(
                observation_date=date(2026, 12, 13),
                actual_production_kwh=Decimal("14.2"),
                expected_production_kwh=Decimal("17.3"),
                assessment=assessment,
            ),
        ),
    )

    candidate = anomaly_alert_candidate(summary)

    # INFO fica abaixo do mínimo WARNING do envio: some do Telegram e a
    # informação continua no resumo diário.
    assert candidate.severity is AlertSeverity.INFO
    assert candidate.title == "Pouco sol, produção menor"
    assert candidate.message == (
        "Em 13/12 a usina gerou 14,2 kWh, 18% abaixo do esperado (17,3 kWh). "
        "Foi um dia de pouco sol."
    )
    assert candidate.fingerprint == f"anomaly:{plant_id}:2026-12-13:ATTENTION:1"


def test_build_alert_candidates_skips_anomaly_when_worst_level_is_none() -> None:
    """`worst_level=None` (expectation unavailable for the whole window) must
    be a silent skip, mirroring `alerts/operations.py:80-81` — never a
    fabricated severity and never an exception."""
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000021")
    summary = SimpleNamespace(
        plant_id=plant_id,
        end_date=date(2026, 7, 13),
        worst_level=None,
        current_streak_days=0,
        daily=(SimpleNamespace(assessment=None),),
    )

    candidates = build_alert_candidates(executive=None, anomalies=summary)

    assert candidates == ()


def test_destination_reference_is_deterministic_and_does_not_expose_chat_id() -> None:
    chat_id = "synthetic-chat-123"

    first = _destination_ref(chat_id)
    second = _destination_ref(chat_id)

    assert first == second
    assert first.startswith("telegram:")
    assert chat_id not in first
