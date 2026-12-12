from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.db.base import Base
from mplacas.db.models import Plant
from mplacas.photovoltaic.db_models import (
    DailyPvLossAssessmentRecord,
    DailyPvPerformanceRecord,
    SeasonalPvBaselineRecord,
)
from mplacas.photovoltaic.loss_taxonomy import LOSS_TAXONOMY_MODEL_VERSION
from mplacas.photovoltaic.performance import PERFORMANCE_MODEL_VERSION
from mplacas.photovoltaic.poa import MODEL_VERSION as SOLAR_MODEL_VERSION
from mplacas.photovoltaic.read_service import (
    EXPECTATION_BASELINE_MAX_AGE_DAYS,
    INCOMPLETE_EXPECTATION_INPUTS_REASON,
    STALE_BASELINE_REASON,
    InvalidPerformanceWindowError,
    PhotovoltaicBaselineNotFoundError,
    PhotovoltaicLossAssessmentNotFoundError,
    PhotovoltaicPerformanceNotFoundError,
    get_latest_baseline,
    get_latest_losses,
    get_latest_performance,
    get_performance_series,
    get_summary,
    resolve_expected_daily_production,
)
from mplacas.photovoltaic.seasonal_baseline import (
    BASELINE_MODEL_VERSION,
    MINIMUM_REPORTING_AVAILABILITY,
    REFERENCE_WINDOW_DAYS,
)


async def _factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False), engine


def _performance_row(
    *,
    plant_id: uuid.UUID,
    observation_date: date,
    solar_model_version: str = SOLAR_MODEL_VERSION,
    performance_model_version: str = PERFORMANCE_MODEL_VERSION,
    data_quality_status: str = "FINAL",
    reporting_availability_ratio: Decimal | None = Decimal("0.9800"),
    performance_ratio: Decimal = Decimal("0.8500"),
) -> DailyPvPerformanceRecord:
    return DailyPvPerformanceRecord(
        plant_id=plant_id,
        observation_date=observation_date,
        solar_model_version=solar_model_version,
        performance_model_version=performance_model_version,
        climate_source="OPEN_METEO_ARCHIVE",
        performance_ratio_nature="IEC_61724_STYLE_AC_PR_MODELED_POA",
        availability_nature="CAPACITY_WEIGHTED_DAILY_REPORTING_PROXY",
        uncertainty_percent=None,
        uncertainty_nature="NOT_QUANTIFIED_SENSOR_CLASSES_UNAVAILABLE",
        measured_energy_kwh=Decimal("100.000"),
        dc_capacity_kwp=Decimal("100.000"),
        poa_irradiation_kwh_m2=Decimal("5.000"),
        final_yield_kwh_per_kwp=Decimal("1.000"),
        reference_yield_hours=Decimal("5.000"),
        performance_ratio=performance_ratio,
        temperature_corrected_performance_ratio=None,
        reporting_availability_ratio=reporting_availability_ratio,
        reporting_device_count=1,
        configured_device_count=1,
        reporting_capacity_kwp=Decimal("100.000"),
        configured_device_capacity_kwp=Decimal("100.000"),
        data_quality_status=data_quality_status,
        quality_flags=[],
        units_json={"performance_ratio": "ratio"},
        assumptions_json={},
    )


