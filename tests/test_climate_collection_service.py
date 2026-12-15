from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.climate.collection_service import (
    ClimateCollectionError,
    collect_and_persist_daily_climate,
)
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.climate.models import DailyClimateObservation
from mplacas.data_quality import DataQualityError
from mplacas.db.base import Base
from mplacas.db.models import Plant
from mplacas.photovoltaic.db_models import DailySolarModelResultRecord
from mplacas.photovoltaic.poa import MODEL_VERSION


class FakeClimateProvider:
    def __init__(self, observations: tuple[DailyClimateObservation, ...]) -> None:
        self.observations = observations
        self.calls = 0

    async def daily_observations(
        self,
        *,
        latitude: float,
        longitude: float,
        start_date: date,
        end_date: date,
    ) -> tuple[DailyClimateObservation, ...]:
        self.calls += 1
        assert latitude == pytest.approx(-17.744)
        assert longitude == pytest.approx(-48.625)
        return self.observations


def _observations(irradiation: str = "5.100") -> tuple[DailyClimateObservation, ...]:
    return (
        DailyClimateObservation(
            observation_date=date(2026, 7, 12),
            irradiation_kwh_m2=Decimal(irradiation),
            cloud_cover_percent=Decimal("35.0"),
            precipitation_mm=Decimal("0.0"),
            source="SYNTHETIC_WEATHER",
        ),
        DailyClimateObservation(
            observation_date=date(2026, 7, 13),
            irradiation_kwh_m2=Decimal("4.200"),
            cloud_cover_percent=Decimal("55.0"),
            precipitation_mm=Decimal("1.2"),
            source="SYNTHETIC_WEATHER",
        ),
    )


@pytest.mark.asyncio
async def test_collects_and_upserts_climate_observations_idempotently() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(
            name="Synthetic plant",
            latitude=Decimal("-17.744000"),
            longitude=Decimal("-48.625000"),
            array_tilt_degrees=Decimal("20"),
            array_azimuth_degrees=Decimal("0"),
            module_technology="MONOCRYSTALLINE_SILICON",
        )
        session.add(plant)
        await session.commit()

        first_provider = FakeClimateProvider(_observations())
        first = await collect_and_persist_daily_climate(
            session,
            plant_id=plant.id,
            provider=first_provider,
            start_date=date(2026, 7, 12),
            end_date=date(2026, 7, 13),
        )
        await session.commit()

        assert first.received == 2
        assert first.persistence.inserted == 2
        assert first.persistence.updated == 0
        assert first.solar_projection.inserted == 2
        assert first.solar_projection.skipped == 0

        second = await collect_and_persist_daily_climate(
            session,
            plant_id=plant.id,
            provider=FakeClimateProvider(_observations()),
            start_date=date(2026, 7, 12),
            end_date=date(2026, 7, 13),
        )
        assert second.persistence.unchanged == 2
        assert second.solar_projection.unchanged == 2

        third = await collect_and_persist_daily_climate(
            session,
            plant_id=plant.id,
            provider=FakeClimateProvider(_observations("5.900")),
            start_date=date(2026, 7, 12),
            end_date=date(2026, 7, 13),
        )
        await session.commit()
        assert third.persistence.updated == 1
        assert third.solar_projection.updated == 1
        assert third.solar_projection.unchanged == 1

        count = await session.scalar(
            select(func.count()).select_from(DailyClimateObservationRecord)
        )
        assert count == 2
        solar_results = (
            await session.scalars(
                select(DailySolarModelResultRecord).order_by(
                    DailySolarModelResultRecord.observation_date
                )
            )
        ).all()
        assert len(solar_results) == 2
        assert solar_results[0].model_version == MODEL_VERSION
        assert solar_results[0].climate_source == "SYNTHETIC_WEATHER"
        assert solar_results[0].latitude_degrees == Decimal("-17.744000")
        assert solar_results[0].poa_irradiation_kwh_m2 > solar_results[0].ghi_kwh_m2
        assert solar_results[0].temperature_adjusted_poa_equivalent_kwh_m2 is None
        assert solar_results[0].assumptions_json["decomposition"] == "ERBS_DAILY"
        assert "TEMPERATURE_UNAVAILABLE" in solar_results[0].quality_flags

    await engine.dispose()


