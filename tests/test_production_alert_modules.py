"""Compatibility of the pure alert modules and the orchestration facade."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from mplacas.alerts import production_alert, production_alert_policy, production_alert_render


def test_legacy_alert_contract_is_the_same_object() -> None:
    assert production_alert.ProductionAlertMetrics is production_alert_policy.ProductionAlertMetrics
    assert (
        production_alert.assess_production_alert is production_alert_policy.assess_production_alert
    )
    assert (
        production_alert.render_production_alert is production_alert_render.render_production_alert
    )


def test_pure_alert_decision_and_rendering_without_session() -> None:
    metrics = production_alert_policy.ProductionAlertMetrics(
        plant_id=uuid.uuid4(), target_date=date(2026, 1, 1),
        production_kwh=Decimal("5"), expected_daily_production_kwh=Decimal("20"),
        irradiation_kwh_m2=None, irradiation_median_kwh_m2=None,
        irradiation_sample_days=0, cloud_cover_percent=None, rendimento=None,
        rendimento_median=None, devices=(),
    )
    assessment = production_alert_policy.assess_production_alert(metrics)
    assert assessment.should_alert
    first = production_alert_render.render_production_alert(
        metrics, assessment, consecutive_days=1
    )
    escalated = production_alert_render.render_production_alert(
        metrics, assessment, consecutive_days=2
    )
    assert first.fingerprint != escalated.fingerprint
    assert first.severity != escalated.severity
    assert first.reply_markup == escalated.reply_markup
