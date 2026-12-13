from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.db.models import Device, DeviceCapacityEvidence, Plant
from mplacas.photovoltaic.db_models import (
    DailyPvLossAssessmentRecord,
    DailyPvPerformanceRecord,
    SeasonalPvBaselineRecord,
)
from mplacas.photovoltaic.loss_taxonomy import (
    LOSS_TAXONOMY_MODEL_VERSION,
    DailyLossTaxonomyInput,
    LossCategory,
    classify_daily_losses,
)
from mplacas.photovoltaic.performance import PERFORMANCE_MODEL_VERSION
from mplacas.photovoltaic.poa import MODEL_VERSION as SOLAR_MODEL_VERSION
from mplacas.photovoltaic.seasonal_baseline import BASELINE_MODEL_VERSION


@dataclass(frozen=True, slots=True)
class LossTaxonomyComputationSummary:
    inserted: int
    updated: int
    unchanged: int
    skipped: int
    skip_reason: str | None = None


#: Chuva diária acima disto conta como chuva de limpeza e encerra o período seco.
CLEANING_RAIN_THRESHOLD_MM = Decimal("0.5")


def _reference_thermal_factor(baseline: SeasonalPvBaselineRecord | None) -> Decimal | None:
    """Efeito térmico típico gravado na linha de base (E-13); ausente nas antigas."""
    if baseline is None or not isinstance(baseline.assumptions_json, dict):
        return None
    raw = baseline.assumptions_json.get("reference_thermal_factor")
    if raw is None:
        return None
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        return None
    return value if value.is_finite() and value > 0 else None


def _consecutive_dry_days(
    rows: Sequence[DailyClimateObservationRecord], *, observation_date: date
) -> int:
    """Dias secos seguidos até ``observation_date``, desde a última chuva de limpeza.

    INT-AUD-2026-12 E-08: antes contava os dias secos da janela de 30 dias,
    mesmo intercalados com chuva. Um dia sem precipitação registrada também
    encerra a contagem, porque não dá para afirmar que foi seco.
    """
    precipitation_by_day = {row.observation_date: row.precipitation_mm for row in rows}
    streak = 0
    day = observation_date
    while True:
        precipitation = precipitation_by_day.get(day)
        if precipitation is None or precipitation > CLEANING_RAIN_THRESHOLD_MM:
            return streak
        streak += 1
        day -= timedelta(days=1)


#: Origem da AC gravada nas premissas do recorte quando vem da evidência DQ-003.
AC_CAPACITY_SOURCE_EVIDENCE = "DQ003_CAPACITY_EVIDENCE"


def _assumptions(category: LossCategory, *, ac_from_evidence: bool) -> dict[str, str]:
    assumptions = {
        "input_granularity": "DAILY",
        "technical_availability": "NOT_MEASURED",
        "interval_power": "UNAVAILABLE",
        "dry_day_precipitation_threshold_mm": "0.5",
    }
    # Só o recorte usa a AC. Sem evidência a premissa fica como antes, para que
    # usinas sem DQ-003 não tenham nenhum registro reescrito.
    if ac_from_evidence and category == LossCategory.CLIPPING:
        assumptions["ac_capacity_source"] = AC_CAPACITY_SOURCE_EVIDENCE
    return assumptions


async def _ac_capacity_for_day(
    session: AsyncSession, *, plant: Plant, observation_date: date
) -> tuple[Decimal | None, bool]:
    """AC da usina no dia: evidência DQ-003 vigente, senão a AC cadastrada.

    INT-002: a AC atual da usina misturava, depois de uma troca de inversor,
    a DC da época com a AC de hoje. A evidência DQ-003 tem vigência própria;
    quando cobre todos os inversores em operação no dia, a soma das máximas
    comprovadas é a AC daquele dia. Cobertura parcial não é somada (subestimaria
    a AC e inflaria a razão DC/AC); nesse caso vale a AC cadastrada, como antes.
    """
    device_ids = set(
        (
            await session.scalars(
                select(Device.id).where(
                    Device.plant_id == plant.id,
                    or_(Device.active_from.is_(None), Device.active_from <= observation_date),
                    or_(Device.retired_on.is_(None), Device.retired_on > observation_date),
                )
            )
        ).all()
    )
    if not device_ids:
        return plant.ac_capacity_kw, False
    evidence = (
        await session.execute(
            select(DeviceCapacityEvidence.device_id, DeviceCapacityEvidence.max_ac_output_kw).where(
                DeviceCapacityEvidence.device_id.in_(device_ids),
                DeviceCapacityEvidence.valid_from <= observation_date,
                DeviceCapacityEvidence.valid_until > observation_date,
            )
        )
    ).all()
    by_device = {device_id: max_ac for device_id, max_ac in evidence}
    if set(by_device) != device_ids:
        return plant.ac_capacity_kw, False
    return sum(by_device.values(), Decimal("0")), True


