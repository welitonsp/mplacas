from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.data_quality import is_nonnegative_finite, is_valid_daily_energy
from mplacas.db.dc_capacity_history import load_dc_capacity_on_day
from mplacas.db.models import DailyEnergy, Device, Plant
from mplacas.photovoltaic.db_models import (
    DailyPvPerformanceRecord,
    DailySolarModelResultRecord,
)
from mplacas.photovoltaic.performance import (
    AVAILABILITY_NATURE,
    PERFORMANCE_MODEL_VERSION,
    PERFORMANCE_RATIO_NATURE,
    PERFORMANCE_UNITS,
    UNCERTAINTY_NATURE,
    DailyPerformanceInput,
    DeviceDailyPerformanceInput,
    calculate_daily_performance,
)
from mplacas.photovoltaic.poa import MODEL_VERSION as SOLAR_MODEL_VERSION


@dataclass(frozen=True, slots=True)
class PerformanceComputationSummary:
    inserted: int
    updated: int
    unchanged: int
    skipped: int
    skip_reason: str | None = None


async def calculate_and_persist_daily_performance(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    observation_date: date,
) -> PerformanceComputationSummary:
    """Build one auditable daily PR result from energy and versioned POA."""
    plant = await session.get(Plant, plant_id)
    if plant is None:
        return PerformanceComputationSummary(0, 0, 0, 1, "plant not found")
    # Fail-closed como antes: sem DC válida da usina nada é calculado, nem
    # recalculado (os outros consumidores também tratariam a usina como sem DC).
    if (plant.installed_power_kwp is None
        or not is_nonnegative_finite(plant.installed_power_kwp)
        or plant.installed_power_kwp <= 0
    ):
        return PerformanceComputationSummary(0, 0, 0, 1, "plant DC capacity unavailable")
    solar_results = (
        await session.scalars(
            select(DailySolarModelResultRecord).where(
                DailySolarModelResultRecord.plant_id == plant_id,
                DailySolarModelResultRecord.observation_date == observation_date,
                DailySolarModelResultRecord.model_version == SOLAR_MODEL_VERSION,
            )
        )
    ).all()
    if not solar_results:
        return PerformanceComputationSummary(0, 0, 0, 1, "POA result unavailable")
    if len(solar_results) > 1:
        return PerformanceComputationSummary(0, 0, 0, 1, "POA climate source is ambiguous")
    solar = solar_results[0]
    if not is_nonnegative_finite(solar.poa_irradiation_kwh_m2) or solar.poa_irradiation_kwh_m2 <= 0:
        return PerformanceComputationSummary(0, 0, 0, 1, "POA irradiation is zero")

    existing = await session.scalar(
        select(DailyPvPerformanceRecord).where(
            DailyPvPerformanceRecord.plant_id == plant_id,
            DailyPvPerformanceRecord.observation_date == observation_date,
            DailyPvPerformanceRecord.solar_model_version == solar.model_version,
            DailyPvPerformanceRecord.performance_model_version
            == PERFORMANCE_MODEL_VERSION,
        )
    )
    # INT-002 (histórico de potência): um dia já calculado mantém a potência DC
    # da época. Recalcular (energia consolidada depois, POA corrigido) atualiza
    # energia, disponibilidade e PR, mas sobre a DC gravada no dia, nunca sobre a
    # atual: uma ampliação posterior não reescreve o PR do passado.
    # E-06: a primeira linha de uma versão nova do modelo solar herda a DC do
    # dia gravada pela versão anterior, para a troca de versão não reescrever o
    # passado com a potência atual.
    historical = existing or await session.scalar(
        select(DailyPvPerformanceRecord)
        .where(
            DailyPvPerformanceRecord.plant_id == plant_id,
            DailyPvPerformanceRecord.observation_date == observation_date,
            DailyPvPerformanceRecord.performance_model_version
            == PERFORMANCE_MODEL_VERSION,
        )
        .order_by(DailyPvPerformanceRecord.calculated_at.desc())
        .limit(1)
    )
    dc_capacity_kwp = (
        historical.dc_capacity_kwp
        if historical is not None
        and is_nonnegative_finite(historical.dc_capacity_kwp)
        and historical.dc_capacity_kwp > 0
        else plant.installed_power_kwp
    )

    device_rows = (
        await session.execute(
            select(
                Device.id,
                Device.dc_capacity_kwp,
                DailyEnergy.energy_kwh,
                DailyEnergy.status,
            )
            .outerjoin(
                DailyEnergy,
                and_(
                    DailyEnergy.device_id == Device.id,
                    DailyEnergy.production_date == observation_date,
                ),
            )
            .where(
                Device.plant_id == plant_id,
                or_(Device.active_from.is_(None), Device.active_from <= observation_date),
                or_(Device.retired_on.is_(None), Device.retired_on > observation_date),
            )
            .order_by(Device.serial_number)
        )
    ).all()
    # Histórico de DC: um dia antigo recalculado usa a potência de cada
    # inversor vigente no dia, não a do cadastro de hoje.
    dc_on_day = await load_dc_capacity_on_day(
        session,
        {device_id: dc_capacity for device_id, dc_capacity, _, _ in device_rows},
        observation_date,
    )
    devices = tuple(
        DeviceDailyPerformanceInput(
            device_id=str(device_id),
            dc_capacity_kwp=dc_on_day.get(device_id, dc_capacity),
            energy_kwh=energy,
            data_status=status.value if status is not None else None,
        )
        for device_id, dc_capacity, energy, status in device_rows
    )
    if not any(
        device.energy_kwh is not None
        and device.data_status in {"CONSOLIDATED", "PROVISIONAL", "INCOMPLETE"}
        for device in devices
    ):
        return PerformanceComputationSummary(0, 0, 0, 1, "measured energy unavailable")

    if any(
        device.energy_kwh is not None
        and device.data_status in {"CONSOLIDATED", "PROVISIONAL", "INCOMPLETE"}
        and not is_valid_daily_energy(device.energy_kwh)
        for device in devices
    ):
        return PerformanceComputationSummary(0, 0, 0, 1, "invalid measured energy")

    result = calculate_daily_performance(
        DailyPerformanceInput(
            plant_id=str(plant_id),
            observation_date=observation_date,
            plant_dc_capacity_kwp=dc_capacity_kwp,
            poa_irradiation_kwh_m2=solar.poa_irradiation_kwh_m2,
            temperature_adjusted_poa_equivalent_kwh_m2=(
                solar.temperature_adjusted_poa_equivalent_kwh_m2
            ),
            solar_model_version=solar.model_version,
            climate_source=solar.climate_source,
            devices=devices,
        )
    )
    values = {
        "climate_source": solar.climate_source,
        "performance_ratio_nature": PERFORMANCE_RATIO_NATURE,
        "availability_nature": AVAILABILITY_NATURE,
        "uncertainty_percent": None,
        "uncertainty_nature": UNCERTAINTY_NATURE,
        "measured_energy_kwh": result.measured_energy_kwh,
        "dc_capacity_kwp": dc_capacity_kwp,
        "poa_irradiation_kwh_m2": solar.poa_irradiation_kwh_m2,
        "final_yield_kwh_per_kwp": result.final_yield_kwh_per_kwp,
        "reference_yield_hours": result.reference_yield_hours,
        "performance_ratio": result.performance_ratio,
        "temperature_corrected_performance_ratio": (
            result.temperature_corrected_performance_ratio
        ),
        "reporting_availability_ratio": result.reporting_availability_ratio,
        "reporting_device_count": result.reporting_device_count,
        "configured_device_count": result.configured_device_count,
        "reporting_capacity_kwp": result.reporting_capacity_kwp,
        "configured_device_capacity_kwp": result.configured_device_capacity_kwp,
        "data_quality_status": result.data_quality_status,
        "quality_flags": list(result.quality_flags),
        "units_json": dict(PERFORMANCE_UNITS),
        "assumptions_json": {
            "reference_irradiance_kw_m2": "1.000",
            "energy_boundary": "AC_DAILY_DEVICE_SUM",
            "availability_basis": AVAILABILITY_NATURE,
        },
    }
    if existing is None:
        session.add(
            DailyPvPerformanceRecord(
                plant_id=plant_id,
                observation_date=observation_date,
                solar_model_version=solar.model_version,
                performance_model_version=PERFORMANCE_MODEL_VERSION,
                **values,
            )
        )
        await session.flush()
        return PerformanceComputationSummary(1, 0, 0, 0)
    if all(getattr(existing, name) == value for name, value in values.items()):
        return PerformanceComputationSummary(0, 0, 1, 0)
    for name, value in values.items():
        setattr(existing, name, value)
    await session.flush()
    return PerformanceComputationSummary(0, 1, 0, 0)
