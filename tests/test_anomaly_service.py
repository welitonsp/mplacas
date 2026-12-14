from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.intelligence.anomaly_engine import AnomalyLevel
from mplacas.intelligence.anomaly_service import (
    AnomalyDataNotFoundError,
    analyze_recent_persisted_anomalies,
    expected_for_day,
)


@pytest.mark.asyncio
async def test_correlates_persisted_energy_and_climate_and_counts_streak() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Synthetic plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="SYNTHETIC-ANOMALY-001")
        session.add(device)
        await session.flush()
        session.add_all(
            [
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 10),
                    energy_kwh=Decimal("9"),
                    status=DataStatus.CONSOLIDATED,
                ),
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 11),
                    energy_kwh=Decimal("4"),
                    status=DataStatus.CONSOLIDATED,
                ),
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 12),
                    energy_kwh=Decimal("3"),
                    status=DataStatus.CONSOLIDATED,
                ),
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 10),
                    irradiation_kwh_m2=Decimal("5.5"),
                    source="SYNTHETIC",
                ),
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 11),
                    irradiation_kwh_m2=Decimal("5.0"),
                    source="SYNTHETIC",
                ),
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 12),
                    irradiation_kwh_m2=Decimal("5.2"),
                    source="SYNTHETIC",
                ),
            ]
        )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=Decimal("10"),
            days=3,
            end_date=date(2026, 7, 12),
        )

        assert result.days_analyzed == 3
        assert result.current_streak_days == 2
        assert result.worst_level is AnomalyLevel.CRITICAL
        assert result.daily[0].assessment.level is AnomalyLevel.NORMAL
        assert result.daily[1].assessment.level is AnomalyLevel.CRITICAL
        assert result.daily[2].assessment.level is AnomalyLevel.CRITICAL

    await engine.dispose()


