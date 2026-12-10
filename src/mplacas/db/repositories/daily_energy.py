from datetime import date
from decimal import Decimal
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.data_quality import require_source, validate_daily_energy
from mplacas.db.models import DailyEnergy, DailyEnergyVersion, DataStatus
from mplacas.db.capacity_evidence import validate_observed_capacity


class DailyEnergyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert(
        self,
        *,
        device_id: uuid.UUID,
        production_date: date,
        energy_kwh: Decimal,
        status: DataStatus,
        source: str = "NEPVIEWER_V2",
    ) -> tuple[DailyEnergy, bool]:
        validate_daily_energy(energy_kwh)
        source = require_source(source)
        # SELECT FOR UPDATE serialises concurrent updates to the same row.
        # SQLite silently ignores FOR UPDATE, which is acceptable for tests.
        current = await self._session.scalar(
            select(DailyEnergy)
            .where(
                DailyEnergy.device_id == device_id,
                DailyEnergy.production_date == production_date,
            )
            .with_for_update()
        )

        if current is None:
            if status != DataStatus.UNAVAILABLE:
                await validate_observed_capacity(
                    self._session, device_id=device_id, day=production_date, energy_kwh=energy_kwh
                )
            try:
                async with self._session.begin_nested():
                    current = DailyEnergy(
                        device_id=device_id,
                        production_date=production_date,
                        energy_kwh=energy_kwh,
                        status=status,
                        source=source,
                    )
                    self._session.add(current)
                    await self._session.flush()
                return current, True
            except IntegrityError as exc:
                # Another transaction won the INSERT race; re-read with lock.
                current = await self._session.scalar(
                    select(DailyEnergy)
                    .where(
                        DailyEnergy.device_id == device_id,
                        DailyEnergy.production_date == production_date,
                    )
                    .with_for_update()
                )
                if current is None:
                    raise RuntimeError(
                        "upsert conflict did not resolve to an existing row"
                    ) from exc

        changed = (
            current.energy_kwh != energy_kwh
            or current.status != status
            or current.source != source
        )
        if not changed:
            return current, False
        if status != DataStatus.UNAVAILABLE:
            await validate_observed_capacity(
                self._session, device_id=device_id, day=production_date, energy_kwh=energy_kwh
            )

        self._session.add(
            DailyEnergyVersion(
                daily_energy_id=current.id,
                energy_kwh=current.energy_kwh,
                status=current.status,
                source=current.source,
            )
        )
        current.energy_kwh = energy_kwh
        current.status = status
        current.source = source
        await self._session.flush()
        return current, True
