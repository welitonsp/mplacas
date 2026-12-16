"""Registrar manutenções e ler cada uma com o seu efeito (ADR-107).

Leitura e escrita do diário; o cálculo do antes e depois fica em
``mplacas.maintenance.effect``. Toda consulta filtra por ``plant_id`` além
do contexto de RLS que quem chama aplica à sessão.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.data_quality import is_nonnegative_finite
from mplacas.db.models import DailyEnergy, Device, MaintenanceEvent
from mplacas.db.quality import usable_energy_predicates
from mplacas.maintenance.effect import (
    AFTER_DAYS,
    BEFORE_DAYS,
    MaintenanceEffect,
    assess_maintenance_effect,
)

KIND_CLEANING = "CLEANING"
KIND_TECHNICIAN_VISIT = "TECHNICIAN_VISIT"
KIND_OTHER = "OTHER"
KINDS = (KIND_CLEANING, KIND_TECHNICIAN_VISIT, KIND_OTHER)

KIND_LABELS = {
    KIND_CLEANING: "Limpeza",
    KIND_TECHNICIAN_VISIT: "Visita técnica",
    KIND_OTHER: "Manutenção",
}

SOURCE_TELEGRAM = "TELEGRAM"
SOURCE_API = "API"

NOTE_MAX_LENGTH = 280


class InvalidMaintenanceDateError(ValueError):
    """A data informada não existe ou está no futuro."""


@dataclass(frozen=True, slots=True)
class MaintenanceEntry:
    id: uuid.UUID
    occurred_on: date
    kind: str
    note: str | None
    source: str
    effect: MaintenanceEffect

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, "Manutenção")


_DATE_PATTERN = re.compile(r"^(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2}|\d{4}))?$")
_RELATIVE_DAYS = {"hoje": 0, "ontem": 1, "anteontem": 2}


def parse_occurred_on(token: str, *, today: date) -> date | None:
    """Lê ``hoje``, ``ontem``, ``anteontem``, ``dd/mm``, ``dd/mm/aa`` ou ``dd/mm/aaaa``.

    Devolve ``None`` quando o texto não parece uma data (aí ele é parte da
    observação). Levanta ``InvalidMaintenanceDateError`` para uma data que
    parece data mas não existe ou fica no futuro. Sem ano, vale a ocorrência
    mais recente que não esteja no futuro.
    """
    lowered = token.strip().lower()
    if lowered in _RELATIVE_DAYS:
        return today - timedelta(days=_RELATIVE_DAYS[lowered])
    match = _DATE_PATTERN.match(lowered)
    if match is None:
        return None
    day, month = int(match.group(1)), int(match.group(2))
    year_text = match.group(3)
    try:
        if year_text is None:
            candidate = date(today.year, month, day)
            if candidate > today:
                candidate = date(today.year - 1, month, day)
        else:
            year = int(year_text)
            if len(year_text) == 2:
                year += 2000
            candidate = date(year, month, day)
    except ValueError as exc:
        raise InvalidMaintenanceDateError(token) from exc
    if candidate > today:
        raise InvalidMaintenanceDateError(token)
    return candidate


def split_date_and_note(argument: str, *, today: date) -> tuple[date, str | None]:
    """Separa a data (primeira palavra, opcional) da observação."""
    text = argument.strip()
    if not text:
        return today, None
    first, _, rest = text.partition(" ")
    parsed = parse_occurred_on(first, today=today)
    if parsed is None:
        return today, _clean_note(text)
    return parsed, _clean_note(rest)


def _clean_note(text: str) -> str | None:
    cleaned = " ".join(text.split())
    return cleaned[:NOTE_MAX_LENGTH] or None


async def record_maintenance(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    occurred_on: date,
    kind: str,
    note: str | None,
    source: str,
) -> MaintenanceEvent:
    if kind not in KINDS:
        raise ValueError(f"unknown maintenance kind: {kind}")
    event = MaintenanceEvent(
        plant_id=plant_id,
        occurred_on=occurred_on,
        kind=kind,
        note=_clean_note(note) if note else None,
        source=source,
    )
    session.add(event)
    await session.flush()
    return event


async def delete_latest_maintenance(
    session: AsyncSession, *, plant_id: uuid.UUID
) -> MaintenanceEvent | None:
    """Apaga a manutenção registrada por último (para desfazer um engano)."""
    latest = await session.scalar(
        select(MaintenanceEvent)
        .where(MaintenanceEvent.plant_id == plant_id)
        .order_by(MaintenanceEvent.recorded_at.desc(), MaintenanceEvent.id.desc())
        .limit(1)
    )
    if latest is None:
        return None
    await session.execute(
        delete(MaintenanceEvent).where(
            MaintenanceEvent.id == latest.id, MaintenanceEvent.plant_id == plant_id
        )
    )
    await session.flush()
    return latest


async def delete_maintenance(
    session: AsyncSession, *, plant_id: uuid.UUID, event_id: uuid.UUID
) -> MaintenanceEvent | None:
    """Apaga uma manutenção da usina pelo id; ``None`` se não for dela."""
    event = await session.scalar(
        select(MaintenanceEvent).where(
            MaintenanceEvent.id == event_id, MaintenanceEvent.plant_id == plant_id
        )
    )
    if event is None:
        return None
    await session.execute(
        delete(MaintenanceEvent).where(
            MaintenanceEvent.id == event_id, MaintenanceEvent.plant_id == plant_id
        )
    )
    await session.flush()
    return event


async def list_maintenance(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    last_complete_day: date,
    limit: int | None = None,
    occurred_on: date | None = None,
) -> list[MaintenanceEntry]:
    """Manutenções da usina, da mais recente para a mais antiga, com o efeito."""
    query = (
        select(MaintenanceEvent)
        .where(MaintenanceEvent.plant_id == plant_id)
        .order_by(MaintenanceEvent.occurred_on.desc(), MaintenanceEvent.recorded_at.desc())
    )
    if occurred_on is not None:
        query = query.where(MaintenanceEvent.occurred_on == occurred_on)
    if limit is not None:
        query = query.limit(limit)
    events = list((await session.scalars(query)).all())
    if not events:
        return []

    start = min(event.occurred_on for event in events) - timedelta(days=BEFORE_DAYS)
    end = min(
        max(event.occurred_on for event in events) + timedelta(days=AFTER_DAYS),
        last_complete_day,
    )
    day_yields = await load_day_yields(session, plant_id=plant_id, start=start, end=end)
    return [
        MaintenanceEntry(
            id=event.id,
            occurred_on=event.occurred_on,
            kind=event.kind,
            note=event.note,
            source=event.source,
            effect=assess_maintenance_effect(
                occurred_on=event.occurred_on,
                day_yields=day_yields,
                last_complete_day=last_complete_day,
            ),
        )
        for event in events
    ]


async def load_day_yields(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> dict[date, Decimal]:
    """Produção da usina ÷ sol do dia, só nos dias completos.

    Um dia é completo quando todo inversor ativo naquele dia tem leitura
    consolidada e há irradiação medida maior que zero. Dia parcial ficaria
    com produção baixa demais e pareceria efeito da manutenção.
    """
    days = await load_complete_days(session, plant_id=plant_id, start=start, end=end)
    return {day: production / irradiation for day, (production, irradiation) in days.items()}


async def load_complete_production(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> dict[date, Decimal]:
    """Produção da usina (kWh) nos dias em que todo inversor ativo tem leitura consolidada."""
    if end < start:
        return {}
    devices = (
        await session.execute(
            select(Device.id, Device.active_from, Device.retired_on).where(
                Device.plant_id == plant_id,
                or_(Device.active_from.is_(None), Device.active_from <= end),
                or_(Device.retired_on.is_(None), Device.retired_on > start),
            )
        )
    ).all()
    if not devices:
        return {}

    rows = (
        await session.execute(
            select(DailyEnergy.device_id, DailyEnergy.production_date, DailyEnergy.energy_kwh)
            .join(Device, Device.id == DailyEnergy.device_id)
            .where(
                Device.plant_id == plant_id,
                DailyEnergy.production_date >= start,
                DailyEnergy.production_date <= end,
                *usable_energy_predicates(consolidated_only=True),
            )
        )
    ).all()
    production: dict[date, Decimal] = {}
    reported: dict[date, set[uuid.UUID]] = {}
    for device_id, production_date, energy in rows:
        if energy is None or not is_nonnegative_finite(energy):
            continue
        production[production_date] = production.get(production_date, Decimal(0)) + energy
        reported.setdefault(production_date, set()).add(device_id)

    complete: dict[date, Decimal] = {}
    for day, total in production.items():
        expected_devices = {
            device_id
            for device_id, active_from, retired_on in devices
            if (active_from is None or active_from <= day)
            and (retired_on is None or retired_on > day)
        }
        if not expected_devices or not expected_devices <= reported.get(day, set()):
            continue
        complete[day] = total
    return complete


async def load_complete_days(
    session: AsyncSession, *, plant_id: uuid.UUID, start: date, end: date
) -> dict[date, tuple[Decimal, Decimal]]:
    """Produção da usina (kWh) e sol do dia (kWh/m²) nos dias completos."""
    production = await load_complete_production(
        session, plant_id=plant_id, start=start, end=end
    )
    if not production:
        return {}
    climate = (
        await session.execute(
            select(
                DailyClimateObservationRecord.observation_date,
                DailyClimateObservationRecord.irradiation_kwh_m2,
            ).where(
                DailyClimateObservationRecord.plant_id == plant_id,
                DailyClimateObservationRecord.observation_date >= start,
                DailyClimateObservationRecord.observation_date <= end,
            )
        )
    ).all()

    complete: dict[date, tuple[Decimal, Decimal]] = {}
    for day, irradiation in climate:
        if day not in production:
            continue
        if irradiation is None or not is_nonnegative_finite(irradiation) or irradiation <= 0:
            continue
        complete[day] = (production[day], irradiation)
    return complete