@pytest.mark.asyncio
async def test_low_irradiation_relative_to_local_median_is_diagnosed_from_loaded_climate() -> (
    None
):
    """The relative-median threshold must be wired to real persisted data.

    Without `irradiation_median_kwh_m2`/`irradiation_sample_days` populated
    from the loaded climate rows, `assess_daily_performance` always falls
    back to `LOW_PRODUCTION_NOT_EXPLAINED_BY_LOW_IRRADIATION` even on a day
    that was genuinely low-sun relative to its own history.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Median wiring plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="MEDIAN-WIRING-001")
        session.add(device)
        await session.flush()

        # Five unremarkable history days: production matches expectation,
        # irradiation is a steady 5.0 kWh/m^2 -> local median.
        for offset in range(5, 0, -1):
            history_date = date(2026, 7, 12) - timedelta(days=offset)
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=history_date,
                    energy_kwh=Decimal("10"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=history_date,
                    irradiation_kwh_m2=Decimal("5.0"),
                    source="SYNTHETIC",
                )
            )

        # Target day: production crashes (-70%, well past the critical
        # threshold) on a day whose irradiation (1.5) is far below the
        # 5.0 local median -> should be excused as weather, not flagged as
        # an unexplained technical anomaly. The day's own expectation is
        # 1.5 x the trailing yield of 2.0 = 3 kWh, so 0.9 kWh is -70%.
        session.add(
            DailyEnergy(
                device_id=device.id,
                production_date=date(2026, 7, 12),
                energy_kwh=Decimal("0.9"),
                status=DataStatus.CONSOLIDATED,
            )
        )
        session.add(
            DailyClimateObservationRecord(
                plant_id=plant.id,
                observation_date=date(2026, 7, 12),
                irradiation_kwh_m2=Decimal("1.5"),
                source="SYNTHETIC",
            )
        )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=Decimal("10"),
            days=6,
            end_date=date(2026, 7, 12),
        )

        target_day = result.daily[-1]
        assert target_day.observation_date == date(2026, 7, 12)
        # E-05: explained by low irradiation, capped at ATTENTION.
        assert target_day.assessment.level is AnomalyLevel.ATTENTION
        codes = {diagnostic.code for diagnostic in target_day.assessment.diagnostics}
        assert "LOW_PRODUCTION_WITH_LOW_IRRADIATION" in codes
        assert "LOW_PRODUCTION_NOT_EXPLAINED_BY_LOW_IRRADIATION" not in codes

    await engine.dispose()


@pytest.mark.asyncio
async def test_median_reaches_beyond_the_realistic_seven_day_operations_window() -> None:
    """`mplacas.alerts.operations` calls this with `anomaly_days=7` in
    practice — with a median bounded to the analyzed window itself, the
    first day (or two) of any 7-day call could never reach the
    `DEFAULT_MINIMUM_IRRADIATION_SAMPLE_DAYS` floor, and the low-irradiation
    excuse would be unreachable exactly where it is needed most. The
    historical climate query must therefore reach further back than
    `first_day` (see `IRRADIATION_MEDIAN_LOOKBACK_DAYS`).
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Seven day window plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="SEVEN-DAY-WINDOW-001")
        session.add(device)
        await session.flush()

        first_day = date(2026, 7, 6)
        last_day = date(2026, 7, 12)  # 7-day analyzed window: 06/07..12/07.

        # Five history days entirely *before* the analyzed window — under the
        # old window-bounded median these would never be visible to any day
        # being assessed, including the target day below (the very first day
        # of the window).
        for offset in range(5, 0, -1):
            history_date = first_day - timedelta(days=offset)
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=history_date,
                    energy_kwh=Decimal("10"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=history_date,
                    irradiation_kwh_m2=Decimal("5.0"),
                    source="SYNTHETIC",
                )
            )

        # Target day is the FIRST day of the analyzed window: production
        # crashes on genuinely low irradiation relative to the pre-window
        # history above (expected 1.5 x 2.0 = 3 kWh; 0.9 kWh is -70%).
        session.add(
            DailyEnergy(
                device_id=device.id,
                production_date=first_day,
                energy_kwh=Decimal("0.9"),
                status=DataStatus.CONSOLIDATED,
            )
        )
        session.add(
            DailyClimateObservationRecord(
                plant_id=plant.id,
                observation_date=first_day,
                irradiation_kwh_m2=Decimal("1.5"),
                source="SYNTHETIC",
            )
        )

        # The remaining six days of the analyzed window: unremarkable.
        for offset in range(1, 7):
            regular_date = first_day + timedelta(days=offset)
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=regular_date,
                    energy_kwh=Decimal("10"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=regular_date,
                    irradiation_kwh_m2=Decimal("5.0"),
                    source="SYNTHETIC",
                )
            )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=Decimal("10"),
            days=7,
            end_date=last_day,
        )

        assert result.start_date == first_day
        target_day = result.daily[0]
        assert target_day.observation_date == first_day
        # E-05: explained by low irradiation, capped at ATTENTION.
        assert target_day.assessment.level is AnomalyLevel.ATTENTION
        codes = {diagnostic.code for diagnostic in target_day.assessment.diagnostics}
        assert "LOW_PRODUCTION_WITH_LOW_IRRADIATION" in codes
        assert "LOW_PRODUCTION_NOT_EXPLAINED_BY_LOW_IRRADIATION" not in codes

    await engine.dispose()


@pytest.mark.asyncio
async def test_rejects_explicit_non_positive_expected_production() -> None:
    """`None` (expectation unavailable) is not a programming error, but an
    explicit non-positive value passed by a caller still is."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Guard synthetic plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        with pytest.raises(ValueError, match="greater than zero"):
            await analyze_recent_persisted_anomalies(
                session,
                plant_id=plant.id,
                expected_daily_production_kwh=Decimal("0"),
                days=7,
                end_date=date(2026, 7, 12),
            )

    await engine.dispose()


@pytest.mark.asyncio
async def test_none_expected_production_returns_unassessed_series_without_error() -> None:
    """A plant with real, persisted daily production but no resolvable
    seasonal baseline must still return the full production series: every
    day carries `assessment=None`, `worst_level` is `None`, and the streak
    is not counted — no exception, no fabricated severity."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="No-expectation synthetic plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="SYNTHETIC-NO-EXPECTATION-001")
        session.add(device)
        await session.flush()

        last_day = date(2026, 7, 12)
        first_day = last_day - timedelta(days=6)
        for offset in range(7):
            current_day = first_day + timedelta(days=offset)
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=current_day,
                    energy_kwh=Decimal("10"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=None,
            days=7,
            end_date=last_day,
            expected_unavailable_reason="NO_PERFORMANCE_HISTORY",
        )

        assert result.days_analyzed == 7
        assert result.worst_level is None
        assert result.current_streak_days == 0
        assert result.expected_unavailable_reason == "NO_PERFORMANCE_HISTORY"
        assert all(item.assessment is None for item in result.daily)
        assert all(item.expected_production_kwh is None for item in result.daily)
        assert all(item.actual_production_kwh == Decimal("10") for item in result.daily)

    await engine.dispose()