@pytest.mark.asyncio
async def test_get_latest_performance_returns_most_recent_matching_versions() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add_all(
            [
                _performance_row(plant_id=plant.id, observation_date=date(2026, 7, 1)),
                _performance_row(plant_id=plant.id, observation_date=date(2026, 7, 2)),
                # Different solar_model_version: must be excluded from "latest".
                _performance_row(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 3),
                    solar_model_version="SOME_OTHER_SOLAR_MODEL",
                ),
            ]
        )
        await session.commit()

        result = await get_latest_performance(session, plant_id=plant.id)
        assert result.observation_date == date(2026, 7, 2)
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_latest_performance_raises_when_missing() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        with pytest.raises(PhotovoltaicPerformanceNotFoundError):
            await get_latest_performance(session, plant_id=plant.id)
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_performance_series_returns_ordered_rows_in_window() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add_all(
            [
                _performance_row(plant_id=plant.id, observation_date=date(2026, 7, 3)),
                _performance_row(plant_id=plant.id, observation_date=date(2026, 7, 1)),
                _performance_row(plant_id=plant.id, observation_date=date(2026, 7, 2)),
                _performance_row(plant_id=plant.id, observation_date=date(2026, 6, 30)),
            ]
        )
        await session.commit()

        results = await get_performance_series(
            session,
            plant_id=plant.id,
            start_date=date(2026, 7, 1),
            end_date=date(2026, 7, 3),
        )
        assert [row.observation_date for row in results] == [
            date(2026, 7, 1),
            date(2026, 7, 2),
            date(2026, 7, 3),
        ]
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_performance_series_returns_empty_tuple_when_no_data() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        results = await get_performance_series(
            session,
            plant_id=plant.id,
            start_date=date(2026, 7, 1),
            end_date=date(2026, 7, 3),
        )
        assert results == ()
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_performance_series_rejects_inverted_window() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        with pytest.raises(InvalidPerformanceWindowError):
            await get_performance_series(
                session,
                plant_id=plant.id,
                start_date=date(2026, 7, 3),
                end_date=date(2026, 7, 1),
            )
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_performance_series_rejects_window_over_366_days() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        with pytest.raises(InvalidPerformanceWindowError):
            await get_performance_series(
                session,
                plant_id=plant.id,
                start_date=date(2026, 1, 1),
                end_date=date(2027, 1, 3),
            )
    await engine.dispose()


def _baseline_row(
    *,
    plant_id: uuid.UUID,
    observation_date: date = date(2027, 7, 1),
    clear_sky_poa_p90_kwh_m2: Decimal = Decimal("6.500"),
    baseline_median_performance_ratio: Decimal = Decimal("0.8500"),
) -> SeasonalPvBaselineRecord:
    return SeasonalPvBaselineRecord(
        plant_id=plant_id,
        observation_date=observation_date,
        baseline_model_version=BASELINE_MODEL_VERSION,
        performance_model_version=PERFORMANCE_MODEL_VERSION,
        metric_nature="RAW_PR_MODELED_POA",
        clear_sky_index_nature="EMPIRICAL_SEASONAL_POA_P90",
        season_key=f"MONTH_{observation_date.month:02d}",
        reference_start_date=date(2026, 7, 1),
        reference_end_date=date(2027, 7, 1),
        baseline_sample_count=20,
        baseline_excluded_count=0,
        comparison_start_date=date(2027, 7, 2),
        comparison_sample_count=10,
        clear_sky_poa_p90_kwh_m2=clear_sky_poa_p90_kwh_m2,
        target_clear_sky_index=Decimal("0.9500"),
        baseline_median_performance_ratio=baseline_median_performance_ratio,
        baseline_mad=Decimal("0.0100"),
        baseline_q10=Decimal("0.8300"),
        baseline_q90=Decimal("0.8700"),
        comparison_median_performance_ratio=Decimal("0.8000"),
        degradation_percent=Decimal("-5.88"),
        annualized_degradation_percent=Decimal("-5.90"),
        degradation_status="DEGRADED",
        quality_flags=[],
        assumptions_json={},
    )


