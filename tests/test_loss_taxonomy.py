from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.db.base import Base
from mplacas.db.models import Device, DeviceCapacityEvidence, Plant
from mplacas.organizations.db_models import DEFAULT_ORGANIZATION_ID, OrganizationRecord
from mplacas.photovoltaic.db_models import (
    DailyPvLossAssessmentRecord,
    DailyPvPerformanceRecord,
    SeasonalPvBaselineRecord,
)
from mplacas.photovoltaic.loss_taxonomy import (
    EvidenceLevel,
    LossCategory,
    DailyLossTaxonomyInput,
    classify_daily_losses,
)
from mplacas.photovoltaic.loss_taxonomy_service import (
    _consecutive_dry_days,
    _reference_thermal_factor,
    classify_and_persist_daily_losses,
)
from mplacas.photovoltaic.performance import PERFORMANCE_MODEL_VERSION
from mplacas.photovoltaic.poa import MODEL_VERSION as SOLAR_MODEL_VERSION
from mplacas.photovoltaic.seasonal_baseline import BASELINE_MODEL_VERSION


def _input(**overrides) -> DailyLossTaxonomyInput:
    values = {
        "performance_ratio": Decimal("0.7200"),
        "temperature_corrected_performance_ratio": Decimal("0.8000"),
        "reporting_availability_ratio": Decimal("1.0000"),
        "data_quality_status": "FINAL",
        "measured_energy_kwh": Decimal("40"),
        "poa_irradiation_kwh_m2": Decimal("6"),
        "dc_capacity_kwp": Decimal("10"),
        "ac_capacity_kw": Decimal("8"),
        "baseline_median_performance_ratio": Decimal("0.8500"),
        "baseline_degradation_status": "DEGRADED",
        "baseline_degradation_percent": Decimal("-5.50"),
        "target_clear_sky_index": Decimal("0.95"),
        "precipitation_sample_days": 30,
        "dry_days": 25,
    }
    values.update(overrides)
    return DailyLossTaxonomyInput(**values)


def _by_category(data: DailyLossTaxonomyInput):
    return {assessment.category: assessment for assessment in classify_daily_losses(data)}


def test_taxonomy_separates_evidence_for_all_required_loss_categories() -> None:
    result = _by_category(_input())

    assert set(result) == set(LossCategory)
    assert result[LossCategory.COMMUNICATION].evidence_level == EvidenceLevel.NOT_DETECTED
    assert result[LossCategory.CLIPPING].evidence_level == EvidenceLevel.POSSIBLE
    assert result[LossCategory.SOILING].evidence_level == EvidenceLevel.POSSIBLE
    assert result[LossCategory.SHADING].evidence_level == EvidenceLevel.NOT_ASSESSABLE
    assert result[LossCategory.TEMPERATURE].evidence_level == EvidenceLevel.LIKELY
    assert result[LossCategory.DEGRADATION].evidence_level == EvidenceLevel.LIKELY
    assert result[LossCategory.UNEXPLAINED].evidence_level == EvidenceLevel.NOT_DETECTED


def test_incomplete_reporting_is_communication_not_technical_unavailability() -> None:
    result = _by_category(
        _input(
            reporting_availability_ratio=Decimal("0.50"),
            data_quality_status="INCOMPLETE",
            measured_energy_kwh=Decimal("0"),
        )
    )

    assert result[LossCategory.COMMUNICATION].evidence_level == EvidenceLevel.LIKELY
    assert result[LossCategory.COMMUNICATION].estimated_loss_percent == Decimal("50.00")
    assert result[LossCategory.UNAVAILABILITY].evidence_level == EvidenceLevel.NOT_DETECTED


def test_zero_energy_with_complete_reporting_is_likely_unavailability_signal() -> None:
    result = _by_category(
        _input(
            measured_energy_kwh=Decimal("0"),
            performance_ratio=Decimal("0"),
            temperature_corrected_performance_ratio=None,
        )
    )

    unavailable = result[LossCategory.UNAVAILABILITY]
    assert unavailable.evidence_level == EvidenceLevel.LIKELY
    assert unavailable.estimated_loss_percent == Decimal("100.00")
    assert unavailable.limitation == "interval operating states are unavailable"