@pytest.mark.asyncio
async def test_rejects_period_without_persisted_production() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Empty synthetic plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.commit()

        with pytest.raises(AnomalyDataNotFoundError, match="daily production"):
            await analyze_recent_persisted_anomalies(
                session,
                plant_id=plant.id,
                expected_daily_production_kwh=Decimal("10"),
                days=7,
                end_date=date(2026, 7, 12),
            )

    await engine.dispose()


@pytest.mark.asyncio
async def test_period_yield_and_per_day_deviation_moved_from_frontend() -> None:
    """Plan T7: `computeYieldStats` moved from `frontend/src/lib/dashboard/
    yield.ts` into this module. Reproduces the same aggregate (total
    production / total irradiation across the window) and per-day percent
    deviation the frontend used to compute.

    Revised for plan T7b (P1, "dia de produção zero com sol desaparece"): a
    day with zero production but a positive irradiation reading (day C) now
    gets a *defined* yield of `0` (worst possible deviation, -100%) instead
    of `None` — it is still excluded from the aggregate itself (`sample_days`
    only counts A and B), so it cannot drag down the reference it is judged
    against. A day with no positive irradiation reading at all (day D) still
    has no ratio, `None`, because there is no denominator to divide by.
    """
    from mplacas.intelligence.anomaly_service import YIELD_ATYPICAL_THRESHOLD_PERCENT

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Yield synthetic plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="SYNTHETIC-YIELD-001")
        session.add(device)
        await session.flush()
        session.add_all(
            [
                # Day A: yield = 10/4 = 2.5 -> +25% vs period yield (2.0).
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 10),
                    energy_kwh=Decimal("10"),
                    status=DataStatus.CONSOLIDATED,
                ),
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 10),
                    irradiation_kwh_m2=Decimal("4"),
                    source="SYNTHETIC",
                ),
                # Day B: yield = 6/4 = 1.5 -> -25% vs period yield.
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 11),
                    energy_kwh=Decimal("6"),
                    status=DataStatus.CONSOLIDATED,
                ),
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 11),
                    irradiation_kwh_m2=Decimal("4"),
                    source="SYNTHETIC",
                ),
                # Day C: zero production with a positive irradiation reading
                # -> excluded from the aggregate, but its own yield is a
                # defined 0 (plan T7b P1), not None.
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 12),
                    energy_kwh=Decimal("0"),
                    status=DataStatus.CONSOLIDATED,
                ),
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 12),
                    irradiation_kwh_m2=Decimal("5"),
                    source="SYNTHETIC",
                ),
                # Day D: production reported, but no climate row at all ->
                # excluded from the aggregate; own yield is None.
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 13),
                    energy_kwh=Decimal("5"),
                    status=DataStatus.CONSOLIDATED,
                ),
            ]
        )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=None,
            days=4,
            end_date=date(2026, 7, 13),
            expected_unavailable_reason="NO_PERFORMANCE_HISTORY",
        )

        assert result.days_analyzed == 4
        # (10 + 6) / (4 + 4) = 2.0 -- days C and D excluded from both sums.
        assert result.period_yield_kwh_per_kwh_m2 == Decimal("2")
        assert result.yield_atypical_threshold_percent == YIELD_ATYPICAL_THRESHOLD_PERCENT
        assert result.yield_atypical_threshold_percent == Decimal("20")
        # Plan T7b P1 ("o rótulo usa a contagem errada"): only days A and B
        # fed the aggregate, even though 4 days have a production row
        # (`days_analyzed`) — the frontend must label the yield with this
        # field, not with `days_analyzed`.
        assert result.period_yield_sample_days == 2

        by_date = {item.observation_date: item for item in result.daily}
        assert by_date[date(2026, 7, 10)].yield_kwh_per_kwh_m2 == Decimal("2.5")
        assert by_date[date(2026, 7, 11)].yield_kwh_per_kwh_m2 == Decimal("1.5")
        # Day C: zero production under sun (irradiation=5) -> defined yield
        # of 0 — it must be visible, not silently dropped as "no data".
        assert by_date[date(2026, 7, 12)].yield_kwh_per_kwh_m2 == Decimal("0")
        # Day D: no climate row at all -> genuinely no ratio possible.
        assert by_date[date(2026, 7, 13)].yield_kwh_per_kwh_m2 is None

        # Plano T7b, P1 "janela de referência sazonalmente enviesada" (decisão
        # do usuário, 2026-08-13): o desvio deixou de ser medido contra a média
        # da janela e passou a ser medido contra a mediana rolante dos 30 dias
        # ANTERIORES a cada dia. Esta usina sintética tem 4 dias e nenhum
        # histórico, então nenhum dia alcança o piso de
        # `MINIMUM_RENDIMENTO_SAMPLE_DAYS` e todos ficam sem referência.
        #
        # `None` aqui é a resposta honesta — indisponibilidade explícita. O
        # erro que esta asserção trava é o oposto: devolver `0`/"normal" por
        # falta de histórico faria a UI afirmar que o dia está bem quando ela
        # não tem como saber. Ver o teste de degradação progressiva abaixo para
        # o comportamento com histórico suficiente.
        for observation_date in by_date:
            assert by_date[observation_date].yield_deviation_from_median_percent is None

    await engine.dispose()


