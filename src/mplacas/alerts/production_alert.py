"""Weather-first production alert — tells the user when the plant, not the

sky, is the problem.

`mplacas.intelligence.anomaly_engine` (the generic anomaly classifier) and
`mplacas.reports.daily_digest` (the always-sent informational summary) are
both siblings of this module, not replacements for it. This module answers
a narrower, higher-stakes question: **should we page the user about
yesterday, and if so, is it worth their time to go check the panels or call
the assistência técnica?**

Two rules drive every decision here, both learned from real production data
(Caldas Novas/GO, 92 days):

1. Irradiation, not cloud cover, decides whether "the weather did it". A
   day is only excused as low-sun when its irradiation is well below the
   *local median* for the analyzed window (see
   `mplacas.intelligence.anomaly_engine.is_low_irradiation`) — a fixed
   absolute threshold like "below 2.0 kWh/m^2" never fires in some
   locations and misclassifies every cloudy day as an unexplained anomaly.
2. Cloud cover and rain are narrative color, never a cause. A day can have
   74% cloud cover and still deliver completely normal irradiation (the
   clouds cleared when it mattered, or were high/thin). If irradiation
   contradicts cloud cover, irradiation wins and the cloud number is
   omitted from the message entirely — showing it would look like a false
   excuse for what is actually an equipment problem.

Severity escalates instead of shouting immediately: a first-day drop uses
"⚠️" with "se repetir, verifique" language; two or more consecutive
alerting days escalate to "🚨". The escalation is baked into the delivery
fingerprint precisely so that the existing per-fingerprint dedup never
suppresses a change in severity — a new streak length is new information.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.alerts.ledger import AlertDeliveryLedger
from mplacas.alerts.models import AlertSeverity as AlertSeverity
from mplacas.alerts.production_alert_dispatch import (
    ProductionAlertDispatchResult,
    dispatch_production_alert,
)
from mplacas.alerts.telegram import TelegramAlertProvider
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.data_quality import is_nonnegative_finite
from mplacas.db.models import DailyEnergy, Device
from mplacas.db.quality import usable_energy_predicates
from mplacas.devices.metrics import (
    DEVICE_NORMAL_THRESHOLD as DEVICE_NORMAL_THRESHOLD,
    MINIMUM_RENDIMENTO_SAMPLE_DAYS,
    RENDIMENTO_LOOKBACK_DAYS,
    DeviceProductionMetrics as DeviceProductionMetrics,
    DeviceYieldAssessment as DeviceYieldAssessment,
    assess_devices as assess_devices,
    gather_device_metrics,
)
from mplacas.intelligence.integrity import (
    DayCompleteness,
    DeviceOperatingPeriod,
    assess_device_day,
    expected_devices,
    usable_day_readings,
)
from mplacas.intelligence.anomaly_engine import (
    DEFAULT_LOW_IRRADIATION_RELATIVE_THRESHOLD as DEFAULT_LOW_IRRADIATION_RELATIVE_THRESHOLD,
    DEFAULT_MINIMUM_IRRADIATION_SAMPLE_DAYS as DEFAULT_MINIMUM_IRRADIATION_SAMPLE_DAYS,
    is_low_irradiation as is_low_irradiation,
)

# Keep the existing import surface while the pure layers own their implementations.
from mplacas.alerts.production_alert_policy import (
    ProductionAlertReason as ProductionAlertReason,
    ProductionAlertMetrics as ProductionAlertMetrics,
    ProductionAlertAssessment as ProductionAlertAssessment,
    ProductionAlertContent as ProductionAlertContent,
    PRODUCTION_BELOW_EXPECTED_THRESHOLD as PRODUCTION_BELOW_EXPECTED_THRESHOLD,
    RENDIMENTO_NORMAL_THRESHOLD as RENDIMENTO_NORMAL_THRESHOLD,
    HIGH_CLOUD_COVER_PERCENT as HIGH_CLOUD_COVER_PERCENT,
    assess_production_alert as assess_production_alert,
    _device_drop_reason as _device_drop_reason,
)
from mplacas.alerts.production_alert_render import (
    DASHBOARD_URL as DASHBOARD_URL,
    render_production_alert as render_production_alert,
    _fingerprint as _fingerprint,
    _title as _title,
    _climate_lines as _climate_lines,
    _yield_lines as _yield_lines,
    _device_lines as _device_lines,
    _closing_line as _closing_line,
    _format_number as _format_number,
)

logger = logging.getLogger(__name__)

#: How many days before the target date feed the local irradiation/rendimento
#: medians. Matches `mplacas.reports.daily_digest.RENDIMENTO_LOOKBACK_DAYS`.
LOOKBACK_DAYS = RENDIMENTO_LOOKBACK_DAYS

#: How many trailing days (including the target day) are walked backward to
#: measure the current alerting streak. Bounded so a plant that has been
#: alerting for months does not trigger unbounded historical queries just to
#: decide between "⚠️" and "🚨" — after this many days it is already "🚨" and
#: the exact streak length stops mattering for the message.
MAX_STREAK_LOOKBACK_DAYS = 10


class ProductionAlertDataNotFoundError(LookupError):
    """There is no production data yet for the requested day."""


async def gather_production_alert_metrics(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    target_date: date,
    expected_daily_production_kwh: Decimal,
) -> ProductionAlertMetrics:
    """Load everything needed to assess and render the alert for `target_date`."""
    quality, usable, complete_history = await _energy_evidence(
        session, plant_id=plant_id, target_date=target_date
    )
    if not usable:
        raise ProductionAlertDataNotFoundError(
            f"no daily_energy recorded for plant {plant_id} on {target_date.isoformat()}"
        )

    production = sum((row.energy_kwh for row in usable), Decimal(0))
    climate = await session.scalar(
        select(DailyClimateObservationRecord)
        .where(
            DailyClimateObservationRecord.plant_id == plant_id,
            DailyClimateObservationRecord.observation_date == target_date,
        )
        .limit(1)
    )
    irradiation = climate.irradiation_kwh_m2 if climate is not None else None
    if not is_nonnegative_finite(irradiation):
        irradiation = None
    cloud_cover = climate.cloud_cover_percent if climate is not None else None
    if cloud_cover is not None and (not is_nonnegative_finite(cloud_cover) or cloud_cover > 100):
        cloud_cover = None

    irradiation_median, irradiation_sample_days = await _irradiation_median(
        session, plant_id=plant_id, before=target_date
    )

    rendimento = None
    rendimento_median = None
    if quality.fully_consolidated and irradiation is not None and irradiation > 0:
        rendimento = production / irradiation
        rendimento_median = await _rendimento_median_from_energy(
            session, plant_id, target_date - timedelta(days=LOOKBACK_DAYS),
            target_date - timedelta(days=1), complete_history,
        )

    devices = await gather_device_metrics(
        session,
        plant_id=plant_id,
        target_date=target_date,
        irradiation=irradiation,
    )

    return ProductionAlertMetrics(
        plant_id=plant_id,
        target_date=target_date,
        production_kwh=production,
        expected_daily_production_kwh=expected_daily_production_kwh,
        irradiation_kwh_m2=irradiation,
        irradiation_median_kwh_m2=irradiation_median,
        irradiation_sample_days=irradiation_sample_days,
        cloud_cover_percent=cloud_cover,
        rendimento=rendimento,
        rendimento_median=rendimento_median,
        devices=devices,
        telemetry_quality=quality,
    )


async def send_production_alert(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    target_date: date,
    expected_daily_production_kwh: Decimal,
    provider: TelegramAlertProvider,
    ledger: AlertDeliveryLedger,
    dashboard_url: str = DASHBOARD_URL,
    max_streak_lookback_days: int = MAX_STREAK_LOOKBACK_DAYS,
) -> ProductionAlertDispatchResult:
    """Assess, render and deliver the alert for `target_date`, honoring dedup.

    Deduplication is per-fingerprint, but the fingerprint embeds the
    escalation stage (see `_fingerprint`), so a first-day "⚠️" alert and its
    "🚨" escalation on day two are always distinct deliveries even though
    they describe the same underlying streak.
    """
    try:
        metrics = await gather_production_alert_metrics(
            session,
            plant_id=plant_id,
            target_date=target_date,
            expected_daily_production_kwh=expected_daily_production_kwh,
        )
    except ProductionAlertDataNotFoundError:
        logger.info(
            "production_alert_no_data",
            extra={"plant_id": str(plant_id), "target_date": target_date.isoformat()},
        )
        return ProductionAlertDispatchResult(sent=False, reason="no data")

    assessment = assess_production_alert(metrics)
    if not assessment.should_alert:
        return ProductionAlertDispatchResult(sent=False, reason="no alert condition")

    streak = 1
    if assessment.reason != ProductionAlertReason.PARTIAL_TELEMETRY:
        streak = await _count_consecutive_alert_days(
            session,
            plant_id=plant_id,
            target_date=target_date,
            expected_daily_production_kwh=expected_daily_production_kwh,
            max_lookback_days=max_streak_lookback_days,
        )
    content = render_production_alert(
        metrics, assessment, consecutive_days=streak, dashboard_url=dashboard_url
    )

    dispatch_result = await dispatch_production_alert(
        content,
        provider=provider,
        ledger=ledger,
    )
    if not dispatch_result.sent:
        return dispatch_result
    logger.info(
        "production_alert_sent",
        extra={
            "plant_id": str(plant_id),
            "target_date": target_date.isoformat(),
            "reason": assessment.reason.value,
            "consecutive_days": streak,
        },
    )
    return dispatch_result


# --- Alert streak ------------------------------------------------------------


async def _count_consecutive_alert_days(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    target_date: date,
    expected_daily_production_kwh: Decimal,
    max_lookback_days: int,
) -> int:
    streak = 0
    current = target_date
    for _ in range(max_lookback_days):
        try:
            metrics = await gather_production_alert_metrics(
                session,
                plant_id=plant_id,
                target_date=current,
                expected_daily_production_kwh=expected_daily_production_kwh,
            )
        except ProductionAlertDataNotFoundError:
            break
        assessment = assess_production_alert(metrics)
        if (
            not assessment.should_alert
            or assessment.reason == ProductionAlertReason.PARTIAL_TELEMETRY
        ):
            break
        streak += 1
        current = current - timedelta(days=1)
    return streak


# --- Data-gathering helpers ---------------------------------------------------


async def _energy_evidence(
    session: AsyncSession, *, plant_id: uuid.UUID, target_date: date
) -> tuple[DayCompleteness, tuple[DailyEnergy, ...], dict[date, Decimal]]:
    """Bounded readings and one grouped historical roster query, without backfill."""
    roster_rows = (await session.execute(
        select(Device.id, Device.active_from, Device.retired_on,
               func.min(DailyEnergy.production_date))
        .outerjoin(DailyEnergy, and_(
            DailyEnergy.device_id == Device.id,
            DailyEnergy.production_date <= target_date,
        ))
        .where(Device.plant_id == plant_id)
        .group_by(Device.id, Device.active_from, Device.retired_on)
    )).all()
    first: dict[uuid.UUID, date] = {
        device: observed for device, _, _, observed in roster_rows if observed is not None
    }
    periods = tuple(
        DeviceOperatingPeriod(device, start, end)
        for device, start, end, _ in roster_rows
    )
    start = target_date - timedelta(days=LOOKBACK_DAYS)
    rows = (await session.scalars(
        select(DailyEnergy).join(Device, Device.id == DailyEnergy.device_id).where(
            Device.plant_id == plant_id,
            DailyEnergy.production_date >= start,
            DailyEnergy.production_date <= target_date,
        )
    )).all()
    by_day: dict[date, list[DailyEnergy]] = {}
    for row in rows:
        by_day.setdefault(row.production_date, []).append(row)
    target = by_day.get(target_date, [])
    quality = assess_device_day(target, first, target_date, periods)
    target_roster = expected_devices(first, target_date, periods)
    usable = usable_day_readings(target, day=target_date, roster=target_roster)
    # Complete days from a different fleet are not comparable in absolute kWh.
    history = {
        day: sum((row.energy_kwh for row in readings), Decimal(0))
        for day, readings in by_day.items()
        if day < target_date
        and expected_devices(first, day, periods) == target_roster
        and assess_device_day(readings, first, day, periods).fully_consolidated
    }
    return quality, usable, history


async def _sum_energy(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> Decimal | None:
    total = await session.scalar(
        select(func.sum(DailyEnergy.energy_kwh))
        .join(Device, DailyEnergy.device_id == Device.id)
        .where(
            Device.plant_id == plant_id,
            DailyEnergy.production_date >= start,
            DailyEnergy.production_date <= end,
            *usable_energy_predicates(),
        )
    )
    return total


async def _irradiation_median(
    session: AsyncSession, *, plant_id: uuid.UUID, before: date
) -> tuple[Decimal | None, int]:
    """Median irradiation over the lookback window, excluding `before`.

    Returns `(median, sample_days)`. `sample_days` is the number of
    historical days with a valid irradiation reading — it feeds
    `is_low_irradiation`'s confidence gate, so callers must not substitute
    it with the window length when readings are missing.
    """
    start = before - timedelta(days=LOOKBACK_DAYS)
    end = before - timedelta(days=1)
    if end < start:
        return None, 0

    rows = (
        await session.scalars(
            select(DailyClimateObservationRecord.irradiation_kwh_m2).where(
                DailyClimateObservationRecord.plant_id == plant_id,
                DailyClimateObservationRecord.observation_date >= start,
                DailyClimateObservationRecord.observation_date <= end,
                DailyClimateObservationRecord.irradiation_kwh_m2.is_not(None),
            )
        )
    ).all()
    values = [value for value in rows if value is not None and is_nonnegative_finite(value)]
    if not values:
        return None, 0
    return median(values), len(values)


async def _plant_rendimento_median(
    session: AsyncSession, *, plant_id: uuid.UUID, before: date
) -> Decimal | None:
    """Median historical production-per-irradiation over the lookback window.

    Mirrors `mplacas.reports.daily_digest`'s rendimento median calculation.
    """
    start = before - timedelta(days=LOOKBACK_DAYS)
    end = before - timedelta(days=1)
    if end < start:
        return None

    _, _, energy_by_day = await _energy_evidence(session, plant_id=plant_id, target_date=before)
    return await _rendimento_median_from_energy(session, plant_id, start, end, energy_by_day)


async def _rendimento_median_from_energy(
    session: AsyncSession,
    plant_id: uuid.UUID,
    start: date,
    end: date,
    energy_by_day: dict[date, Decimal],
    *,
    minimum_sample_days: int = MINIMUM_RENDIMENTO_SAMPLE_DAYS,
) -> Decimal | None:
    climate_rows = (
        await session.scalars(
            select(DailyClimateObservationRecord).where(
                DailyClimateObservationRecord.plant_id == plant_id,
                DailyClimateObservationRecord.observation_date >= start,
                DailyClimateObservationRecord.observation_date <= end,
            )
        )
    ).all()

    ratios: list[Decimal] = []
    for climate in climate_rows:
        production = energy_by_day.get(climate.observation_date)
        irradiation = climate.irradiation_kwh_m2
        if (production is None or not is_nonnegative_finite(production)
            or irradiation is None or not is_nonnegative_finite(irradiation)
            or irradiation <= 0
        ):
            continue
        ratios.append(production / irradiation)

    if len(ratios) < minimum_sample_days:
        # Too few historical days to trust the median (see
        # `MINIMUM_RENDIMENTO_SAMPLE_DAYS`) — `None` propagates as "unknown",
        # never as a value computed from noise.
        return None
    return median(ratios)
