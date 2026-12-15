"""Comparação entre os inversores da mesma usina (ADR-106).

Até o ADR-106 cada inversor só era comparado com a própria mediana (ADR-074,
Restrição 2). O dono pediu em 15/12/2026 o contrário também: saber quando a
produção de um inversor em relação ao outro muda (ex.: de ~75% para 55%),
para ver se um conserto funcionou ou se um inversor piorou.

A razão entre dois inversores muda com o tempo do dia, não só com defeito: na
usina de referência o inversor fraco faz ~55% do outro em dia claro e ~90% em
dia nublado (ele chega ao teto antes). Comparar a semana com o mês anterior
sem olhar o sol daria alarme a cada semana ensolarada. Por isso cada dia
recente é comparado só com dias do histórico de **sol parecido**, medido pela
produção por kWp do inversor de referência no próprio dia (sem depender da
coleta de clima).

Regra, por inversor comparado com o de referência:

- Dias usados: os dois reportaram leitura consolidada e o de referência fez
  pelo menos ``MIN_REFERENCE_KWH_PER_KWP`` (dias de chuva forte ficam fora).
- Janela recente: ``RECENT_DAYS`` dias até o dia pedido. Histórico: os
  ``BASELINE_DAYS`` dias antes dela.
- Para cada dia recente, o "normal" é a mediana da razão nos dias do histórico
  cuja produção por kWp do de referência ficou a até
  ``SIMILAR_SUN_TOLERANCE`` da do dia. Precisa de ``MIN_SIMILAR_DAYS`` dias.
- Razão recente = soma do inversor / soma do de referência nos dias com
  "normal"; razão normal = média dos "normais" pesada pela produção do de
  referência. Precisa de ``MIN_RECENT_DAYS`` dias.
- Mudança = recente − normal, em pontos percentuais. Abaixo de
  ``-CHANGE_THRESHOLD_POINTS`` a diferença aumentou; acima de
  ``+CHANGE_THRESHOLD_POINTS``, diminuiu.

Os limites foram testados nos dados reais da usina de referência
(16/08/2024 a 14/12/2026): pegam a queda de 27/09/2024 em 3 dias e a melhora
de 25/06/2025, e não dão nenhum aviso falso de julho/2025 a dezembro/2026.

Inversor de referência: o de maior produção média por kWp na janela toda
(empate: o primeiro pelo número de série). Os inversores continuam listados
pelo número de série; ninguém é reordenado por desempenho.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.data_quality import is_nonnegative_finite
from mplacas.db.dc_capacity_history import dc_capacity_on_day
from mplacas.db.models import DailyEnergy, Device, DeviceDcCapacityChange
from mplacas.db.quality import usable_energy_predicates

RECENT_DAYS = 7
BASELINE_DAYS = 60
MIN_REFERENCE_KWH_PER_KWP = Decimal("0.5")
SIMILAR_SUN_TOLERANCE = Decimal("0.15")
MIN_SIMILAR_DAYS = 3
MIN_RECENT_DAYS = 5
CHANGE_THRESHOLD_POINTS = Decimal(12)

#: Menos de dois inversores ativos: não há o que comparar.
SINGLE_DEVICE_REASON = "SINGLE_DEVICE"
#: Algum inversor sem potência DC cadastrada (sem ela, inversores de tamanhos
#: diferentes não se comparam). Se nenhum tiver, compara em kWh.
MISSING_DC_CAPACITY_REASON = "MISSING_DC_CAPACITY"
#: Poucos dias recentes ou poucos dias de sol parecido no histórico.
INSUFFICIENT_HISTORY_REASON = "INSUFFICIENT_HISTORY"

CHANGE_STABLE = "STABLE"
CHANGE_WORSENED = "WORSENED"
CHANGE_IMPROVED = "IMPROVED"
CHANGE_UNKNOWN = "UNKNOWN"

_HUNDRED = Decimal(100)
_ONE_DECIMAL = Decimal("0.1")


@dataclass(frozen=True, slots=True)
class DeviceComparison:
    """Um inversor contra o de referência."""

    device_id: uuid.UUID
    serial_number: str
    #: Produção do inversor em % da do de referência na janela recente.
    recent_ratio_percent: Decimal | None
    #: A mesma razão em dias de sol parecido no histórico.
    usual_ratio_percent: Decimal | None
    #: recent − usual, em pontos percentuais.
    change_points: Decimal | None
    change_status: str
    recent_days_used: int
    unavailable_reason: str | None


@dataclass(frozen=True, slots=True)
class InverterComparison:
    end_date: date
    unavailable_reason: str | None
    reference_device_id: uuid.UUID | None
    reference_serial_number: str | None
    comparisons: tuple[DeviceComparison, ...]
    recent_days: int = RECENT_DAYS
    baseline_days: int = BASELINE_DAYS
    change_threshold_points: Decimal = CHANGE_THRESHOLD_POINTS

    @property
    def available(self) -> bool:
        return self.unavailable_reason is None

    def changed(self) -> tuple[DeviceComparison, ...]:
        return tuple(
            item
            for item in self.comparisons
            if item.change_status in (CHANGE_WORSENED, CHANGE_IMPROVED)
        )


def _unavailable(end_date: date, reason: str) -> InverterComparison:
    return InverterComparison(
        end_date=end_date,
        unavailable_reason=reason,
        reference_device_id=None,
        reference_serial_number=None,
        comparisons=(),
    )


def assess_inverter_comparison(
    *,
    devices: Sequence[tuple[uuid.UUID, str]],
    production: Mapping[uuid.UUID, Mapping[date, Decimal]],
    end_date: date,
    minimum_reference_production: Decimal = MIN_REFERENCE_KWH_PER_KWP,
) -> InverterComparison:
    """Compara cada inversor com o de referência. Puro, sem I/O.

    ``devices`` vem na ordem do número de série. ``production`` é a produção
    de cada dia já normalizada (kWh/kWp, ou kWh quando nenhum inversor tem
    potência DC), só com leituras válidas.
    """
    if len(devices) < 2:
        return _unavailable(end_date, SINGLE_DEVICE_REASON)

    recent_start = end_date - timedelta(days=RECENT_DAYS - 1)
    baseline_start = recent_start - timedelta(days=BASELINE_DAYS)

    def in_window(device_id: uuid.UUID) -> dict[date, Decimal]:
        return {
            day: value
            for day, value in production.get(device_id, {}).items()
            if baseline_start <= day <= end_date and is_nonnegative_finite(value)
        }

    window = {device_id: in_window(device_id) for device_id, _serial in devices}
    averages = {
        device_id: sum(values.values(), Decimal(0)) / len(values)
        for device_id, values in window.items()
        if values
    }
    if not averages:
        return _unavailable(end_date, INSUFFICIENT_HISTORY_REASON)
    best = max(averages.values())
    reference_id, reference_serial = next(
        (device_id, serial) for device_id, serial in devices if averages.get(device_id) == best
    )
    reference = window[reference_id]

    comparisons: list[DeviceComparison] = []
    for device_id, serial in devices:
        if device_id == reference_id:
            continue
        comparisons.append(
            _compare(
                device_id=device_id,
                serial_number=serial,
                device=window[device_id],
                reference=reference,
                recent_start=recent_start,
                minimum_reference_production=minimum_reference_production,
            )
        )

    return InverterComparison(
        end_date=end_date,
        unavailable_reason=None,
        reference_device_id=reference_id,
        reference_serial_number=reference_serial,
        comparisons=tuple(comparisons),
    )


def _compare(
    *,
    device_id: uuid.UUID,
    serial_number: str,
    device: Mapping[date, Decimal],
    reference: Mapping[date, Decimal],
    recent_start: date,
    minimum_reference_production: Decimal,
) -> DeviceComparison:
    shared = {
        day: (reference[day], device[day])
        for day in reference.keys() & device.keys()
        if reference[day] >= minimum_reference_production and reference[day] > 0
    }
    baseline = [(ref, value / ref) for day, (ref, value) in shared.items() if day < recent_start]
    recent = sorted((day, values) for day, values in shared.items() if day >= recent_start)

    device_sum = Decimal(0)
    reference_sum = Decimal(0)
    usual_weighted = Decimal(0)
    used = 0
    for _day, (ref, value) in recent:
        similar = [
            ratio
            for base_ref, ratio in baseline
            if abs(base_ref - ref) <= SIMILAR_SUN_TOLERANCE * ref
        ]
        if len(similar) < MIN_SIMILAR_DAYS:
            continue
        used += 1
        device_sum += value
        reference_sum += ref
        usual_weighted += median(similar) * ref

    if used < MIN_RECENT_DAYS or reference_sum <= 0:
        return DeviceComparison(
            device_id=device_id,
            serial_number=serial_number,
            recent_ratio_percent=None,
            usual_ratio_percent=None,
            change_points=None,
            change_status=CHANGE_UNKNOWN,
            recent_days_used=used,
            unavailable_reason=INSUFFICIENT_HISTORY_REASON,
        )

    # Uma casa decimal: o que a tela e o resumo mostram é o que decide o aviso.
    recent_ratio = (device_sum / reference_sum * _HUNDRED).quantize(_ONE_DECIMAL, ROUND_HALF_UP)
    usual_ratio = (usual_weighted / reference_sum * _HUNDRED).quantize(_ONE_DECIMAL, ROUND_HALF_UP)
    change = recent_ratio - usual_ratio
    if change <= -CHANGE_THRESHOLD_POINTS:
        status = CHANGE_WORSENED
    elif change >= CHANGE_THRESHOLD_POINTS:
        status = CHANGE_IMPROVED
    else:
        status = CHANGE_STABLE
    return DeviceComparison(
        device_id=device_id,
        serial_number=serial_number,
        recent_ratio_percent=recent_ratio,
        usual_ratio_percent=usual_ratio,
        change_points=change,
        change_status=status,
        recent_days_used=used,
        unavailable_reason=None,
    )


async def gather_inverter_comparison(
    session: AsyncSession, *, plant_id: uuid.UUID, end_date: date
) -> InverterComparison:
    """Carrega as leituras da janela e chama ``assess_inverter_comparison``."""
    recent_start = end_date - timedelta(days=RECENT_DAYS - 1)
    baseline_start = recent_start - timedelta(days=BASELINE_DAYS)

    device_rows = (
        await session.execute(
            select(Device.id, Device.serial_number, Device.dc_capacity_kwp)
            .where(
                Device.plant_id == plant_id,
                or_(Device.active_from.is_(None), Device.active_from <= end_date),
                or_(Device.retired_on.is_(None), Device.retired_on > end_date),
            )
            .order_by(Device.serial_number)
        )
    ).all()
    devices = [(device_id, serial) for device_id, serial, _dc in device_rows]
    if len(devices) < 2:
        return _unavailable(end_date, SINGLE_DEVICE_REASON)

    current_dc = {device_id: dc for device_id, _serial, dc in device_rows}
    usable_dc = {
        device_id: dc
        for device_id, dc in current_dc.items()
        if dc is not None and is_nonnegative_finite(dc) and dc > 0
    }
    if usable_dc and len(usable_dc) != len(current_dc):
        return _unavailable(end_date, MISSING_DC_CAPACITY_REASON)
    normalize = bool(usable_dc)

    energy_rows = (
        await session.execute(
            select(DailyEnergy.device_id, DailyEnergy.production_date, DailyEnergy.energy_kwh)
            .join(Device, Device.id == DailyEnergy.device_id)
            .where(
                DailyEnergy.device_id.in_([device_id for device_id, _ in devices]),
                DailyEnergy.production_date >= baseline_start,
                DailyEnergy.production_date <= end_date,
                *usable_energy_predicates(consolidated_only=True),
            )
        )
    ).all()

    changes: list[DeviceDcCapacityChange] = []
    if normalize:
        changes = list(
            (
                await session.scalars(
                    select(DeviceDcCapacityChange).where(
                        DeviceDcCapacityChange.device_id.in_(list(current_dc)),
                        DeviceDcCapacityChange.changed_on > baseline_start,
                    )
                )
            ).all()
        )

    totals: dict[uuid.UUID, dict[date, Decimal]] = {}
    for device_id, production_date, energy in energy_rows:
        if energy is None:
            continue
        day_totals = totals.setdefault(device_id, {})
        day_totals[production_date] = day_totals.get(production_date, Decimal(0)) + energy

    production: dict[uuid.UUID, dict[date, Decimal]] = {}
    dc_cache: dict[date, dict[uuid.UUID, Decimal | None]] = {}
    for device_id, by_day in totals.items():
        normalized: dict[date, Decimal] = {}
        for day, energy in by_day.items():
            if not normalize:
                normalized[day] = energy
                continue
            if day not in dc_cache:
                dc_cache[day] = dc_capacity_on_day(current_dc, changes, day)
            dc = dc_cache[day].get(device_id)
            if dc is None or not is_nonnegative_finite(dc) or dc <= 0:
                continue
            normalized[day] = energy / dc
        production[device_id] = normalized

    return assess_inverter_comparison(
        devices=devices,
        production=production,
        end_date=end_date,
        minimum_reference_production=(
            MIN_REFERENCE_KWH_PER_KWP if normalize else Decimal("0.000001")
        ),
    )