async def classify_and_persist_daily_losses(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    observation_date: date,
) -> LossTaxonomyComputationSummary:
    """Persist all taxonomy categories, including explicitly non-assessable ones."""
    plant = await session.get(Plant, plant_id)
    if plant is None:
        return LossTaxonomyComputationSummary(0, 0, 0, 1, "plant not found")

    performance_rows = (
        await session.scalars(
            select(DailyPvPerformanceRecord).where(
                DailyPvPerformanceRecord.plant_id == plant_id,
                DailyPvPerformanceRecord.observation_date == observation_date,
                DailyPvPerformanceRecord.performance_model_version
                == PERFORMANCE_MODEL_VERSION,
                # E-11: só o PR calculado com o modelo solar atual.
                DailyPvPerformanceRecord.solar_model_version == SOLAR_MODEL_VERSION,
            )
        )
    ).all()
    if not performance_rows:
        return LossTaxonomyComputationSummary(0, 0, 0, 1, "performance result unavailable")
    if len(performance_rows) > 1:
        return LossTaxonomyComputationSummary(
            0, 0, 0, 1, "performance solar model version is ambiguous"
        )
    performance = performance_rows[0]
    baseline = await session.scalar(
        select(SeasonalPvBaselineRecord).where(
            SeasonalPvBaselineRecord.plant_id == plant_id,
            SeasonalPvBaselineRecord.observation_date == observation_date,
            SeasonalPvBaselineRecord.baseline_model_version == BASELINE_MODEL_VERSION,
        )
    )
    climate_rows = (
        await session.scalars(
            select(DailyClimateObservationRecord).where(
                DailyClimateObservationRecord.plant_id == plant_id,
                DailyClimateObservationRecord.observation_date
                >= observation_date - timedelta(days=29),
                DailyClimateObservationRecord.observation_date <= observation_date,
                DailyClimateObservationRecord.source == performance.climate_source,
                DailyClimateObservationRecord.precipitation_mm.is_not(None),
            )
        )
    ).all()
    dry_days = _consecutive_dry_days(climate_rows, observation_date=observation_date)
    ac_capacity_kw, ac_from_evidence = await _ac_capacity_for_day(
        session, plant=plant, observation_date=observation_date
    )
    assessments = classify_daily_losses(
        DailyLossTaxonomyInput(
            performance_ratio=performance.performance_ratio,
            temperature_corrected_performance_ratio=(
                performance.temperature_corrected_performance_ratio
            ),
            reporting_availability_ratio=performance.reporting_availability_ratio,
            data_quality_status=performance.data_quality_status,
            measured_energy_kwh=performance.measured_energy_kwh,
            poa_irradiation_kwh_m2=performance.poa_irradiation_kwh_m2,
            dc_capacity_kwp=performance.dc_capacity_kwp,
            ac_capacity_kw=ac_capacity_kw,
            baseline_median_performance_ratio=(
                baseline.baseline_median_performance_ratio if baseline is not None else None
            ),
            baseline_degradation_status=(
                baseline.degradation_status if baseline is not None else None
            ),
            baseline_degradation_percent=(
                baseline.degradation_percent if baseline is not None else None
            ),
            target_clear_sky_index=(
                baseline.target_clear_sky_index if baseline is not None else None
            ),
            precipitation_sample_days=len(climate_rows),
            dry_days=dry_days,
            baseline_reference_thermal_factor=_reference_thermal_factor(baseline),
        )
    )
    existing_records = {
        row.category: row
        for row in (
            await session.scalars(
                select(DailyPvLossAssessmentRecord).where(
                    DailyPvLossAssessmentRecord.plant_id == plant_id,
                    DailyPvLossAssessmentRecord.observation_date == observation_date,
                    DailyPvLossAssessmentRecord.taxonomy_model_version
                    == LOSS_TAXONOMY_MODEL_VERSION,
                )
            )
        ).all()
    }
    inserted = updated = unchanged = 0
    for assessment in assessments:
        values = {
            "evidence_level": assessment.evidence_level.value,
            "performance_model_version": PERFORMANCE_MODEL_VERSION,
            "baseline_model_version": (
                BASELINE_MODEL_VERSION if baseline is not None else None
            ),
            "estimated_loss_percent": assessment.estimated_loss_percent,
            "evidence_codes": list(assessment.evidence_codes),
            "limitation": assessment.limitation,
            "assumptions_json": _assumptions(
                assessment.category, ac_from_evidence=ac_from_evidence
            ),
        }
        existing = existing_records.get(assessment.category.value)
        if existing is None:
            session.add(
                DailyPvLossAssessmentRecord(
                    plant_id=plant_id,
                    observation_date=observation_date,
                    category=assessment.category.value,
                    taxonomy_model_version=LOSS_TAXONOMY_MODEL_VERSION,
                    **values,
                )
            )
            inserted += 1
        elif all(getattr(existing, name) == value for name, value in values.items()):
            unchanged += 1
        else:
            for name, value in values.items():
                setattr(existing, name, value)
            updated += 1
    await session.flush()
    return LossTaxonomyComputationSummary(inserted, updated, unchanged, 0)