@pytest.mark.asyncio
async def test_get_latest_baseline_returns_record_when_present() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add(_baseline_row(plant_id=plant.id))
        await session.commit()

        result = await get_latest_baseline(session, plant_id=plant.id)
        assert result.observation_date == date(2027, 7, 1)
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_latest_baseline_reason_no_performance_history() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        with pytest.raises(PhotovoltaicBaselineNotFoundError) as excinfo:
            await get_latest_baseline(session, plant_id=plant.id)
        assert excinfo.value.reason == "NO_PERFORMANCE_HISTORY"
        assert excinfo.value.reference_complete_on is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_latest_baseline_reason_reference_year_incomplete() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        first_observation = date(2026, 1, 1)
        session.add(
            _performance_row(plant_id=plant.id, observation_date=first_observation)
        )
        await session.commit()

        today = first_observation + timedelta(days=10)
        with pytest.raises(PhotovoltaicBaselineNotFoundError) as excinfo:
            await get_latest_baseline(session, plant_id=plant.id, today=today)
        assert excinfo.value.reason == "REFERENCE_YEAR_INCOMPLETE"
        expected_reference_complete_on = first_observation + timedelta(
            days=REFERENCE_WINDOW_DAYS
        )
        assert excinfo.value.reference_complete_on == expected_reference_complete_on
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_latest_baseline_reason_insufficient_seasonal_samples() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        first_observation = date(2026, 1, 1)
        session.add(
            _performance_row(plant_id=plant.id, observation_date=first_observation)
        )
        await session.commit()

        today = first_observation + timedelta(days=REFERENCE_WINDOW_DAYS + 30)
        with pytest.raises(PhotovoltaicBaselineNotFoundError) as excinfo:
            await get_latest_baseline(session, plant_id=plant.id, today=today)
        assert excinfo.value.reason == "INSUFFICIENT_SEASONAL_SAMPLES"
        assert excinfo.value.reference_complete_on is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_latest_baseline_ignores_ineligible_performance_rows() -> None:
    """Rows below the reporting-availability threshold do not count toward eligibility."""
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        below_threshold = MINIMUM_REPORTING_AVAILABILITY - Decimal("0.10")
        session.add(
            _performance_row(
                plant_id=plant.id,
                observation_date=date(2026, 1, 1),
                reporting_availability_ratio=below_threshold,
            )
        )
        await session.commit()

        with pytest.raises(PhotovoltaicBaselineNotFoundError) as excinfo:
            await get_latest_baseline(session, plant_id=plant.id, today=date(2026, 6, 1))
        assert excinfo.value.reason == "NO_PERFORMANCE_HISTORY"
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_latest_losses_returns_fixed_category_order() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        # Insert in a scrambled order deliberately.
        categories = [
            "UNEXPLAINED",
            "COMMUNICATION",
            "DEGRADATION",
            "UNAVAILABILITY",
            "TEMPERATURE",
            "CLIPPING",
            "SHADING",
            "SOILING",
        ]
        for category in categories:
            session.add(
                DailyPvLossAssessmentRecord(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 1),
                    category=category,
                    evidence_level="NOT_DETECTED",
                    taxonomy_model_version=LOSS_TAXONOMY_MODEL_VERSION,
                    performance_model_version=PERFORMANCE_MODEL_VERSION,
                    baseline_model_version=None,
                    estimated_loss_percent=None,
                    evidence_codes=[],
                    limitation=None,
                    assumptions_json={},
                )
            )
        await session.commit()

        results = await get_latest_losses(session, plant_id=plant.id)
        assert [row.category for row in results] == [
            "COMMUNICATION",
            "UNAVAILABILITY",
            "CLIPPING",
            "SOILING",
            "SHADING",
            "TEMPERATURE",
            "DEGRADATION",
            "UNEXPLAINED",
        ]
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_latest_losses_raises_when_missing() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        with pytest.raises(PhotovoltaicLossAssessmentNotFoundError):
            await get_latest_losses(session, plant_id=plant.id)
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_summary_returns_all_blocks_null_for_new_plant() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        result = await get_summary(session, plant_id=plant.id)
        assert result.performance is None
        assert result.performance_unavailable_reason == "NO_PERFORMANCE_RESULTS"
        assert result.baseline is None
        assert result.baseline_unavailable_reason == "NO_PERFORMANCE_HISTORY"
        assert result.reference_complete_on is None
        assert result.losses is None
        assert result.losses_unavailable_reason == "NO_LOSS_ASSESSMENTS"
        # ADR-068 section 3: the four expected-production fields are always
        # present; when there is no baseline yet, the reason mirrors the
        # baseline's own reason (never omitted, never invented).
        assert result.expected_production is None
        assert result.expected_production_unavailable_reason == "NO_PERFORMANCE_HISTORY"
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_summary_returns_populated_blocks_when_available() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add(_performance_row(plant_id=plant.id, observation_date=date(2026, 7, 1)))
        session.add(
            DailyPvLossAssessmentRecord(
                plant_id=plant.id,
                observation_date=date(2026, 7, 1),
                category="COMMUNICATION",
                evidence_level="NOT_DETECTED",
                taxonomy_model_version=LOSS_TAXONOMY_MODEL_VERSION,
                performance_model_version=PERFORMANCE_MODEL_VERSION,
                baseline_model_version=None,
                estimated_loss_percent=None,
                evidence_codes=[],
                limitation=None,
                assumptions_json={},
            )
        )
        await session.commit()

        result = await get_summary(session, plant_id=plant.id, today=date(2026, 7, 1))
        assert result.performance is not None
        assert result.performance_unavailable_reason is None
        assert result.baseline is None
        assert result.baseline_unavailable_reason == "REFERENCE_YEAR_INCOMPLETE"
        assert result.reference_complete_on is not None
        assert result.losses is not None
        assert result.losses_unavailable_reason is None
        # No baseline yet, so the expected-production reason mirrors the
        # baseline's reason rather than the fourth (inputs-incomplete) code.
        assert result.expected_production is None
        assert result.expected_production_unavailable_reason == "REFERENCE_YEAR_INCOMPLETE"
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_summary_returns_expected_production_when_baseline_available() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add(_performance_row(plant_id=plant.id, observation_date=date(2027, 7, 1)))
        session.add(
            _baseline_row(
                plant_id=plant.id,
                clear_sky_poa_p90_kwh_m2=Decimal("6.500"),
                baseline_median_performance_ratio=Decimal("0.8500"),
            )
        )
        await session.commit()

        result = await get_summary(session, plant_id=plant.id, today=date(2027, 7, 1))
        assert result.baseline is not None
        assert result.expected_production is not None
        assert result.expected_production_unavailable_reason is None
        # dc_capacity_kwp (100.000) x clear_sky_poa_p90_kwh_m2 (6.500) x
        # baseline_median_performance_ratio (0.8500) = 552.500 — same
        # arithmetic exercised by `resolve_expected_daily_production`.
        assert result.expected_production.expected_daily_production_kwh == Decimal(
            "552.500"
        )
        assert (
            result.expected_production.model_version
            == "MPLACAS_EXPECTED_DAILY_PRODUCTION_V2"
        )
        assert (
            result.expected_production.nature == "SEASONAL_CLEAR_SKY_P90_ENVELOPE"
        )
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_summary_expected_production_incomplete_inputs_reason() -> None:
    """Baseline present, but performance missing: fourth reason code.

    Distinct from the three "no baseline yet" reasons — the baseline itself
    resolved fine, but one of the three formula inputs (`dc_capacity_kwp`,
    sourced from performance) did not.
    """
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add(_baseline_row(plant_id=plant.id, observation_date=date(2027, 7, 1)))
        await session.commit()

        result = await get_summary(session, plant_id=plant.id, today=date(2027, 7, 1))
        assert result.baseline is not None
        assert result.expected_production is None
        assert (
            result.expected_production_unavailable_reason
            == INCOMPLETE_EXPECTATION_INPUTS_REASON
        )
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_summary_expected_production_matches_frontend_formula() -> None:
    """Regression test for ADR-068 section 3 / Validation item 3.

    The frontend's removed `deriveExpectedDailyProduction`
    (`photovoltaic-contracts.ts:274`) computed
    ``dc_capacity_kwp * clear_sky_poa_p90_kwh_m2 * baseline_median_performance_ratio``
    with plain floats and no rounding. The backend quantizes to `0.001` kWh
    with `ROUND_HALF_UP` (ADR-068 section 3) — the two must agree within that
    tolerance for the same inputs.
    """
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add(
            _performance_row(
                plant_id=plant.id,
                observation_date=date(2027, 7, 1),
            )
        )
        session.add(
            _baseline_row(
                plant_id=plant.id,
                observation_date=date(2027, 7, 1),
                clear_sky_poa_p90_kwh_m2=Decimal("6.437"),
                baseline_median_performance_ratio=Decimal("0.8123"),
            )
        )
        await session.commit()

        result = await get_summary(session, plant_id=plant.id, today=date(2027, 7, 1))
        assert result.expected_production is not None
        assert result.performance is not None
        assert result.baseline is not None

        frontend_kwh = (
            float(result.performance.dc_capacity_kwp)
            * float(result.baseline.clear_sky_poa_p90_kwh_m2)
            * float(result.baseline.baseline_median_performance_ratio)
        )
        backend_kwh = float(result.expected_production.expected_daily_production_kwh)
        assert abs(backend_kwh - frontend_kwh) <= 0.001
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_summary_executes_no_additional_query_for_expected_production() -> None:
    """ADR-068 section 8 (Etapa B): expressing the expectation must not add a
    query beyond the three `get_summary` already ran (performance, baseline,
    losses) — it reuses the records already loaded in the same session.
    """
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add(_performance_row(plant_id=plant.id, observation_date=date(2027, 7, 1)))
        session.add(
            _baseline_row(
                plant_id=plant.id,
                clear_sky_poa_p90_kwh_m2=Decimal("6.500"),
                baseline_median_performance_ratio=Decimal("0.8500"),
            )
        )
        session.add(
            DailyPvLossAssessmentRecord(
                plant_id=plant.id,
                observation_date=date(2027, 7, 1),
                category="COMMUNICATION",
                evidence_level="NOT_DETECTED",
                taxonomy_model_version=LOSS_TAXONOMY_MODEL_VERSION,
                performance_model_version=PERFORMANCE_MODEL_VERSION,
                baseline_model_version=None,
                estimated_loss_percent=None,
                evidence_codes=[],
                limitation=None,
                assumptions_json={},
            )
        )
        await session.commit()
        plant_id = plant.id

    def _install_counter(session) -> list[int]:
        calls: list[int] = []

        def _listener(orm_execute_state):
            calls.append(1)

        event.listen(session.sync_session, "do_orm_execute", _listener)
        return calls

    # Baseline: the number of ORM-level `execute`/`scalar` calls made by the
    # three pre-existing helper functions, called directly in sequence.
    async with factory() as session:
        calls = _install_counter(session)
        await get_latest_performance(session, plant_id=plant_id)
        await get_latest_baseline(session, plant_id=plant_id, today=date(2027, 7, 1))
        await get_latest_losses(session, plant_id=plant_id)
        baseline_query_count = len(calls)

    async with factory() as session:
        calls = _install_counter(session)
        result = await get_summary(session, plant_id=plant_id, today=date(2027, 7, 1))
        summary_query_count = len(calls)

    assert result.expected_production is not None
    assert summary_query_count == baseline_query_count
    await engine.dispose()


