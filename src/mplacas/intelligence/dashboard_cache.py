from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.read_repository import ConfirmedBill
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.db.models import DailyEnergy, Device
from mplacas.intelligence.cycle_service import REFERENCE_WINDOW_DAYS, resolve_tariff_class
from mplacas.tariffs.service import full_tariff_without_taxes


def _digest(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def energy_fingerprint(
    session: AsyncSession,
    *,
    confirmed_bill: ConfirmedBill,
) -> str:
    """Hash the actual cycle inputs, not lossy counts/sums/timestamps."""
    bill = confirmed_bill.bill
    start = bill.cycle_start - timedelta(days=REFERENCE_WINDOW_DAYS)
    end = bill.cycle_end + timedelta(days=REFERENCE_WINDOW_DAYS)
    energy = (
        await session.execute(
            select(
                DailyEnergy.device_id,
                DailyEnergy.production_date,
                DailyEnergy.energy_kwh,
                DailyEnergy.status,
            )
            .join(Device)
            .where(
                Device.plant_id == confirmed_bill.plant_id,
                DailyEnergy.production_date >= start,
                DailyEnergy.production_date <= end,
            )
            .order_by(DailyEnergy.device_id, DailyEnergy.production_date)
        )
    ).all()
    climate = DailyClimateObservationRecord
    irradiation = (
        await session.execute(
            select(climate.observation_date, climate.source, climate.irradiation_kwh_m2)
            .where(
                climate.plant_id == confirmed_bill.plant_id,
                climate.observation_date >= start,
                climate.observation_date <= end,
                climate.irradiation_kwh_m2.is_not(None),
            )
            .order_by(climate.observation_date, climate.source)
        )
    ).all()
    tariff_class, _ = resolve_tariff_class(bill.tariff_class)
    tariff = await full_tariff_without_taxes(
        session,
        distributor=bill.distributor,
        cycle_start=bill.cycle_start,
        cycle_end=bill.cycle_end,
        tariff_class=tariff_class,
    )
    return _digest(
        {
            "bill": asdict(confirmed_bill),
            "energy": [tuple(row) for row in energy],
            "irradiation": [tuple(row) for row in irradiation],
            "full_tariff": tariff,
        }
    )


async def dashboard_fingerprint(
    session: AsyncSession, *, bills: tuple[ConfirmedBill, ...]
) -> str:
    # The order matters: current and previous are not interchangeable.
    return _digest(
        [await energy_fingerprint(session, confirmed_bill=bill) for bill in bills]
    )


@dataclass(frozen=True, slots=True)
class DashboardCacheKey:
    bill_id: uuid.UUID
    plant_id: uuid.UUID
    expected_production_kwh: str
    stable_tolerance_percent: str
    fingerprint: str


def build_cache_key(
    *,
    bill_id: uuid.UUID,
    plant_id: uuid.UUID,
    expected_production_kwh: Decimal | None,
    stable_tolerance_percent: Decimal,
    fingerprint: str,
) -> DashboardCacheKey:
    return DashboardCacheKey(
        bill_id=bill_id,
        plant_id=plant_id,
        expected_production_kwh=(
            "none" if expected_production_kwh is None else str(expected_production_kwh)
        ),
        stable_tolerance_percent=str(stable_tolerance_percent),
        fingerprint=fingerprint,
    )