def test_missing_interval_and_weather_inputs_fail_to_not_assessable() -> None:
    result = _by_category(
        _input(
            ac_capacity_kw=None,
            temperature_corrected_performance_ratio=None,
            baseline_median_performance_ratio=None,
            baseline_degradation_status=None,
            baseline_degradation_percent=None,
            target_clear_sky_index=None,
            precipitation_sample_days=0,
            dry_days=0,
        )
    )

    assert result[LossCategory.CLIPPING].evidence_level == EvidenceLevel.NOT_ASSESSABLE
    assert result[LossCategory.SOILING].evidence_level == EvidenceLevel.NOT_ASSESSABLE
    assert result[LossCategory.TEMPERATURE].evidence_level == EvidenceLevel.NOT_ASSESSABLE
    assert result[LossCategory.DEGRADATION].evidence_level == EvidenceLevel.NOT_ASSESSABLE
    assert result[LossCategory.UNEXPLAINED].evidence_level == EvidenceLevel.NOT_ASSESSABLE


def _performance(plant_id, target: date) -> DailyPvPerformanceRecord:
    return DailyPvPerformanceRecord(
        plant_id=plant_id,
        observation_date=target,
        solar_model_version=SOLAR_MODEL_VERSION,
        performance_model_version=PERFORMANCE_MODEL_VERSION,
        climate_source="OPEN_METEO",
        performance_ratio_nature="TEST_PR",
        availability_nature="TEST_PROXY",
        uncertainty_percent=None,
        uncertainty_nature="NOT_QUANTIFIED",
        measured_energy_kwh=Decimal("40"),
        dc_capacity_kwp=Decimal("10"),
        poa_irradiation_kwh_m2=Decimal("6"),
        final_yield_kwh_per_kwp=Decimal("4"),
        reference_yield_hours=Decimal("5"),
        performance_ratio=Decimal("0.72"),
        temperature_corrected_performance_ratio=Decimal("0.80"),
        reporting_availability_ratio=Decimal("1"),
        reporting_device_count=1,
        configured_device_count=1,
        reporting_capacity_kwp=Decimal("10"),
        configured_device_capacity_kwp=Decimal("10"),
        data_quality_status="FINAL",
        quality_flags=[],
        units_json={"performance_ratio": "ratio"},
        assumptions_json={"test": "true"},
    )


@pytest.mark.asyncio
async def test_taxonomy_service_persists_eight_idempotent_assessments() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    target = date(2026, 7, 30)

    async with factory() as session:
        session.add(
            OrganizationRecord(
                id=DEFAULT_ORGANIZATION_ID,
                name="Default",
                slug="default-loss-taxonomy",
                active=True,
            )
        )
        plant = Plant(name="Loss plant", ac_capacity_kw=Decimal("8"))
        session.add(plant)
        await session.flush()
        session.add(_performance(plant.id, target))
        session.add_all(
            [
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=target - timedelta(days=offset),
                    precipitation_mm=Decimal("0"),
                    source="OPEN_METEO",
                )
                for offset in range(30)
            ]
        )
        await session.flush()

        first = await classify_and_persist_daily_losses(
            session, plant_id=plant.id, observation_date=target
        )
        second = await classify_and_persist_daily_losses(
            session, plant_id=plant.id, observation_date=target
        )
        await session.commit()

        assert first.inserted == 8
        assert second.unchanged == 8
        records = (await session.scalars(select(DailyPvLossAssessmentRecord))).all()
        assert {record.category for record in records} == {
            category.value for category in LossCategory
        }
        shading = next(record for record in records if record.category == "SHADING")
        assert shading.evidence_level == "NOT_ASSESSABLE"
        assert shading.estimated_loss_percent is None

    await engine.dispose()


def test_missing_temperature_does_not_fake_soiling_or_unexplained_loss() -> None:
    """INT-AUD-2026-12 E-02: dia sem temperatura (só PR bruto) contra linha de
    base bruta com o mesmo desempenho físico não acusa perda."""
    result = _by_category(
        _input(
            performance_ratio=Decimal("0.8000"),
            temperature_corrected_performance_ratio=None,
            baseline_median_performance_ratio=Decimal("0.8000"),
            baseline_degradation_status="STABLE",
            baseline_degradation_percent=Decimal("0.00"),
        )
    )

    assert result[LossCategory.SOILING].evidence_level == EvidenceLevel.NOT_DETECTED
    assert result[LossCategory.UNEXPLAINED].evidence_level == EvidenceLevel.NOT_DETECTED