@pytest.mark.asyncio
async def test_temperature_mean_c_is_populated_from_climate_and_null_when_missing() -> None:
    """Plan T7b, P2 ("dados servidos e descartados"): `temperature_mean_c` is
    collected (`climate/open_meteo.py`) and persisted
    (`climate/db_models.py`), but was never carried through this domain
    layer. Day A has a climate observation with a temperature reading, day B
    has a climate observation without one (`temperature_mean_c=None`), and
    day C has no climate observation at all — all three must round-trip
    correctly, `None` never fabricated as `0`.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Temperature synthetic plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="SYNTHETIC-TEMPERATURE-001")
        session.add(device)
        await session.flush()
        session.add_all(
            [
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 10),
                    energy_kwh=Decimal("10"),
                    status=DataStatus.CONSOLIDATED,
                ),
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 10),
                    irradiation_kwh_m2=Decimal("4"),
                    temperature_mean_c=Decimal("31.50"),
                    source="SYNTHETIC",
                ),
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 11),
                    energy_kwh=Decimal("6"),
                    status=DataStatus.CONSOLIDATED,
                ),
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=date(2026, 7, 11),
                    irradiation_kwh_m2=Decimal("4"),
                    temperature_mean_c=None,
                    source="SYNTHETIC",
                ),
                # Day C: production reported, but no climate row at all.
                DailyEnergy(
                    device_id=device.id,
                    production_date=date(2026, 7, 12),
                    energy_kwh=Decimal("5"),
                    status=DataStatus.CONSOLIDATED,
                ),
            ]
        )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=None,
            days=3,
            end_date=date(2026, 7, 12),
            expected_unavailable_reason="NO_PERFORMANCE_HISTORY",
        )

        by_date = {item.observation_date: item for item in result.daily}
        assert by_date[date(2026, 7, 10)].temperature_mean_c == Decimal("31.50")
        assert by_date[date(2026, 7, 11)].temperature_mean_c is None
        assert by_date[date(2026, 7, 12)].temperature_mean_c is None

    await engine.dispose()


@pytest.mark.asyncio
async def test_period_yield_unavailable_when_no_day_has_both_production_and_irradiation() -> None:
    """Mirrors `computeYieldStats`'s `periodYield == null` early return: no
    day in the window qualifies, so the aggregate — and every per-day yield
    — is `None`, never `0` or a fabricated number."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="No irradiation synthetic plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="SYNTHETIC-NO-IRRADIATION-001")
        session.add(device)
        await session.flush()
        session.add(
            DailyEnergy(
                device_id=device.id,
                production_date=date(2026, 7, 12),
                energy_kwh=Decimal("10"),
                status=DataStatus.CONSOLIDATED,
            )
        )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=None,
            days=1,
            end_date=date(2026, 7, 12),
        )

        assert result.period_yield_kwh_per_kwh_m2 is None
        assert result.daily[0].yield_kwh_per_kwh_m2 is None
        assert result.daily[0].yield_deviation_from_median_percent is None
        assert result.period_yield_sample_days == 0

    await engine.dispose()