@pytest.mark.asyncio
async def test_resolve_expected_daily_production_returns_value_when_available() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add(_performance_row(plant_id=plant.id, observation_date=date(2027, 7, 1)))
        session.add(
            _baseline_row(
                plant_id=plant.id,
                clear_sky_poa_p90_kwh_m2=Decimal("6.500"),
                baseline_median_performance_ratio=Decimal("0.8500"),
            )
        )
        await session.commit()

        result = await resolve_expected_daily_production(
            session, plant_id=plant.id, today=date(2027, 7, 1)
        )
        assert result.unavailable_reason is None
        assert result.reference_complete_on is None
        assert result.expected is not None
        # dc_capacity_kwp (100.000) x clear_sky_poa_p90_kwh_m2 (6.500) x
        # baseline_median_performance_ratio (0.8500) = 552.500
        assert result.expected.expected_daily_production_kwh == Decimal("552.500")
    await engine.dispose()


@pytest.mark.asyncio
async def test_resolve_expected_daily_production_reason_no_performance_history() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        result = await resolve_expected_daily_production(session, plant_id=plant.id)
        assert result.expected is None
        assert result.unavailable_reason == "NO_PERFORMANCE_HISTORY"
        assert result.reference_complete_on is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_resolve_expected_daily_production_reason_reference_year_incomplete() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        first_observation = date(2026, 1, 1)
        session.add(_performance_row(plant_id=plant.id, observation_date=first_observation))
        await session.commit()

        today = first_observation + timedelta(days=10)
        result = await resolve_expected_daily_production(
            session, plant_id=plant.id, today=today
        )
        assert result.expected is None
        assert result.unavailable_reason == "REFERENCE_YEAR_INCOMPLETE"
        expected_reference_complete_on = first_observation + timedelta(
            days=REFERENCE_WINDOW_DAYS
        )
        assert result.reference_complete_on == expected_reference_complete_on
    await engine.dispose()