def test_day_with_temperature_is_compared_on_the_raw_basis() -> None:
    """E-02: dia e linha de base na mesma base (PR bruto). O déficit bruto de 10%
    (0,72 contra a mediana bruta 0,80) inclui a anomalia térmica do dia frente à
    mediana sazonal; sem o efeito térmico da referência, a limitação de SOILING
    declara isso (com ele, ver os testes do E-13)."""
    result = _by_category(
        _input(
            performance_ratio=Decimal("0.7200"),
            temperature_corrected_performance_ratio=Decimal("0.8000"),
            baseline_median_performance_ratio=Decimal("0.8000"),
            baseline_degradation_status="STABLE",
            baseline_degradation_percent=Decimal("0.00"),
        )
    )

    soiling = result[LossCategory.SOILING]
    assert soiling.evidence_level == EvidenceLevel.POSSIBLE
    assert soiling.estimated_loss_percent == Decimal("10.00")
    assert "thermal anomaly" in (soiling.limitation or "")


def test_hot_clear_day_without_dirt_is_not_soiling() -> None:
    """INT-AUD-2026-12 E-13, caso golden: dia claro muito quente, período seco.
    O PR bruto cai 4,3% contra a mediana (0,7656 contra 0,80) só pelo calor:
    o PR corrigido (0,87) com o efeito térmico normal do mês (0,92) dá 0,8004,
    sem déficit. Sem descontar a anomalia, isso virava sujeira possível."""
    hot_day = _input(
        performance_ratio=Decimal("0.7656"),
        temperature_corrected_performance_ratio=Decimal("0.8700"),
        baseline_median_performance_ratio=Decimal("0.8000"),
        baseline_degradation_status="STABLE",
        baseline_degradation_percent=Decimal("0.00"),
    )
    assert _by_category(hot_day)[LossCategory.SOILING].evidence_level == (
        EvidenceLevel.POSSIBLE
    )

    soiling = _by_category(
        dataclasses.replace(hot_day, baseline_reference_thermal_factor=Decimal("0.9200"))
    )[LossCategory.SOILING]
    assert soiling.evidence_level == EvidenceLevel.NOT_DETECTED


def test_dirt_signal_survives_once_the_thermal_anomaly_is_removed() -> None:
    """E-13: dia com o calor normal do mês e PR corrigido baixo segue sujeira
    possível; a limitação diz que a anomalia térmica foi descontada."""
    soiling = _by_category(
        _input(
            performance_ratio=Decimal("0.7360"),
            temperature_corrected_performance_ratio=Decimal("0.8000"),
            baseline_median_performance_ratio=Decimal("0.8000"),
            baseline_degradation_status="STABLE",
            baseline_degradation_percent=Decimal("0.00"),
            baseline_reference_thermal_factor=Decimal("0.9200"),
        )
    )[LossCategory.SOILING]
    assert soiling.evidence_level == EvidenceLevel.POSSIBLE
    # 0,80 × 0,92 ÷ 0,80 − 1 = −8%.
    assert soiling.estimated_loss_percent == Decimal("8.00")
    assert "THERMAL_ANOMALY_REMOVED" in soiling.evidence_codes
    assert soiling.limitation == (
        "rain is a proxy, no cleaning or soiling sensor; thermal anomaly vs reference removed"
    )


def test_reference_thermal_factor_is_read_from_the_baseline_assumptions() -> None:
    from types import SimpleNamespace

    assert _reference_thermal_factor(None) is None
    for raw in (None, "abc", "NaN", "0", "-1"):
        baseline = SimpleNamespace(assumptions_json={"reference_thermal_factor": raw})
        assert _reference_thermal_factor(baseline) is None  # type: ignore[arg-type]
    baseline = SimpleNamespace(assumptions_json={"reference_thermal_factor": "0.9150"})
    assert _reference_thermal_factor(baseline) == Decimal("0.9150")  # type: ignore[arg-type]


