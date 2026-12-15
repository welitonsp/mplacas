from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.billing.read_repository import ConfirmedBill, ConfirmedBillReadRepository
from mplacas.core.authorization import PlantScope, UNRESTRICTED_PLANT_SCOPE
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.data_quality import is_nonnegative_finite
from mplacas.db.models import DailyEnergy, DataStatus, Device
from mplacas.intelligence.device_estimate import estimate_partial_devices
from mplacas.intelligence.integrity import (
    DeviceOperatingPeriod,
    assess_device_day,
    expected_devices,
    first_observed_days,
    usable_day_readings,
    DeviceDayQuality,
)
from mplacas.intelligence.production_estimate import estimate_cycle_production
from mplacas.tariffs.service import RESIDENTIAL_B1_CONVENTIONAL, full_tariff_without_taxes
from mplacas.billing.parser import UNIDENTIFIED_TARIFF_CLASS
from mplacas.intelligence.energy_engine import EnergyCycleIntelligence, analyze_energy_cycle


REFERENCE_WINDOW_DAYS = 30


def resolve_tariff_class(stored: str | None) -> tuple[str | None, bool]:
    """Classe usada na tarifa cheia e se ela é presumida (ADR-087).

    - ``None`` (fatura gravada antes da leitura da classe): mantém o cálculo
      de sempre — residencial B1 convencional — marcado como presumido, até o
      PDF completar o campo;
    - ``NAO_IDENTIFICADA`` (fatura lida, classe não reconhecida): nenhuma
      classe, então nenhuma tarifa cheia;
    - qualquer outra: a classe lida da fatura.
    """
    if stored is None:
        return RESIDENTIAL_B1_CONVENTIONAL, True
    if stored == UNIDENTIFIED_TARIFF_CLASS:
        return None, False
    return stored, False


@dataclass(frozen=True, slots=True)
class CycleEnergyReading:
    device_id: uuid.UUID
    production_date: date
    energy_kwh: Decimal
    status: DataStatus
    source: str | None = None


@dataclass(frozen=True, slots=True)
class CycleInputs:
    confirmed_bill: ConfirmedBill
    readings: tuple[CycleEnergyReading, ...]
    irradiation: tuple[tuple[date, Decimal], ...]
    full_tariff: Decimal | None
    operating_periods: tuple[DeviceOperatingPeriod, ...] = ()
    irradiation_sources: tuple[tuple[date, tuple[str, ...]], ...] = ()


def _usable_energy_by_day(
    rows: Sequence[CycleEnergyReading],
    periods: Sequence[DeviceOperatingPeriod] = (),
    first: dict[uuid.UUID, date] | None = None,
) -> dict[date, Decimal]:
    """kWh por dia somando os dispositivos, só nos dias com leitura utilizável.

    Dia em que todos os dispositivos estão UNAVAILABLE conta como sem leitura.
    """
    by_day: dict[date, list[CycleEnergyReading]] = {}
    for row in rows:
        by_day.setdefault(row.production_date, []).append(row)
    observed = first_observed_days(rows) if first is None else first
    result: dict[date, Decimal] = {}
    for day, day_rows in by_day.items():
        usable = usable_day_readings(
            day_rows, day=day, roster=expected_devices(observed, day, periods)
        )
        if usable:
            result[day] = sum((row.energy_kwh for row in usable), Decimal(0))
    return result


def _consolidated_energy_by_day(
    rows: Sequence[CycleEnergyReading], periods: Sequence[DeviceOperatingPeriod] = ()
) -> dict[date, Decimal]:
    """Só dias inteiramente CONSOLIDATED: referência do rendimento (ADR-082).

    Dias provisórios ou incompletos (parciais) puxariam o rendimento para baixo.
    """
    by_day: dict[date, list[CycleEnergyReading]] = {}
    for row in rows:
        by_day.setdefault(row.production_date, []).append(row)
    first = first_observed_days(rows)
    return {
        day: sum((r.energy_kwh for r in day_rows), Decimal("0"))
        for day, day_rows in by_day.items()
        if assess_device_day(day_rows, first, day, periods).fully_consolidated
    }