@pytest.mark.asyncio
async def test_persists_and_round_trips_temperature_mean_c() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(
            name="Synthetic plant",
            latitude=Decimal("-17.744000"),
            longitude=Decimal("-48.625000"),
        )
        session.add(plant)
        await session.commit()

        observations = (
            DailyClimateObservation(
                observation_date=date(2026, 7, 12),
                irradiation_kwh_m2=Decimal("5.100"),
                cloud_cover_percent=Decimal("35.0"),
                precipitation_mm=Decimal("0.0"),
                temperature_mean_c=Decimal("28.40"),
                source="SYNTHETIC_WEATHER",
            ),
            DailyClimateObservation(
                observation_date=date(2026, 7, 13),
                irradiation_kwh_m2=Decimal("4.200"),
                cloud_cover_percent=Decimal("55.0"),
                precipitation_mm=Decimal("1.2"),
                temperature_mean_c=None,
                source="SYNTHETIC_WEATHER",
            ),
        )
        result = await collect_and_persist_daily_climate(
            session,
            plant_id=plant.id,
            provider=FakeClimateProvider(observations),
            start_date=date(2026, 7, 12),
            end_date=date(2026, 7, 13),
        )
        await session.commit()

        assert result.solar_projection.skipped == 2
        assert result.solar_projection.skip_reason is not None
        assert "missing plant configuration" in result.solar_projection.skip_reason

        records = (
            await session.scalars(
                select(DailyClimateObservationRecord).order_by(
                    DailyClimateObservationRecord.observation_date
                )
            )
        ).all()
        assert records[0].temperature_mean_c == Decimal("28.40")
        assert records[1].temperature_mean_c is None

    await engine.dispose()


@pytest.mark.asyncio
async def test_requires_plant_coordinates_before_collection() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(name="Plant without location")
        session.add(plant)
        await session.commit()

        with pytest.raises(ClimateCollectionError, match="coordinates"):
            await collect_and_persist_daily_climate(
                session,
                plant_id=plant.id,
                provider=FakeClimateProvider(tuple()),
                start_date=date(2026, 7, 13),
                end_date=date(2026, 7, 13),
            )

    await engine.dispose()

@pytest.mark.asyncio
async def test_climate_source_identity_is_shared_by_persistence_and_projection() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            plant = Plant(
                name="Synthetic canonical source",
                latitude=Decimal("-17.744000"),
                longitude=Decimal("-48.625000"),
                array_tilt_degrees=Decimal("20"),
                array_azimuth_degrees=Decimal("0"),
                module_technology="MONOCRYSTALLINE_SILICON",
            )
            session.add(plant)
            await session.commit()
            padded = tuple(replace(obs, source=" SYNTHETIC_WEATHER ") for obs in _observations())
            for observations in (padded, _observations()):
                result = await collect_and_persist_daily_climate(
                    session, plant_id=plant.id, provider=FakeClimateProvider(observations),
                    start_date=date(2026, 7, 12), end_date=date(2026, 7, 13),
                )
                await session.commit()
            assert result.persistence.unchanged == 2
            assert result.solar_projection.unchanged == 2
            climate = (await session.scalars(select(DailyClimateObservationRecord))).all()
            solar = (await session.scalars(select(DailySolarModelResultRecord))).all()
            assert len(climate) == len(solar) == 2
            assert {row.source for row in climate} == {"SYNTHETIC_WEATHER"}
            assert {row.climate_source for row in solar} == {"SYNTHETIC_WEATHER"}

            bad = (_observations()[0], replace(_observations()[1],
                                               precipitation_mm=Decimal("100000000")))
            with pytest.raises(DataQualityError, match="ABOVE_MAXIMUM"):
                await collect_and_persist_daily_climate(
                    session, plant_id=plant.id, provider=FakeClimateProvider(bad),
                    start_date=date(2026, 7, 12), end_date=date(2026, 7, 13),
                )
            assert not session.new
            assert not session.dirty
            assert await session.scalar(
                select(func.count()).select_from(DailyClimateObservationRecord)
            ) == 2
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_records_where_the_sun_came_from_and_updates_it() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        plant = Plant(
            name="Synthetic plant",
            latitude=Decimal("-17.744000"),
            longitude=Decimal("-48.625000"),
            array_tilt_degrees=Decimal("20"),
            array_azimuth_degrees=Decimal("0"),
            module_technology="MONOCRYSTALLINE_SILICON",
        )
        session.add(plant)
        await session.commit()

        archive = tuple(
            replace(item, irradiation_source="ARCHIVE") for item in _observations()
        )
        await collect_and_persist_daily_climate(
            session,
            plant_id=plant.id,
            provider=FakeClimateProvider(archive),
            start_date=date(2026, 7, 12),
            end_date=date(2026, 7, 13),
        )
        await session.commit()

        # A nova coleta traz o mesmo número do sol, mas agora do satélite:
        # a linha muda só a origem, sem duplicar o dia.
        satellite = (replace(archive[0], irradiation_source="SATELLITE"), archive[1])
        result = await collect_and_persist_daily_climate(
            session,
            plant_id=plant.id,
            provider=FakeClimateProvider(satellite),
            start_date=date(2026, 7, 12),
            end_date=date(2026, 7, 13),
        )
        await session.commit()
        assert result.persistence.updated == 1
        assert result.persistence.unchanged == 1

        rows = (
            await session.scalars(
                select(DailyClimateObservationRecord).order_by(
                    DailyClimateObservationRecord.observation_date
                )
            )
        ).all()
        assert [row.irradiation_source for row in rows] == ["SATELLITE", "ARCHIVE"]
        assert len(rows) == 2

    await engine.dispose()


def test_blank_sun_origin_is_rejected() -> None:
    observation = replace(_observations()[0], irradiation_source="  ")
    with pytest.raises(DataQualityError):
        observation.validate()
