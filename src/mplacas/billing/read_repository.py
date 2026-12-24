from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.db_models import BillStatus, UtilityBillRecord
from mplacas.billing.models import UtilityBill
from mplacas.core.authorization import PlantScope, UNRESTRICTED_PLANT_SCOPE


@dataclass(frozen=True, slots=True)
class ConfirmedBill:
    """Immutable billing-domain view exposed to read consumers."""

    id: uuid.UUID
    plant_id: uuid.UUID
    bill: UtilityBill


def _to_confirmed_bill(record: UtilityBillRecord) -> ConfirmedBill:
    return ConfirmedBill(
        id=record.id,
        plant_id=record.plant_id,
        bill=UtilityBill(
            distributor=record.distributor,
            reference_month=record.reference_month,
            cycle_start=record.cycle_start,
            cycle_end=record.cycle_end,
            billed_days=record.billed_days,
            imported_kwh=record.imported_kwh,
            injected_kwh=record.injected_kwh,
            compensated_kwh=record.compensated_kwh,
            credit_balance_kwh=record.credit_balance_kwh,
            total_amount_brl=record.total_amount_brl,
            public_lighting_brl=record.public_lighting_brl,
            generation_cycle_kwh=record.generation_cycle_kwh,
            generation_share_percent=record.generation_share_percent,
            credits_expiring_30d_kwh=record.credits_expiring_30d_kwh,
            flag_tariff_brl_kwh=record.flag_tariff_brl_kwh,
            non_energy_credits_brl=record.non_energy_credits_brl,
            tariff_class=record.tariff_class,
            next_reading_date=record.next_reading_date,
            tariff_with_taxes_brl_kwh=record.tariff_with_taxes_brl_kwh,
            tariff_without_taxes_brl_kwh=record.tariff_without_taxes_brl_kwh,
            wire_b_tariff_brl_kwh=record.wire_b_tariff_brl_kwh,
        ),
    )


class ConfirmedBillReadRepository:
    """Single read boundary for plant-scoped confirmed utility bills."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        plant_scope: PlantScope = UNRESTRICTED_PLANT_SCOPE,
    ) -> None:
        self._session = session
        self._plant_scope = plant_scope

    async def by_id(
        self,
        bill_id: uuid.UUID,
        *,
        plant_id: uuid.UUID,
    ) -> ConfirmedBill | None:
        if not self._plant_scope.allows(plant_id):
            return None
        record = await self._session.scalar(
            select(UtilityBillRecord).where(
                UtilityBillRecord.id == bill_id,
                UtilityBillRecord.plant_id == plant_id,
                UtilityBillRecord.status == BillStatus.CONFIRMED,
            )
        )
        return _to_confirmed_bill(record) if record is not None else None

    async def latest(self, *, plant_id: uuid.UUID) -> ConfirmedBill | None:
        records = await self._latest(plant_id=plant_id, limit=1)
        return records[0] if records else None

    async def list_for_plant(self, *, plant_id: uuid.UUID) -> tuple[ConfirmedBill, ...]:
        """Todas as faturas confirmadas da usina, do ciclo mais antigo ao mais recente."""
        if not self._plant_scope.allows(plant_id):
            return ()
        records = (
            await self._session.execute(
                select(UtilityBillRecord)
                .where(
                    UtilityBillRecord.plant_id == plant_id,
                    UtilityBillRecord.status == BillStatus.CONFIRMED,
                )
                .order_by(UtilityBillRecord.cycle_end, UtilityBillRecord.created_at)
            )
        ).scalars()
        return tuple(_to_confirmed_bill(record) for record in records)

    async def effective_for_plant(self, *, plant_id: uuid.UUID) -> tuple[ConfirmedBill, ...]:
        """Uma fatura por mês de referência, a que vale, em ordem de mês.

        Num refaturamento vale a fatura que entrou por último no sistema, com o
        id como desempate (INT-AUD-2026-12, F-10, mesma regra de ``cycle_order``).
        """
        if not self._plant_scope.allows(plant_id):
            return ()
        records = (
            await self._session.execute(
                select(UtilityBillRecord)
                .where(
                    UtilityBillRecord.plant_id == plant_id,
                    UtilityBillRecord.status == BillStatus.CONFIRMED,
                )
                .order_by(
                    UtilityBillRecord.reference_month,
                    UtilityBillRecord.created_at,
                    UtilityBillRecord.id,
                )
            )
        ).scalars()
        by_month: dict[str, UtilityBillRecord] = {}
        for record in records:
            by_month[record.reference_month] = record
        return tuple(_to_confirmed_bill(by_month[month]) for month in sorted(by_month))

    async def two_latest(self, *, plant_id: uuid.UUID) -> tuple[ConfirmedBill, ...]:
        return await self._latest(plant_id=plant_id, limit=2)

    async def previous_before(
        self,
        *,
        plant_id: uuid.UUID,
        reference_month: str,
    ) -> ConfirmedBill | None:
        """Ciclo anterior para comparar: o mês de referência anterior mais recente.

        Outra fatura do mesmo mês é um refaturamento, não o ciclo anterior
        (INT-AUD-2026-12, F-10). Dentro do mês anterior vale a fatura que
        entrou por último no sistema, com o id como desempate, a mesma regra
        do ciclo que vale por mês.
        """
        if not self._plant_scope.allows(plant_id):
            return None
        record = await self._session.scalar(
            select(UtilityBillRecord)
            .where(
                UtilityBillRecord.plant_id == plant_id,
                UtilityBillRecord.status == BillStatus.CONFIRMED,
                UtilityBillRecord.reference_month < reference_month,
            )
            .order_by(
                desc(UtilityBillRecord.reference_month),
                desc(UtilityBillRecord.created_at),
                desc(UtilityBillRecord.id),
            )
            .limit(1)
        )
        return _to_confirmed_bill(record) if record is not None else None

    async def _latest(
        self,
        *,
        plant_id: uuid.UUID,
        limit: int,
    ) -> tuple[ConfirmedBill, ...]:
        if not self._plant_scope.allows(plant_id):
            return ()
        records = (
            await self._session.execute(
                select(UtilityBillRecord)
                .where(
                    UtilityBillRecord.plant_id == plant_id,
                    UtilityBillRecord.status == BillStatus.CONFIRMED,
                )
                .order_by(
                    desc(UtilityBillRecord.cycle_end),
                    desc(UtilityBillRecord.created_at),
                    desc(UtilityBillRecord.id),
                )
                .execution_options(populate_existing=True)
                .limit(limit)
            )
        ).scalars()
        return tuple(_to_confirmed_bill(record) for record in records)
