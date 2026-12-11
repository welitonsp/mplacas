"""Weather-first decision rules and data contracts for production alerts.

No database reads or delivery side effects. See production_alert.py for the
irradiation-first domain contract and historical context.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from mplacas.alerts.models import AlertSeverity
from mplacas.devices.metrics import (
    DEVICE_NORMAL_THRESHOLD,
    DeviceProductionMetrics,
    DeviceYieldAssessment,
    assess_devices,
)
from mplacas.intelligence.integrity import DayCompleteness
from mplacas.intelligence.anomaly_engine import (
    DEFAULT_LOW_IRRADIATION_RELATIVE_THRESHOLD,
    DEFAULT_MINIMUM_IRRADIATION_SAMPLE_DAYS,
    is_low_irradiation,
)


#: A day only counts toward the alert gate when production falls below this
#: fraction of the expected daily production.
PRODUCTION_BELOW_EXPECTED_THRESHOLD = Decimal("0.85")

#: A rendimento (production per unit of irradiation) below this fraction of
#: its historical median is considered a real drop, not noise.
RENDIMENTO_NORMAL_THRESHOLD = Decimal("0.85")

#: Cloud cover above this is described as "nublado" and — when it
#: contradicts a normal irradiation reading — is deliberately omitted from
#: the message instead of being shown as a false excuse (see module
#: docstring, rule 2).
HIGH_CLOUD_COVER_PERCENT = Decimal("60")


class ProductionAlertReason(StrEnum):
    NONE = "NONE"
    LOW_SUN_AND_LOW_YIELD = "LOW_SUN_AND_LOW_YIELD"
    REAL_DROP_SET = "REAL_DROP_SET"
    REAL_DROP_SINGLE = "REAL_DROP_SINGLE"
    UNEXPLAINED_LOW_PRODUCTION = "UNEXPLAINED_LOW_PRODUCTION"
    PARTIAL_TELEMETRY = "PARTIAL_TELEMETRY"


@dataclass(frozen=True, slots=True)
class ProductionAlertMetrics:
    """Pure data assembled for a single day, before any decision or rendering."""

    plant_id: uuid.UUID
    target_date: date
    production_kwh: Decimal
    expected_daily_production_kwh: Decimal
    irradiation_kwh_m2: Decimal | None
    irradiation_median_kwh_m2: Decimal | None
    irradiation_sample_days: int
    cloud_cover_percent: Decimal | None
    rendimento: Decimal | None
    rendimento_median: Decimal | None
    devices: tuple[DeviceProductionMetrics, ...]
    telemetry_quality: DayCompleteness | None = None


@dataclass(frozen=True, slots=True)
class ProductionAlertAssessment:
    should_alert: bool
    reason: ProductionAlertReason
    devices: tuple[DeviceYieldAssessment, ...]
    #: Whether the target day's irradiation was actually classified as low
    #: relative to the local median. Rendering must consult this rather than
    #: infer it from `reason`, since a per-device drop can legitimately be
    #: the alerting reason on a day that was *also* genuinely low-sun (see
    #: `assess_production_alert`) — the climate line must stay honest about
    #: which one actually happened.
    low_irradiation: bool = False


@dataclass(frozen=True, slots=True)
class ProductionAlertContent:
    """A ready-to-send Telegram message: HTML text, inline keyboard and severity."""

    text: str
    reply_markup: dict[str, Any]
    severity: AlertSeverity
    fingerprint: str


def assess_production_alert(
    metrics: ProductionAlertMetrics,
    *,
    production_below_expected_threshold: Decimal = PRODUCTION_BELOW_EXPECTED_THRESHOLD,
    rendimento_normal_threshold: Decimal = RENDIMENTO_NORMAL_THRESHOLD,
    device_normal_threshold: Decimal = DEVICE_NORMAL_THRESHOLD,
    low_irradiation_relative_threshold: Decimal = DEFAULT_LOW_IRRADIATION_RELATIVE_THRESHOLD,
    minimum_irradiation_sample_days: int = DEFAULT_MINIMUM_IRRADIATION_SAMPLE_DAYS,
) -> ProductionAlertAssessment:
    """Weather-first decision tree — see the module docstring for the rules.

    ``Produção abaixo do esperado?`` gates everything else: if production is
    within `production_below_expected_threshold` of what was expected there
    is nothing to explain, and no alert is raised regardless of climate or
    rendimento.
    """
    devices = assess_devices(metrics.devices, device_normal_threshold)

    if metrics.expected_daily_production_kwh <= 0:
        return ProductionAlertAssessment(False, ProductionAlertReason.NONE, devices)

    below_expected = (
        metrics.production_kwh
        < metrics.expected_daily_production_kwh * production_below_expected_threshold
    )
    if not below_expected:
        return ProductionAlertAssessment(False, ProductionAlertReason.NONE, devices)

    if metrics.telemetry_quality is not None and not metrics.telemetry_quality.fully_consolidated:
        return ProductionAlertAssessment(True, ProductionAlertReason.PARTIAL_TELEMETRY, devices)

    rendimento_relative: Decimal | None = None
    if (
        metrics.rendimento is not None
        and metrics.rendimento_median is not None
        and metrics.rendimento_median > 0
    ):
        rendimento_relative = metrics.rendimento / metrics.rendimento_median
    rendimento_known = rendimento_relative is not None
    rendimento_normal = (
        rendimento_relative is not None and rendimento_relative >= rendimento_normal_threshold
    )

    any_device_dropped = any(device.dropped for device in devices)
    #: Whether at least one inverter has a trustworthy relative-to-own-median
    #: reading at all — as opposed to `any_device_dropped`, which is False
    #: both when a device is genuinely fine *and* when its status could not
    #: be computed (missing irradiation, missing/insufficient history). The
    #: "irradiation was normal" branch below must be able to tell these two
    #: apart: silence is not evidence that the day was fine.
    any_device_known = any(device.relative_to_own_median is not None for device in devices)

    low_irradiation = is_low_irradiation(
        metrics.irradiation_kwh_m2,
        metrics.irradiation_median_kwh_m2,
        metrics.irradiation_sample_days,
        relative_threshold=low_irradiation_relative_threshold,
        minimum_sample_days=minimum_irradiation_sample_days,
    )

    if low_irradiation:
        # A specific inverter underperforming its own baseline is evidence
        # of an equipment problem independent of the weather, even on a
        # genuinely cloudy day — the low-sun explanation must never bury a
        # real per-device drop, so it is checked first and wins.
        if any_device_dropped:
            return ProductionAlertAssessment(
                True, _device_drop_reason(devices), devices, low_irradiation=True
            )
        # It was cloudy AND the plant-level rendimento is fine (or we
        # cannot prove otherwise) -> the weather explains it, no alert.
        # Missing rendimento data fails toward alerting rather than
        # silently excusing the day.
        if rendimento_known and rendimento_normal:
            return ProductionAlertAssessment(
                False, ProductionAlertReason.NONE, devices, low_irradiation=True
            )
        return ProductionAlertAssessment(
            True, ProductionAlertReason.LOW_SUN_AND_LOW_YIELD, devices, low_irradiation=True
        )

    # Irradiation was normal (or unknown) — the weather cannot be blamed.
    yield_drop = (rendimento_known and not rendimento_normal) or any_device_dropped
    if not yield_drop:
        if not rendimento_known and not any_device_known:
            # No evidence at all that the day was actually fine: no
            # plant-level rendimento (missing climate reading, or history too
            # thin to trust — see `MINIMUM_RENDIMENTO_SAMPLE_DAYS`) and not a
            # single inverter with a trustworthy median either. Production
            # still missed its target and nothing here excuses it, so a
            # climate-provider outage or a plant too new to have history must
            # never look identical to "nothing to see here" — we fail toward
            # alerting rather than staying silent about an unexplained drop.
            return ProductionAlertAssessment(
                True, ProductionAlertReason.UNEXPLAINED_LOW_PRODUCTION, devices
            )
        return ProductionAlertAssessment(False, ProductionAlertReason.NONE, devices)

    reason = (
        _device_drop_reason(devices)
        if any_device_dropped
        else ProductionAlertReason.UNEXPLAINED_LOW_PRODUCTION
    )
    return ProductionAlertAssessment(True, reason, devices)


def _device_drop_reason(
    devices: tuple[DeviceYieldAssessment, ...],
) -> ProductionAlertReason:
    """Whether the dropped devices are an isolated exception or the whole set.

    A single inverter dropping out of a healthy set points to equipment
    failure or localized shade; the whole set dropping together points to
    something affecting every panel (dirt, generalized shade) — see the
    device-line copy in `_device_lines` for how this distinction is
    explained to the user.
    """
    dropped_count = sum(1 for device in devices if device.dropped)
    total_devices = len(devices)
    if devices and 0 < dropped_count < total_devices:
        return ProductionAlertReason.REAL_DROP_SINGLE
    return ProductionAlertReason.REAL_DROP_SET