async def _irradiation_evidence_by_day(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> tuple[dict[date, Decimal], dict[date, tuple[str, ...]]]:
    records = (
        await session.execute(
            select(
                DailyClimateObservationRecord.observation_date,
                DailyClimateObservationRecord.irradiation_kwh_m2,
                DailyClimateObservationRecord.source,
                DailyClimateObservationRecord.irradiation_source,
            ).where(
                DailyClimateObservationRecord.plant_id == plant_id,
                DailyClimateObservationRecord.observation_date >= start,
                DailyClimateObservationRecord.observation_date <= end,
                DailyClimateObservationRecord.irradiation_kwh_m2.is_not(None),
            )
        )
    ).all()
    result: dict[date, Decimal] = {}
    sources: dict[date, set[str]] = {}
    for record in records:
        if record.irradiation_kwh_m2 is not None and is_nonnegative_finite(
            record.irradiation_kwh_m2
        ):
            # Preserve the existing maximum-value rule and every tied source.
            # Never attribute the selected value to a lower-valued observation.
            day = record.observation_date
            current = result.get(day)
            value = Decimal(record.irradiation_kwh_m2)
            # A linhagem nomeia a fonte do NÚMERO do sol (satélite ou
            # arquivo, item 4), não só o canal que gravou a linha.
            origin = record.irradiation_source or record.source
            if current is None or value > current:
                result[day] = value
                sources[day] = {origin}
            elif value == current:
                sources[day].add(origin)
    return result, {day: tuple(sorted(names)) for day, names in sources.items()}


async def _irradiation_by_day(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> dict[date, Decimal]:
    values, _ = await _irradiation_evidence_by_day(
        session, plant_id=plant_id, start=start, end=end
    )
    return values


class EnergyCycleNotFoundError(LookupError):
    """The requested confirmed bill or plant could not be resolved."""


@dataclass(frozen=True, slots=True)
class CycleDataQuality:
    missing_days: int
    provisional_days: int
    incomplete_days: int
    unavailable_days: int
    # Produção estimada para dias sem leitura (ADR-082). Zero = tudo medido.
    estimated_days: int = 0
    estimated_production_kwh: Decimal = Decimal("0")
    meter_floor_kwh: Decimal = Decimal("0")
    partial_device_days: int = 0
    estimated_device_days: int = 0
    unresolved_device_days: int = 0
    estimated_device_kwh: Decimal = Decimal("0")


@dataclass(frozen=True, slots=True)
class PersistedCycleIntelligence:
    bill_id: uuid.UUID
    plant_id: uuid.UUID
    reference_month: str
    quality: CycleDataQuality
    intelligence: EnergyCycleIntelligence


async def analyze_persisted_cycle(
    session: AsyncSession,
    *,
    bill_id: uuid.UUID,
    plant_id: uuid.UUID,
    expected_production_kwh: Decimal | None = None,
    plant_scope: PlantScope = UNRESTRICTED_PLANT_SCOPE,
) -> PersistedCycleIntelligence:
    confirmed_bill = await ConfirmedBillReadRepository(
        session,
        plant_scope=plant_scope,
    ).by_id(
        bill_id,
        plant_id=plant_id,
    )
    if confirmed_bill is None:
        raise EnergyCycleNotFoundError("confirmed bill not found for plant")
    return await analyze_confirmed_cycle(
        session,
        confirmed_bill=confirmed_bill,
        expected_production_kwh=expected_production_kwh,
    )


async def analyze_confirmed_cycle(
    session: AsyncSession,
    *,
    confirmed_bill: ConfirmedBill,
    expected_production_kwh: Decimal | None = None,
) -> PersistedCycleIntelligence:
    inputs = await load_cycle_inputs(session, confirmed_bill=confirmed_bill)
    return analyze_cycle_inputs(inputs, expected_production_kwh=expected_production_kwh)


async def load_window_readings(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> tuple[tuple[CycleEnergyReading, ...], tuple[DeviceOperatingPeriod, ...]]:
    """Leituras diárias da usina numa janela e o período de operação de cada aparelho."""
    window_start, window_end = start, end
    first_observed = (
        select(func.min(DailyEnergy.production_date))
        .where(DailyEnergy.device_id == Device.id, DailyEnergy.production_date <= window_end)
        .correlate(Device).scalar_subquery()
    )
    rows = (
        await session.execute(
            select(
                Device.id,
                Device.active_from,
                Device.retired_on,
                first_observed,
                DailyEnergy.production_date,
                DailyEnergy.energy_kwh,
                DailyEnergy.status,
                DailyEnergy.source,
            )
            .select_from(Device)
            .outerjoin(
                DailyEnergy,
                and_(
                    DailyEnergy.device_id == Device.id,
                    DailyEnergy.production_date >= window_start,
                    DailyEnergy.production_date <= window_end,
                ),
            )
            .where(Device.plant_id == plant_id)
            .order_by(Device.id, DailyEnergy.production_date)
        )
    ).all()
    # Roster affects calculations only on days with a reading in the window.
    # Earlier observations are equivalent once the device is already expected
    # on the first such day. Keep the fingerprint stable for unrelated backfills.
    first_relevant_day = min(
        (row[4] for row in rows if row[4] is not None), default=window_start
    )
    periods = tuple(dict.fromkeys(
        DeviceOperatingPeriod(
            device_id, start, end,
            max(observed, first_relevant_day) if observed is not None and start is None else None,
        )
        for device_id, start, end, observed, _, _, _, _ in rows
    ))
    readings = tuple(
        CycleEnergyReading(device_id, production_date, energy, status, source)
        for device_id, _, _, _, production_date, energy, status, source in rows
        if production_date is not None and energy is not None and status is not None
    )
    return readings, periods


async def load_cycle_inputs(
    session: AsyncSession, *, confirmed_bill: ConfirmedBill
) -> CycleInputs:
    """Read immutable values once; the cache key and calculation share these inputs."""
    bill = confirmed_bill.bill
    window_start = bill.cycle_start - timedelta(days=REFERENCE_WINDOW_DAYS)
    window_end = bill.cycle_end + timedelta(days=REFERENCE_WINDOW_DAYS)
    readings, periods = await load_window_readings(
        session, plant_id=confirmed_bill.plant_id, start=window_start, end=window_end
    )
    irradiation, irradiation_sources = await _irradiation_evidence_by_day(
        session, plant_id=confirmed_bill.plant_id, start=window_start, end=window_end
    )
    tariff_class, _ = resolve_tariff_class(bill.tariff_class)
    tariff = await full_tariff_without_taxes(
        session,
        distributor=bill.distributor,
        cycle_start=bill.cycle_start,
        cycle_end=bill.cycle_end,
        tariff_class=tariff_class,
    )
    return CycleInputs(
        confirmed_bill=confirmed_bill,
        operating_periods=periods,
        readings=readings,
        irradiation=tuple(sorted(irradiation.items())),
        irradiation_sources=tuple(sorted(irradiation_sources.items())),
        full_tariff=tariff,
    )


def analyze_cycle_inputs(
    inputs: CycleInputs, *, expected_production_kwh: Decimal | None = None
) -> PersistedCycleIntelligence:
    confirmed_bill = inputs.confirmed_bill
    bill = confirmed_bill.bill
    window_rows = inputs.readings
    rows = [r for r in window_rows if bill.cycle_start <= r.production_date <= bill.cycle_end]

    by_date: dict[date, list[CycleEnergyReading]] = {}
    for row in rows:
        by_date.setdefault(row.production_date, []).append(row)

    cycle_days = {
        bill.cycle_start + timedelta(days=offset)
        for offset in range((bill.cycle_end - bill.cycle_start).days + 1)
    }
    missing_days = len(cycle_days.difference(by_date))
    provisional_days = 0
    incomplete_days = 0
    unavailable_days = 0
    production = Decimal("0")
    # Dias com ao menos uma leitura utilizável (não UNAVAILABLE). Contado por
    # dia, sem somar status de dispositivos diferentes duas vezes.
    production_days = 0

    first = first_observed_days(window_rows)
    partial_device_days = 0
    for day, day_rows in by_date.items():
        matrix = assess_device_day(day_rows, first, day, inputs.operating_periods)
        statuses = {entry.quality for entry in matrix.expected}
        usable = usable_day_readings(
            day_rows, day=day, roster=expected_devices(first, day, inputs.operating_periods)
        )
        if DeviceDayQuality.PROVISIONAL in statuses:
            provisional_days += 1
        invalid = bool(matrix.unexpected) or bool(
            statuses & {DeviceDayQuality.INVALID, DeviceDayQuality.DUPLICATE}
        )
        partial = invalid or (bool(usable) and bool(statuses & {
            DeviceDayQuality.MISSING, DeviceDayQuality.UNAVAILABLE, DeviceDayQuality.INCOMPLETE,
        }))
        if partial:
            partial_device_days += 1
        if DeviceDayQuality.INCOMPLETE in statuses or partial:
            incomplete_days += 1
        if DeviceDayQuality.UNAVAILABLE in statuses:
            unavailable_days += 1
        if usable:
            production_days += 1

    irradiation = {day: value for day, value in inputs.irradiation
                   if is_nonnegative_finite(value)}
    estimate = estimate_cycle_production(
        cycle_days=sorted(cycle_days),
        measured=_usable_energy_by_day(rows, inputs.operating_periods, first),
        irradiation=irradiation,
        reference_measured=_consolidated_energy_by_day(window_rows, inputs.operating_periods),
        meter_generation_kwh=bill.generation_cycle_kwh,
    )
    device_estimate = estimate_partial_devices(
        window_rows, sorted(cycle_days), irradiation, inputs.operating_periods
    )
    # A meter floor already covers part of an estimated subtotal; never add twice.
    floor = max(Decimal("0"), estimate.meter_floor_kwh - device_estimate.energy_kwh)
    production = estimate.measured_kwh + estimate.estimated_kwh + device_estimate.energy_kwh + floor
    quality = CycleDataQuality(
        missing_days=missing_days,
        provisional_days=provisional_days,
        incomplete_days=incomplete_days,
        unavailable_days=unavailable_days,
        estimated_days=estimate.estimated_days,
        estimated_production_kwh=estimate.estimated_kwh,
        meter_floor_kwh=floor,
        partial_device_days=partial_device_days,
        estimated_device_days=device_estimate.estimated_device_days,
        unresolved_device_days=device_estimate.unresolved_device_days,
        estimated_device_kwh=device_estimate.energy_kwh,
    )
    tariff_class, tariff_class_presumed = resolve_tariff_class(bill.tariff_class)
    intelligence = analyze_energy_cycle(
        bill=bill,
        cycle_production_kwh=production,
        expected_production_kwh=expected_production_kwh,
        missing_days=missing_days + incomplete_days + unavailable_days,
        provisional_days=provisional_days,
        # Dia estimado pelo sol conta como dia com produção; o piso do medidor
        # sozinho não (sem produção diária, a economia ficaria subestimada).
        production_days=production_days + estimate.estimated_days,
        partial_device_days=partial_device_days,
        full_tariff_without_taxes=inputs.full_tariff,
        # Classe exibida: a usada (lida ou presumida); NAO_IDENTIFICADA quando
        # a fatura foi lida sem classe reconhecida.
        tariff_class=tariff_class if tariff_class is not None else bill.tariff_class,
        tariff_class_presumed=tariff_class_presumed,
    )
    return PersistedCycleIntelligence(
        bill_id=confirmed_bill.id,
        plant_id=confirmed_bill.plant_id,
        reference_month=bill.reference_month,
        quality=quality,
        intelligence=intelligence,
    )