@pytest.mark.asyncio
async def test_resolve_expected_daily_production_reason_insufficient_seasonal_samples() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        first_observation = date(2026, 1, 1)
        session.add(_performance_row(plant_id=plant.id, observation_date=first_observation))
        await session.commit()

        today = first_observation + timedelta(days=REFERENCE_WINDOW_DAYS + 30)
        result = await resolve_expected_daily_production(
            session, plant_id=plant.id, today=today
        )
        assert result.expected is None
        assert result.unavailable_reason == "INSUFFICIENT_SEASONAL_SAMPLES"
        assert result.reference_complete_on is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_resolve_expected_daily_production_reason_incomplete_inputs() -> None:
    """A defensible baseline exists, but the performance record is missing.

    ``dc_capacity_kwp`` therefore cannot be resolved, so the formula input
    is incomplete even though a baseline is present — the fourth
    unavailability code from ADR-068 section 2, distinct from the three
    "no baseline yet" codes above.
    """
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add(_baseline_row(plant_id=plant.id, observation_date=date(2027, 7, 1)))
        await session.commit()

        result = await resolve_expected_daily_production(
            session, plant_id=plant.id, today=date(2027, 7, 1)
        )
        assert result.expected is None
        assert result.unavailable_reason == INCOMPLETE_EXPECTATION_INPUTS_REASON
        assert result.reference_complete_on is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_latest_baseline_reason_device_capacity_missing() -> None:
    """E-04: dias FINAL sem disponibilidade (DC dos inversores ausente) não são
    'sem histórico': o motivo aponta o cadastro."""
    factory, engine = await _factory()
    async with factory() as session:
        plant = Plant(name="Plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        session.add_all(
            [
                _performance_row(
                    plant_id=plant.id,
                    observation_date=date(2026, 1, 1) + timedelta(days=offset),
                    reporting_availability_ratio=None,
                )
                for offset in range(3)
            ]
        )
        await session.commit()

        with pytest.raises(PhotovoltaicBaselineNotFoundError) as excinfo:
            await get_latest_baseline(session, plant_id=plant.id, today=date(2026, 6, 1))
        assert excinfo.value.reason == "DEVICE_CAPACITY_MISSING"
        assert excinfo.value.reference_complete_on is None

        resolution = await resolve_expected_daily_production(
            session, plant_id=plant.id, today=date(2026, 6, 1)
        )
        assert resolution.expected is None
        assert resolution.unavailable_reason == "DEVICE_CAPACITY_MISSING"
    await engine.dispose()


