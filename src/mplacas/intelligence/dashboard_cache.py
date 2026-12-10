from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.read_repository import ConfirmedBill
from mplacas.intelligence.cycle_service import CycleInputs, load_cycle_inputs


def _digest(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def fingerprint_loaded_cycles(inputs: tuple[CycleInputs, ...]) -> str:
    # Ordered immutable inputs: current and previous are not interchangeable.
    return _digest([asdict(item) for item in inputs])


async def energy_fingerprint(
    session: AsyncSession, *, confirmed_bill: ConfirmedBill
) -> str:
    """Hash the exact input values of one cycle."""
    inputs = await load_cycle_inputs(session, confirmed_bill=confirmed_bill)
    return fingerprint_loaded_cycles((inputs,))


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
