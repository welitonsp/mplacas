"""Temporal physical envelope; no inference from mutable nominal ratings."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_CEILING, Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.data_quality import DataQualityError, QualityCode, require_decimal
from mplacas.db.models import DeviceCapacityEvidence


def physical_daily_limit(
    max_ac_output_kw: Decimal, day: date, timezone: str
) -> Decimal:
    """Conservative AC energy envelope, including long local calendar days."""
    zone = ZoneInfo(timezone)
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    # Allow ambiguous midnight folds and never use a shorter-than-24-hour bound.
    seconds = max(
        86400,
        *(int((end.replace(fold=b).astimezone(UTC) -
               start.replace(fold=a).astimezone(UTC)).total_seconds())
          for a in (0, 1) for b in (0, 1)),
    )
    return (max_ac_output_kw * Decimal(seconds) / Decimal(3600)).quantize(
        Decimal("0.001"), rounding=ROUND_CEILING
    )


async def record_capacity_evidence(
    session: AsyncSession, *, device_id: uuid.UUID, timezone: str,
    valid_from: date, valid_until: date, max_ac_output_kw: Decimal, evidence_ref: str,
) -> DeviceCapacityEvidence:
    """Caller must hold the scoped device row lock to serialize interval inserts."""
    if valid_until <= valid_from or not evidence_ref.strip() or len(evidence_ref) > 200:
        raise ValueError("invalid capacity evidence")
    try:
        ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("unknown plant timezone") from exc
    require_decimal(max_ac_output_kw, "max_ac_output_kw", minimum=Decimal("0.001"),
                    maximum=Decimal("9999999.999"))
    if max_ac_output_kw != max_ac_output_kw.quantize(Decimal("0.001")):
        raise ValueError("capacity must fit storage precision")
    overlap = await session.scalar(
        select(DeviceCapacityEvidence.id).where(
            DeviceCapacityEvidence.device_id == device_id,
            DeviceCapacityEvidence.valid_from < valid_until,
            DeviceCapacityEvidence.valid_until > valid_from,
        ).limit(1)
    )
    if overlap is not None:
        raise ValueError("overlapping capacity evidence")
    row = DeviceCapacityEvidence(
        device_id=device_id, valid_from=valid_from, valid_until=valid_until,
        max_ac_output_kw=max_ac_output_kw, timezone=timezone, evidence_ref=evidence_ref.strip(),
    )
    session.add(row)
    await session.flush()
    return row


async def validate_observed_capacity(
    session: AsyncSession, *, device_id: uuid.UUID, day: date, energy_kwh: Decimal
) -> None:
    evidence = await session.scalar(
        select(DeviceCapacityEvidence).where(
            DeviceCapacityEvidence.device_id == device_id,
            DeviceCapacityEvidence.valid_from <= day,
            DeviceCapacityEvidence.valid_until > day,
        ).order_by(DeviceCapacityEvidence.valid_from.desc()).limit(1)
    )
    if evidence is None:
        return
    if energy_kwh > physical_daily_limit(evidence.max_ac_output_kw, day, evidence.timezone):
        raise DataQualityError(QualityCode.PHYSICAL_LIMIT_EXCEEDED, "energy_kwh")