# INT-AUD-2026-12 E-09: a produção esperada do dia usa o baseline do mesmo mês
# do calendário, de até EXPECTATION_BASELINE_MAX_AGE_DAYS atrás.


async def _seed_plant_with_baselines(session, *baselines: tuple[date, Decimal]) -> uuid.UUID:
    plant = Plant(name="Plant", timezone="America/Sao_Paulo")
    session.add(plant)
    await session.flush()
    session.add(_performance_row(plant_id=plant.id, observation_date=date(2027, 7, 1)))
    for observation_date, envelope in baselines:
        session.add(
            _baseline_row(
                plant_id=plant.id,
                observation_date=observation_date,
                clear_sky_poa_p90_kwh_m2=envelope,
                baseline_median_performance_ratio=Decimal("0.8500"),
            )
        )
    await session.commit()
    return plant.id


@pytest.mark.asyncio
async def test_previous_month_baseline_does_not_give_the_expectation() -> None:
    """Nos primeiros dias do mês, o snapshot do mês anterior continua sendo o
    baseline exibido, mas não dá a produção esperada (outra época do ano)."""
    factory, engine = await _factory()
    async with factory() as session:
        plant_id = await _seed_plant_with_baselines(
            session, (date(2027, 7, 31), Decimal("6.500"))
        )
        today = date(2027, 8, 3)

        summary = await get_summary(session, plant_id=plant_id, today=today)
        assert summary.baseline is not None
        assert summary.baseline.observation_date == date(2027, 7, 31)
        assert summary.expected_production is None
        assert summary.expected_production_unavailable_reason == STALE_BASELINE_REASON

        resolution = await resolve_expected_daily_production(
            session, plant_id=plant_id, today=today
        )
        assert resolution.expected is None
        assert resolution.unavailable_reason == STALE_BASELINE_REASON
        assert resolution.reference_complete_on is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_expectation_uses_the_same_month_snapshot_of_last_year() -> None:
    """O envelope e a mediana do mês vêm do ano de referência congelado: o
    snapshot de agosto do ano anterior serve, o de julho mais novo não."""
    factory, engine = await _factory()
    async with factory() as session:
        plant_id = await _seed_plant_with_baselines(
            session,
            (date(2027, 8, 31), Decimal("6.000")),
            (date(2028, 7, 31), Decimal("6.500")),
        )
        today = date(2028, 8, 3)

        summary = await get_summary(session, plant_id=plant_id, today=today)
        assert summary.baseline is not None
        assert summary.baseline.observation_date == date(2028, 7, 31)
        assert summary.expected_production is not None
        # 100 kWp x 6.000 kWh/m² x 0.8500 = 510.000 (agosto), não 552.500 (julho).
        assert summary.expected_production.expected_daily_production_kwh == Decimal(
            "510.000"
        )

        resolution = await resolve_expected_daily_production(
            session, plant_id=plant_id, today=today
        )
        assert resolution.expected is not None
        assert resolution.expected.expected_daily_production_kwh == Decimal("510.000")
    await engine.dispose()