def _climate(plant_id, day: date, precipitation: str | None) -> DailyClimateObservationRecord:
    return DailyClimateObservationRecord(
        plant_id=plant_id,
        observation_date=day,
        precipitation_mm=Decimal(precipitation) if precipitation is not None else None,
        source="OPEN_METEO",
    )


def test_dry_period_counts_consecutive_days_since_the_last_cleaning_rain() -> None:
    """INT-AUD-2026-12 E-08: 27 dias secos em 30, mas choveu há 3 dias, não
    é período seco prolongado. Chuvisco até 0,5 mm não limpa o painel."""
    target = date(2026, 7, 30)
    plant_id = None
    rows = [_climate(plant_id, target - timedelta(days=offset), "0") for offset in range(30)]
    rows[3] = _climate(plant_id, target - timedelta(days=3), "12.40")
    rows[1] = _climate(plant_id, target - timedelta(days=1), "0.50")

    assert _consecutive_dry_days(rows, observation_date=target) == 3
    assert _consecutive_dry_days(rows[4:], observation_date=target) == 0


def test_missing_precipitation_day_ends_the_dry_streak() -> None:
    target = date(2026, 7, 30)
    rows = [
        _climate(None, target - timedelta(days=offset), "0")
        for offset in range(30)
        if offset != 5
    ]
    assert _consecutive_dry_days(rows, observation_date=target) == 5
    assert _consecutive_dry_days(
        [_climate(None, target, "0")] * 1 + [_climate(None, target - timedelta(days=1), None)],
        observation_date=target,
    ) == 1


@pytest.mark.asyncio
async def test_rain_inside_the_window_blocks_possible_soiling() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    target = date(2026, 7, 30)

    async with factory() as session:
        plant = Plant(name="Loss plant", ac_capacity_kw=Decimal("8"))
        session.add(plant)
        await session.flush()
        session.add(_performance(plant.id, target))
        session.add_all(
            [
                _climate(
                    plant.id,
                    target - timedelta(days=offset),
                    "15" if offset == 4 else "0",
                )
                for offset in range(30)
            ]
        )
        await session.flush()

        await classify_and_persist_daily_losses(
            session, plant_id=plant.id, observation_date=target
        )
        soiling = await session.scalar(
            select(DailyPvLossAssessmentRecord).where(
                DailyPvLossAssessmentRecord.category == "SOILING"
            )
        )
        assert soiling is not None
        assert soiling.evidence_level == "NOT_DETECTED"
    await engine.dispose()