@pytest.mark.asyncio
async def test_yield_deviation_uses_trailing_median_so_a_day_never_judges_itself() -> None:
    """Plano T7b, P1 — a referência é a mediana dos dias ANTERIORES.

    Antes desta mudança o dia julgado entrava na própria referência (média
    ponderada da janela inteira). Aqui um único dia catastrófico é comparado
    contra a mediana dos 30 dias anteriores, que ele não contamina — então o
    desvio reflete a queda real, e não uma versão diluída dela.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Trailing median plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="TRAILING-001")
        session.add(device)
        await session.flush()

        last_day = date(2026, 7, 31)
        # 20 dias estáveis de rendimento 2.0 (10 kWh / 5 kWh/m2), seguidos de
        # um dia com metade da produção sob a mesma irradiância.
        for offset in range(20, 0, -1):
            current = last_day - timedelta(days=offset)
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=current,
                    energy_kwh=Decimal("10"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=current,
                    source="TEST",
                    irradiation_kwh_m2=Decimal("5"),
                )
            )
        session.add(
            DailyEnergy(
                device_id=device.id,
                production_date=last_day,
                energy_kwh=Decimal("5"),
                status=DataStatus.CONSOLIDATED,
            )
        )
        session.add(
            DailyClimateObservationRecord(
                plant_id=plant.id,
                observation_date=last_day,
                source="TEST",
                irradiation_kwh_m2=Decimal("5"),
            )
        )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=None,
            days=1,
            end_date=last_day,
            expected_unavailable_reason="NO_PERFORMANCE_HISTORY",
        )

        day = result.daily[0]
        assert day.observation_date == last_day
        assert day.yield_kwh_per_kwh_m2 == Decimal("1")
        # Mediana dos anteriores = 2.0; (1.0 / 2.0 - 1) * 100 = -50%.
        # Se o próprio dia entrasse na referência, o desvio seria menor em
        # módulo — é exatamente essa diluição que a janela atrasada elimina.
        assert day.yield_deviation_from_median_percent == Decimal("-50")

    await engine.dispose()


@pytest.mark.asyncio
async def test_progressive_degradation_is_flagged_instead_of_looking_stable() -> None:
    """Plano T7b, P1 — o caso que a referência anterior NÃO flagrava.

    Uma usina perdendo rendimento de forma lenta e contínua arrastava a média
    do período junto de si, e todo dia parecia normal em relação a ela: a tela
    exibia "rendimento estável" enquanto a geração caía. Contra uma mediana
    rolante e atrasada, cada dia é comparado ao passado recente e a queda
    aparece. Este teste é a justificativa da mudança inteira.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Degrading plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="DEGRADING-001")
        session.add(device)
        await session.flush()

        last_day = date(2026, 7, 31)
        total_days = 60
        # Queda linear e contínua: 1% de produção por dia, mesma irradiância.
        # Nenhum degrau, nenhum outlier — só deterioração.
        for offset in range(total_days, -1, -1):
            current = last_day - timedelta(days=offset)
            produced = Decimal("10") * (Decimal("1") - Decimal("0.01") * (total_days - offset))
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=current,
                    energy_kwh=produced,
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=current,
                    source="TEST",
                    irradiation_kwh_m2=Decimal("5"),
                )
            )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=None,
            days=30,
            end_date=last_day,
            expected_unavailable_reason="NO_PERFORMANCE_HISTORY",
        )

        deviations = [
            item.yield_deviation_from_median_percent
            for item in result.daily
            if item.yield_deviation_from_median_percent is not None
        ]
        assert deviations, "todo dia deveria ter mediana rolante disponível aqui"
        # Toda a série está em queda, então todo dia fica ABAIXO da mediana dos
        # seus 30 dias anteriores. O sinal negativo consistente é o que a
        # referência antiga não produzia.
        assert all(value < 0 for value in deviations)

    await engine.dispose()