@pytest.mark.asyncio
async def test_same_month_snapshot_past_the_maximum_age_is_stale() -> None:
    factory, engine = await _factory()
    async with factory() as session:
        plant_id = await _seed_plant_with_baselines(
            session, (date(2027, 7, 1), Decimal("6.500"))
        )
        today = date(2029, 7, 5)
        assert (today - date(2027, 7, 1)).days > EXPECTATION_BASELINE_MAX_AGE_DAYS

        resolution = await resolve_expected_daily_production(
            session, plant_id=plant_id, today=today
        )
        assert resolution.expected is None
        assert resolution.unavailable_reason == STALE_BASELINE_REASON
    await engine.dispose()


@pytest.mark.asyncio
async def test_expectation_without_explicit_day_uses_the_plant_timezone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import mplacas.photovoltaic.read_service as read_service

    seen: list[str | None] = []

    def _fake_today(timezone: str | None) -> date:
        seen.append(timezone)
        return date(2027, 8, 3)

    monkeypatch.setattr(read_service, "plant_local_today", _fake_today)
    factory, engine = await _factory()
    async with factory() as session:
        plant_id = await _seed_plant_with_baselines(
            session, (date(2027, 7, 31), Decimal("6.500"))
        )
        resolution = await resolve_expected_daily_production(session, plant_id=plant_id)
        assert seen == ["America/Sao_Paulo"]
        assert resolution.unavailable_reason == STALE_BASELINE_REASON
    await engine.dispose()