@pytest.mark.asyncio
async def test_taxonomy_ignores_performance_of_an_older_solar_model() -> None:
    """E-11: o PR de outro modelo solar não é ambiguidade nem fallback."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    target = date(2026, 7, 30)

    async with factory() as session:
        plant = Plant(name="Loss plant", ac_capacity_kw=Decimal("8"))
        session.add(plant)
        await session.flush()
        old = _performance(plant.id, target)
        old.solar_model_version = "MPLACAS_OLD_SOLAR_MODEL"
        session.add_all([old, _performance(plant.id, target)])
        session.add_all(
            [_climate(plant.id, target - timedelta(days=offset), "0") for offset in range(30)]
        )
        await session.flush()

        summary = await classify_and_persist_daily_losses(
            session, plant_id=plant.id, observation_date=target
        )
        assert summary.inserted == 8

        only_old = Plant(name="Old model plant", ac_capacity_kw=Decimal("8"))
        session.add(only_old)
        await session.flush()
        stale = _performance(only_old.id, target)
        stale.solar_model_version = "MPLACAS_OLD_SOLAR_MODEL"
        session.add(stale)
        await session.flush()
        skipped = await classify_and_persist_daily_losses(
            session, plant_id=only_old.id, observation_date=target
        )
        assert skipped.skip_reason == "performance result unavailable"
    await engine.dispose()


_BASELINE_REQUIRED = {
    "performance_model_version": PERFORMANCE_MODEL_VERSION,
    "metric_nature": "TEST",
    "clear_sky_index_nature": "TEST",
    "season_key": "JJA",
    "reference_start_date": date(2025, 6, 1),
    "reference_end_date": date(2025, 8, 31),
    "baseline_sample_count": 60,
    "baseline_excluded_count": 0,
    "comparison_start_date": date(2026, 7, 1),
    "comparison_sample_count": 30,
    "clear_sky_poa_p90_kwh_m2": Decimal("6.3"),
    "baseline_median_performance_ratio": Decimal("0.72"),
    "baseline_mad": Decimal("0.02"),
    "baseline_q10": Decimal("0.68"),
    "baseline_q90": Decimal("0.76"),
    "comparison_median_performance_ratio": Decimal("0.72"),
    "degradation_percent": Decimal("0"),
    "degradation_status": "STABLE",
    "quality_flags": [],
    "assumptions_json": {},
}


async def _clipping_with_evidence(
    *, evidence_kw: list[str | None], plant_ac: str = "9"
) -> tuple[str, dict[str, str]]:
    """Dia claro com DC 10 kWp; um inversor por item de ``evidence_kw``."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    target = date(2026, 7, 30)
    async with factory() as session:
        session.add(
            OrganizationRecord(
                id=DEFAULT_ORGANIZATION_ID, name="Default", slug="default-ac-evidence", active=True
            )
        )
        plant = Plant(name="AC plant", ac_capacity_kw=Decimal(plant_ac))
        session.add(plant)
        await session.flush()
        for index, max_ac in enumerate(evidence_kw):
            device = Device(plant_id=plant.id, serial_number=f"INV-{index}")
            session.add(device)
            await session.flush()
            if max_ac is not None:
                session.add(
                    DeviceCapacityEvidence(
                        device_id=device.id,
                        valid_from=target - timedelta(days=10),
                        valid_until=target + timedelta(days=1),
                        max_ac_output_kw=Decimal(max_ac),
                        timezone="America/Sao_Paulo",
                        evidence_ref="datasheet",
                    )
                )
        session.add(_performance(plant.id, target))
        session.add(
            SeasonalPvBaselineRecord(
                plant_id=plant.id,
                observation_date=target,
                baseline_model_version=BASELINE_MODEL_VERSION,
                target_clear_sky_index=Decimal("0.95"),
                **_BASELINE_REQUIRED,
            )
        )
        await session.flush()
        await classify_and_persist_daily_losses(
            session, plant_id=plant.id, observation_date=target
        )
        record = await session.scalar(
            select(DailyPvLossAssessmentRecord).where(
                DailyPvLossAssessmentRecord.category == "CLIPPING"
            )
        )
        assert record is not None
        result = (record.evidence_level, dict(record.assumptions_json))
    await engine.dispose()
    return result


@pytest.mark.asyncio
async def test_clipping_uses_the_ac_proven_for_that_day() -> None:
    # AC atual 9 kW (DC/AC 1,11, sem risco); no dia valia a evidência de 8 kW (1,25).
    level, assumptions = await _clipping_with_evidence(evidence_kw=["8"])
    assert level == "POSSIBLE"
    assert assumptions["ac_capacity_source"] == "DQ003_CAPACITY_EVIDENCE"


@pytest.mark.asyncio
async def test_evidence_of_every_inverter_is_summed() -> None:
    level, assumptions = await _clipping_with_evidence(evidence_kw=["4", "4"])
    assert level == "POSSIBLE"
    assert assumptions["ac_capacity_source"] == "DQ003_CAPACITY_EVIDENCE"


@pytest.mark.asyncio
async def test_partial_evidence_falls_back_to_the_registered_ac() -> None:
    # Somar só um inversor daria 4 kW e uma razão DC/AC falsa de 2,5.
    level, assumptions = await _clipping_with_evidence(evidence_kw=["4", None])
    assert level == "NOT_DETECTED"
    assert "ac_capacity_source" not in assumptions


@pytest.mark.asyncio
async def test_without_evidence_the_assumptions_stay_as_before() -> None:
    level, assumptions = await _clipping_with_evidence(evidence_kw=[None])
    assert level == "NOT_DETECTED"
    assert assumptions == {
        "input_granularity": "DAILY",
        "technical_availability": "NOT_MEASURED",
        "interval_power": "UNAVAILABLE",
        "dry_day_precipitation_threshold_mm": "0.5",
    }