@pytest.mark.asyncio
async def test_five_days_at_half_irradiation_never_exceed_attention_nor_count_streak() -> None:
    """Aceite do E-05: cinco dias a 50% da irradiação, com produção a 40% do
    esperado, ficam em ATTENTION e a sequência atual de anomalias é zero."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Cloudy week plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="CLOUDY-WEEK-001")
        session.add(device)
        await session.flush()

        first_day = date(2026, 7, 8)
        last_day = date(2026, 7, 12)
        for offset in range(10, 0, -1):
            sunny = first_day - timedelta(days=offset)
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=sunny,
                    energy_kwh=Decimal("10"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=sunny,
                    irradiation_kwh_m2=Decimal("6.0"),
                    source="SYNTHETIC",
                )
            )
        for offset in range(5):
            cloudy = first_day + timedelta(days=offset)
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=cloudy,
                    energy_kwh=Decimal("4"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=cloudy,
                    irradiation_kwh_m2=Decimal("3.0"),
                    source="SYNTHETIC",
                )
            )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=Decimal("10"),
            days=5,
            end_date=last_day,
        )

        assert result.days_analyzed == 5
        assert result.current_streak_days == 0
        assert result.worst_level is AnomalyLevel.ATTENTION
        for item in result.daily:
            assert item.assessment is not None
            assert item.assessment.level is AnomalyLevel.ATTENTION
            # Esperado do dia = 3,0 kWh/m² × rendimento dos dias anteriores
            # (10/6) = 5 kWh; 4 kWh é -20%, não -60% contra o escalar de 10.
            assert item.expected_production_kwh == Decimal("5.000")
            assert item.assessment.deviation_percent == Decimal("-20.0")
            codes = {diagnostic.code for diagnostic in item.assessment.diagnostics}
            assert codes == {"LOW_PRODUCTION_WITH_LOW_IRRADIATION"}

    await engine.dispose()


@pytest.mark.asyncio
async def test_same_drop_with_normal_irradiation_stays_critical_and_counts_streak() -> None:
    """Contraprova do E-05: a mesma queda com irradiação normal continua
    CRITICAL e conta cinco dias na sequência."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Sunny fault plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="SUNNY-FAULT-001")
        session.add(device)
        await session.flush()

        first_day = date(2026, 7, 8)
        last_day = date(2026, 7, 12)
        for offset in range(10, 0, -1):
            sunny = first_day - timedelta(days=offset)
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=sunny,
                    energy_kwh=Decimal("10"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=sunny,
                    irradiation_kwh_m2=Decimal("6.0"),
                    source="SYNTHETIC",
                )
            )
        for offset in range(5):
            cloudy = first_day + timedelta(days=offset)
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=cloudy,
                    energy_kwh=Decimal("4"),
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=cloudy,
                    irradiation_kwh_m2=Decimal("6.0"),
                    source="SYNTHETIC",
                )
            )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=Decimal("10"),
            days=5,
            end_date=last_day,
        )

        assert result.days_analyzed == 5
        assert result.current_streak_days == 5
        assert result.worst_level is AnomalyLevel.CRITICAL
        for item in result.daily:
            assert item.assessment is not None
            assert item.assessment.level is AnomalyLevel.CRITICAL
            codes = {diagnostic.code for diagnostic in item.assessment.diagnostics}
            assert codes == {"LOW_PRODUCTION_NOT_EXPLAINED_BY_LOW_IRRADIATION"}

    await engine.dispose()


@pytest.mark.asyncio
async def test_without_end_date_today_is_the_plant_local_day(monkeypatch) -> None:
    """E-10: sem `end_date`, a janela termina no "hoje" do fuso da usina."""
    import mplacas.intelligence.anomaly_service as anomaly_service

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    seen: list[str | None] = []

    def fake_local_today(timezone: str | None, **_: object) -> date:
        seen.append(timezone)
        return date(2026, 7, 12)

    monkeypatch.setattr(anomaly_service, "plant_local_today", fake_local_today)

    async with factory() as session:
        plant = Plant(name="Synthetic plant", timezone="America/Manaus")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="SYNTHETIC-E10-001")
        session.add(device)
        await session.flush()
        session.add(
            DailyEnergy(
                device_id=device.id,
                production_date=date(2026, 7, 12),
                energy_kwh=Decimal("9"),
                status=DataStatus.CONSOLIDATED,
            )
        )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=Decimal("10"),
            days=1,
        )

    assert seen == ["America/Manaus"]
    assert result.end_date == date(2026, 7, 12)
    await engine.dispose()


def test_expected_for_day_scales_the_trailing_yield_by_the_day_sun() -> None:
    assert expected_for_day(Decimal("20"), Decimal("4.5"), Decimal("3.7")) == Decimal("16.650")


@pytest.mark.parametrize(
    ("irradiation", "reference_yield"),
    [
        (None, Decimal("3.7")),
        (Decimal("0"), Decimal("3.7")),
        (Decimal("4.5"), None),
        (Decimal("4.5"), Decimal("0")),
    ],
)
def test_expected_for_day_falls_back_to_the_seasonal_value(
    irradiation: Decimal | None, reference_yield: Decimal | None
) -> None:
    assert expected_for_day(Decimal("20"), irradiation, reference_yield) == Decimal("20")


def test_expected_for_day_never_assesses_without_the_seasonal_gate() -> None:
    assert expected_for_day(None, Decimal("4.5"), Decimal("3.7")) is None


@pytest.mark.asyncio
async def test_cloudy_day_in_line_with_its_sun_is_normal_not_flagged() -> None:
    """Caso real de julho/2026: o escalar sazonal marcava dias que só tinham
    menos sol. Com o esperado do dia, produção proporcional ao sol é normal, e
    a mesma produção com sol cheio continua sendo anomalia."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Per-day expectation plant", timezone="America/Sao_Paulo")
        session.add(plant)
        await session.flush()
        device = Device(plant_id=plant.id, serial_number="PER-DAY-EXPECTED-001")
        session.add(device)
        await session.flush()

        cloudy_day = date(2026, 7, 11)
        sunny_drop_day = date(2026, 7, 12)
        days = [
            # Dez dias de histórico: 20 kWh com 5 kWh/m² (rendimento 4).
            *((cloudy_day - timedelta(days=offset), "20", "5.0") for offset in range(10, 0, -1)),
            # Meio sol, metade da produção: em linha com o rendimento.
            (cloudy_day, "12", "3.0"),
            # Sol cheio e a mesma produção baixa: falha de verdade.
            (sunny_drop_day, "12", "5.0"),
        ]
        for day, energy, sun in days:
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=day,
                    energy_kwh=Decimal(energy),
                    status=DataStatus.CONSOLIDATED,
                )
            )
            session.add(
                DailyClimateObservationRecord(
                    plant_id=plant.id,
                    observation_date=day,
                    irradiation_kwh_m2=Decimal(sun),
                    source="SYNTHETIC",
                )
            )
        await session.commit()

        result = await analyze_recent_persisted_anomalies(
            session,
            plant_id=plant.id,
            expected_daily_production_kwh=Decimal("20"),
            days=2,
            end_date=sunny_drop_day,
        )

        cloudy, sunny_drop = result.daily
        assert cloudy.expected_production_kwh == Decimal("12.000")
        assert cloudy.assessment is not None
        assert cloudy.assessment.level is AnomalyLevel.NORMAL
        assert sunny_drop.expected_production_kwh == Decimal("20.000")
        assert sunny_drop.assessment is not None
        assert sunny_drop.assessment.level is AnomalyLevel.ANOMALY
        assert sunny_drop.assessment.deviation_percent == Decimal("-40.0")

    await engine.dispose()
