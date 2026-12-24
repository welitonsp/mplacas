"""Estimativa de sujeira e do valor de uma limpeza (ADR-108)."""

from __future__ import annotations

import asyncio
import dataclasses
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import mplacas.db.session as db_session
import mplacas.soiling.router as soiling_router
import mplacas.telegram.bot_service as bot_service_module
from mplacas.climate.db_models import DailyClimateObservationRecord
from mplacas.core.config import get_settings
from mplacas.core.jwt import encode_access_token
from mplacas.core.security import OperationsRole
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, Plant
from mplacas.main import app
from mplacas.maintenance.service import KIND_CLEANING, SOURCE_TELEGRAM, record_maintenance
from mplacas.organizations.db_models import OrganizationRecord
from mplacas.reports.daily_digest import (
    DailyDigestMetrics,
    gather_daily_digest_metrics,
    render_daily_digest,
)
from mplacas.soiling.estimate import (
    KIND_MANUAL,
    KIND_RAIN,
    STATUS_ESTIMATED,
    STATUS_NOT_DETECTED,
    STATUS_NOT_ENOUGH_HISTORY,
    STATUS_RAIN_CLEANING,
    STATUS_RAIN_UNKNOWN,
    Cleaning,
    SoilingFigures,
    SoilingStatus,
    estimate_soiling,
    find_cleanings,
    measure_gain,
)
from mplacas.soiling.messages import digest_line, status_message
from mplacas.soiling.service import assess_plant_soiling, latest_kwh_value
from mplacas.telegram.bot_service import TelegramBotService

START = date(2025, 1, 1)
#: 0,1% de perda por dia seco, 20 kWh por dia com as placas limpas.
RATE = Decimal("0.001")
CLEAN_KWH = Decimal(20)
SUN = Decimal(5)


def _close(
    value: Decimal | None, expected: Decimal, *, tolerance: Decimal = Decimal("0.05")
) -> bool:
    return value is not None and abs(value - expected) <= tolerance


def _sawtooth(
    rain_days: list[int], end: int, *, rate: Decimal = RATE
) -> tuple[dict[date, Decimal], dict[date, Decimal], dict[date, Decimal]]:
    """Produção que perde ``rate`` por dia seco e volta ao limpo em cada chuva.

    Devolve aproveitamento, produção e chuva por dia. Dia de chuva tem pouco
    sol e produção baixa, como na vida real.
    """
    yields: dict[date, Decimal] = {}
    production: dict[date, Decimal] = {}
    rain: dict[date, Decimal] = {}
    last_rain = 0
    for index in range(end + 1):
        day = START + timedelta(days=index)
        if index in rain_days:
            last_rain = index
            rain[day] = Decimal(12)
            production[day] = Decimal(4)
            yields[day] = Decimal(4) / Decimal(2)
            continue
        rain[day] = Decimal(0)
        kwh = CLEAN_KWH * (1 - rate * (index - last_rain))
        production[day] = kwh
        yields[day] = kwh / SUN
    return yields, production, rain


# --- conta pura ---------------------------------------------------------------


def test_find_cleanings_merges_strong_rain_and_registered_cleanings() -> None:
    rain = {
        date(2026, 5, 1): Decimal("4.9"),
        date(2026, 5, 2): Decimal(5),
        date(2026, 6, 1): Decimal(30),
        date(2026, 7, 1): Decimal(8),
    }
    cleanings = find_cleanings(
        rain_mm=rain,
        manual_cleanings=[date(2026, 6, 15), date(2026, 7, 1), date(2026, 8, 1)],
        last_day=date(2026, 7, 20),
    )
    assert [(c.day, c.kind, c.dry_days_before) for c in cleanings] == [
        (date(2026, 5, 2), KIND_RAIN, None),
        (date(2026, 6, 1), KIND_RAIN, 30),
        (date(2026, 6, 15), KIND_MANUAL, 14),
        (date(2026, 7, 1), KIND_MANUAL, 16),
    ]


def test_measure_gain_skips_rainy_days_and_needs_both_weeks() -> None:
    day = date(2026, 6, 10)
    yields = {day - timedelta(days=offset): Decimal(3) for offset in range(1, 8)}
    yields |= {day + timedelta(days=offset): Decimal("3.3") for offset in range(1, 8)}
    # Dia nublado de chuva depois da lavagem: ficaria fora mesmo com valor baixo.
    yields[day + timedelta(days=1)] = Decimal(1)
    rain = {day + timedelta(days=offset): Decimal(0) for offset in range(-7, 8)}
    rain |= {day: Decimal(10), day + timedelta(days=1): Decimal(3)}
    cleaning = Cleaning(day=day, kind=KIND_RAIN, dry_days_before=40)

    gain = measure_gain(
        cleaning, day_yields=yields, rain_mm=rain, last_complete_day=day + timedelta(days=10)
    )
    assert gain == Decimal(10)

    assert (
        measure_gain(
            cleaning, day_yields=yields, rain_mm=rain, last_complete_day=day + timedelta(days=3)
        )
        is None
    )


def test_estimate_recovers_the_soiling_rate_from_the_rain_steps() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=200)

    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=Decimal("1.20"),
    )

    assert status.status == STATUS_ESTIMATED
    assert [(e.day, e.dry_days_before) for e in status.events] == [
        (START + timedelta(days=150), 50),
        (START + timedelta(days=100), 60),
        (START + timedelta(days=40), 40),
    ]
    # A sujeira sintética é linear; a estimativa pelas medianas fica perto de 0,1 %/dia.
    rate = status.rate_percent_per_day
    assert rate is not None
    assert Decimal("0.095") <= rate <= Decimal("0.105")
    assert status.dry_days == 50
    loss = rate * 50 / 100
    assert status.loss_percent == (loss * 100).quantize(Decimal("0.1"))
    # Produção de agora: mediana dos últimos 7 dias (perda de 44 a 50 dias).
    current = CLEAN_KWH * (1 - RATE * 47)
    clean = current / (1 - loss)
    assert _close(status.lost_kwh_per_day, clean * loss)
    # Limpar hoje: nos 30 dias seguintes a perda seria 51..80 dias contra 1..30.
    assert _close(status.cleaning_value_kwh, clean * loss * 30, tolerance=Decimal("0.5"))
    assert _close(
        status.cleaning_value_brl, clean * loss * 30 * Decimal("1.20"), tolerance=Decimal("0.6")
    )
    daily_loss = rate / 100
    lost = sum(
        (
            production[START + timedelta(days=150 + k)]
            * (daily_loss * k)
            / (1 - daily_loss * k)
            for k in range(1, 51)
        ),
        Decimal(0),
    )
    assert _close(status.lost_since_cleaning_kwh, lost, tolerance=Decimal("0.5"))


def test_range_widens_with_the_noise_of_the_steps() -> None:
    """Pontos do ADR-108: taxa central 0,092 e faixa de 80% de 0,020 a 0,164 %/dia."""
    steps = [("10.8", 15), ("12.2", 57), ("7.1", 87), ("8.4", 19), ("4.2", 65), ("1.2", 75)]
    yields: dict[date, Decimal] = {}
    rain = {START + timedelta(days=index): Decimal(0) for index in range(400)}
    rain[START] = Decimal(12)
    index = 0
    for gain, dry in steps:
        index += dry
        wash = START + timedelta(days=index)
        rain[wash] = Decimal(12)
        for offset in range(1, 8):
            yields[wash - timedelta(days=offset)] = Decimal(1)
            yields[wash + timedelta(days=offset)] = 1 + Decimal(gain) / 100
    last = START + timedelta(days=index + 60)
    production = {START + timedelta(days=day): Decimal(20) for day in range(index + 61)}

    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=last,
        tariff_brl_kwh=Decimal(1),
    )

    assert len(status.events) == 6
    assert status.rate_percent_per_day == Decimal("0.092")
    assert status.low is not None and status.high is not None
    assert (status.low.loss_percent, status.loss_percent, status.high.loss_percent) == (
        Decimal("1.2"),
        Decimal("5.5"),
        Decimal("9.8"),
    )
    assert status.low.cleaning_value_brl is not None
    assert status.cleaning_value_brl is not None
    assert status.high.cleaning_value_brl is not None
    assert (
        0
        < status.low.cleaning_value_brl
        < status.cleaning_value_brl
        < status.high.cleaning_value_brl
    )


def test_estimate_without_tariff_gives_only_kwh() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=200)
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=None,
    )
    assert status.cleaning_value_kwh is not None
    assert (status.cleaning_value_brl, status.lost_brl_per_day, status.lost_since_cleaning_brl) == (
        None,
        None,
        None,
    )


def test_registered_cleaning_resets_the_dry_days() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=200)
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[START + timedelta(days=195)],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=None,
    )
    assert status.status == STATUS_RAIN_CLEANING
    assert status.last_cleaning is not None
    assert (status.last_cleaning.kind, status.dry_days) == (KIND_MANUAL, 5)


def test_cleaning_registered_today_counts_before_the_day_is_complete() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=200)
    today = START + timedelta(days=201)
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[today],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=None,
        cleanings_until=today,
    )
    assert status.status == STATUS_RAIN_CLEANING
    assert status.last_cleaning is not None
    assert (status.last_cleaning.day, status.last_cleaning.kind, status.dry_days) == (
        today,
        KIND_MANUAL,
        0,
    )
    assert "Última lavagem das placas: limpeza registrada em 21/07.\n" in status_message(status)


def test_unknown_rain_is_not_a_dry_day() -> None:
    yields, _production, rain = _sawtooth([0, 40, 100, 150], end=200)
    cleaning = Cleaning(day=START + timedelta(days=100), kind=KIND_RAIN, dry_days_before=60)
    for offset in range(1, 5):  # só 3 dias da semana antes com chuva conhecida
        del rain[cleaning.day - timedelta(days=offset)]
    assert (
        measure_gain(
            cleaning,
            day_yields=yields,
            rain_mm=rain,
            last_complete_day=START + timedelta(days=200),
        )
        is None
    )


def test_dry_spell_with_unknown_rain_is_not_measured() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=200)
    del rain[START + timedelta(days=70)]  # no meio da seca de 40 a 100
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=None,
    )
    assert [event.day for event in status.events] == [
        START + timedelta(days=150),
        START + timedelta(days=40),
    ]
    assert status.status == STATUS_NOT_ENOUGH_HISTORY


def test_current_spell_with_unknown_rain_is_not_estimated() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=200)
    del rain[START + timedelta(days=180)]
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=None,
    )
    assert (status.status, status.dry_days, status.loss_percent) == (
        STATUS_RAIN_UNKNOWN,
        50,
        None,
    )
    assert status_message(status) == (
        "Sujeira nas placas\n\n"
        "Última lavagem das placas: chuva forte em 31/05, há 50 dias.\n"
        "Falta a chuva de algum dia desde então, então não sei se as placas já foram "
        "lavadas. Mande /sujeira de novo daqui a um ou dois dias."
    )
    assert digest_line(status) is None


def test_capacity_change_near_a_rain_is_not_measured() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=200)
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=None,
        capacity_change_days=[START + timedelta(days=103)],
    )
    assert [event.day for event in status.events] == [
        START + timedelta(days=150),
        START + timedelta(days=40),
    ]
    assert status.status == STATUS_NOT_ENOUGH_HISTORY


def test_missing_production_day_withholds_the_loss_since_cleaning() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=200)
    del production[START + timedelta(days=170)]
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=Decimal("1.20"),
    )
    assert status.status == STATUS_ESTIMATED
    assert (status.lost_since_cleaning_kwh, status.lost_since_cleaning_brl) == (None, None)
    assert status.loss_percent is not None
    assert "Desde a última lavagem" not in status_message(status)


def test_recent_rain_means_the_rain_is_cleaning() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150, 195], end=200)
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=None,
    )
    assert status.status == STATUS_RAIN_CLEANING
    assert status.dry_days == 5
    assert status.loss_percent is None
    assert status.rate_percent_per_day is not None
    assert Decimal("0.095") <= status.rate_percent_per_day <= Decimal("0.105")


def test_few_measured_rains_are_not_enough() -> None:
    yields, production, rain = _sawtooth([0, 40, 100], end=140)
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=140),
        tariff_brl_kwh=None,
    )
    assert status.status == STATUS_NOT_ENOUGH_HISTORY
    assert len(status.events) == 2


def test_short_dry_spells_are_not_measured() -> None:
    yields, production, rain = _sawtooth([0, 40, 50, 100, 150], end=200)
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=None,
    )
    # A chuva de 10 dias depois da anterior não entra: seca curta demais.
    assert [e.dry_days_before for e in status.events] == [50, 50, 40]


def test_no_gain_after_rain_means_soiling_is_not_detected() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=200, rate=Decimal("-0.001"))
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=200),
        tariff_brl_kwh=None,
    )
    assert status.status == STATUS_NOT_DETECTED
    assert status.loss_percent is None


def test_loss_is_capped() -> None:
    yields, production, rain = _sawtooth([0, 40, 100, 150], end=150 + 400)
    status = estimate_soiling(
        day_yields=yields,
        daily_production_kwh=production,
        rain_mm=rain,
        manual_cleanings=[],
        last_complete_day=START + timedelta(days=550),
        tariff_brl_kwh=None,
    )
    assert status.loss_percent == Decimal("30.0")
    assert status.low is not None and status.high is not None
    assert status.low.loss_percent == status.high.loss_percent == Decimal("30.0")
    # No teto, taxa maior dá limpeza que vale menos: as pontas continuam em ordem.
    assert status.low.cleaning_value_kwh is not None
    assert status.cleaning_value_kwh is not None
    assert status.high.cleaning_value_kwh is not None
    assert (
        status.low.cleaning_value_kwh
        <= status.cleaning_value_kwh
        <= status.high.cleaning_value_kwh
    )


# --- mensagens ---------------------------------------------------------------------


def _estimated(dry_days: int = 60, brl: bool = True) -> SoilingStatus:
    events = tuple(
        Cleaning(day=date(2026, month, 1), kind=KIND_RAIN, dry_days_before=60, gain_percent=gain)
        for month, gain in ((9, Decimal("5.2")), (6, Decimal("4.8")), (3, Decimal("5.5")))
    )
    return SoilingStatus(
        status=STATUS_ESTIMATED,
        last_cleaning=Cleaning(day=date(2026, 8, 1), kind=KIND_RAIN, dry_days_before=40),
        dry_days=dry_days,
        events=events,
        rate_percent_per_day=Decimal("0.100"),
        loss_percent=Decimal("6.0"),
        lost_kwh_per_day=Decimal("1.28"),
        lost_brl_per_day=Decimal("1.59") if brl else None,
        lost_since_cleaning_kwh=Decimal("40.3"),
        lost_since_cleaning_brl=Decimal("50.04") if brl else None,
        cleaning_value_kwh=Decimal("38.30"),
        cleaning_value_brl=Decimal("47.56") if brl else None,
        tariff_brl_kwh=Decimal("1.24") if brl else None,
        low=SoilingFigures(
            loss_percent=Decimal("1.8"),
            lost_kwh_per_day=Decimal("0.37"),
            lost_brl_per_day=Decimal("0.46") if brl else None,
            lost_since_cleaning_kwh=Decimal("11.7"),
            lost_since_cleaning_brl=Decimal("14.51") if brl else None,
            cleaning_value_kwh=Decimal("11.0"),
            cleaning_value_brl=Decimal("13.64") if brl else None,
        ),
        high=SoilingFigures(
            loss_percent=Decimal("10.2"),
            lost_kwh_per_day=Decimal("2.27"),
            lost_brl_per_day=Decimal("2.81") if brl else None,
            lost_since_cleaning_kwh=Decimal("71.0"),
            lost_since_cleaning_brl=Decimal("88.04") if brl else None,
            cleaning_value_kwh=Decimal("68.2"),
            cleaning_value_brl=Decimal("84.57") if brl else None,
        ),
    )


def test_status_message_when_estimated() -> None:
    assert status_message(_estimated()) == (
        "Sujeira nas placas\n\n"
        "Última lavagem das placas: chuva forte em 01/08, há 60 dias.\n"
        "Perda estimada hoje: entre 2% e 10% da produção, entre R$ 0,46 e R$ 2,81 por dia.\n"
        "Desde a última lavagem, a sujeira já tirou entre R$ 15 e R$ 88.\n"
        "Uma limpeza hoje recupera entre R$ 14 e R$ 85 nos próximos 30 dias "
        "(menos, se chover forte antes). Abaixo de R$ 14 vale a pena; acima de R$ 85 não "
        "compensa pela produção; entre os dois, é dúvida.\n\n"
        "Como medi: em 3 lavagens depois de secas longas, a produção subiu em média "
        "0,10% por dia seco antes delas (cerca de 3% a cada mês sem chuva). É uma "
        "estimativa aproximada: de uma semana para outra a produção já varia até 13% "
        "sem ninguém mexer na usina. Por isso mostro uma faixa: ela deve conter o valor "
        "real em cerca de 8 de cada 10 casos."
    )


def test_status_message_when_the_range_starts_at_zero() -> None:
    zero = SoilingFigures(*[Decimal(0)] * 7)
    text = status_message(dataclasses.replace(_estimated(), low=zero))
    assert "Perda estimada hoje: até 10% da produção, até R$ 2,81 por dia." in text
    assert "a sujeira já tirou até R$ 88." in text
    assert (
        "Uma limpeza hoje recupera até R$ 85 nos próximos 30 dias (menos, se chover forte "
        "antes). Acima de R$ 85 não compensa pela produção; abaixo disso, ainda é dúvida."
    ) in text


def test_status_message_without_tariff_uses_kwh() -> None:
    text = status_message(_estimated(brl=False))
    assert "entre 0,4 kWh e 2,3 kWh por dia." in text
    assert "recupera entre 11 kWh e 68 kWh nos próximos 30 dias" in text
    assert "R$" not in text


def test_status_message_other_states() -> None:
    rain = SoilingStatus(
        status=STATUS_RAIN_CLEANING,
        last_cleaning=Cleaning(day=date(2026, 12, 13), kind=KIND_RAIN, dry_days_before=3),
        dry_days=1,
        events=_estimated().events,
        rate_percent_per_day=Decimal("0.100"),
    )
    assert status_message(rain).startswith(
        "Sujeira nas placas\n\n"
        "Última lavagem das placas: chuva forte em 13/12, há 1 dia.\n"
        "A chuva está lavando as placas: não precisa limpar agora.\n\n"
        "Como medi:"
    )
    none = SoilingStatus(
        status=STATUS_NOT_DETECTED, last_cleaning=None, dry_days=None, events=_estimated().events
    )
    assert "a produção não subiu depois da lavagem" in status_message(none)
    few = SoilingStatus(
        status=STATUS_NOT_ENOUGH_HISTORY,
        last_cleaning=None,
        dry_days=None,
        events=_estimated().events[:1],
    )
    assert status_message(few).endswith("Tenho 1.")


def test_digest_line_only_on_milestones() -> None:
    assert digest_line(_estimated(dry_days=60)) == (
        "Sujeira: 60 dias sem chuva forte. Perda estimada: entre 2% e 10%. Uma limpeza agora "
        "recupera entre R$ 14 e R$ 85 em 30 dias. Detalhes: /sujeira"
    )
    assert digest_line(_estimated(dry_days=61)) is None
    rain = SoilingStatus(
        status=STATUS_RAIN_CLEANING, last_cleaning=None, dry_days=30, events=()
    )
    assert digest_line(rain) is None


def _digest_metrics(soiling: SoilingStatus | None) -> DailyDigestMetrics:
    return DailyDigestMetrics(
        plant_id=uuid.uuid4(),
        target_date=date(2026, 9, 30),
        production_kwh=Decimal("20"),
        expected_daily_production_kwh=None,
        irradiation_kwh_m2=None,
        cloud_cover_percent=None,
        rendimento=None,
        rendimento_median=None,
        month_total_kwh=None,
        month_days=None,
        credit_balance_kwh=None,
        soiling=soiling,
    )


def test_digest_renders_the_soiling_line() -> None:
    text = render_daily_digest(_digest_metrics(_estimated(dry_days=90))).text
    assert "Sujeira: 90 dias sem chuva forte" in text
    assert "Sujeira" not in render_daily_digest(_digest_metrics(None)).text


# --- banco ---------------------------------------------------------------------------


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


async def _plant(session: AsyncSession, *, organization_id: uuid.UUID | None = None) -> Plant:
    organization_id = organization_id or uuid.uuid4()
    if await session.get(OrganizationRecord, organization_id) is None:
        session.add(
            OrganizationRecord(
                id=organization_id,
                name="Org",
                slug=f"org-{organization_id.hex[:8]}",
                active=True,
            )
        )
        await session.flush()
    plant = Plant(name="Usina Weliton", organization_id=organization_id)
    session.add(plant)
    await session.flush()
    return plant


async def _seed_sawtooth(
    session: AsyncSession, plant: Plant, rain_days: list[int], end: int
) -> None:
    devices = []
    for index in range(2):
        device = Device(plant_id=plant.id, serial_number=f"SN-{index}")
        session.add(device)
        await session.flush()
        devices.append(device.id)
    yields, production, rain = _sawtooth(rain_days, end)
    for day, kwh in production.items():
        for device_id in devices:
            session.add(
                DailyEnergy(
                    device_id=device_id,
                    production_date=day,
                    energy_kwh=kwh / 2,
                    status=DataStatus.CONSOLIDATED,
                )
            )
        session.add(
            DailyClimateObservationRecord(
                plant_id=plant.id,
                observation_date=day,
                irradiation_kwh_m2=kwh / yields[day],
                precipitation_mm=rain[day],
                source="OPEN_METEO",
            )
        )
    await session.flush()


async def test_service_reads_days_rain_and_registered_cleanings(session) -> None:
    plant = await _plant(session)
    await _seed_sawtooth(session, plant, [0, 40, 100, 150], 200)
    last = START + timedelta(days=200)

    status = await assess_plant_soiling(session, plant_id=plant.id, last_complete_day=last)
    assert (status.status, status.dry_days) == (STATUS_ESTIMATED, 50)
    assert status.rate_percent_per_day is not None
    assert Decimal("0.095") <= status.rate_percent_per_day <= Decimal("0.105")
    assert status.tariff_brl_kwh is None

    await record_maintenance(
        session,
        plant_id=plant.id,
        occurred_on=last - timedelta(days=2),
        kind=KIND_CLEANING,
        note=None,
        source=SOURCE_TELEGRAM,
    )
    after = await assess_plant_soiling(session, plant_id=plant.id, last_complete_day=last)
    assert (after.status, after.dry_days) == (STATUS_RAIN_CLEANING, 2)

    # Limpeza registrada hoje conta já, antes de o dia terminar.
    today = last + timedelta(days=1)
    await record_maintenance(
        session,
        plant_id=plant.id,
        occurred_on=today,
        kind=KIND_CLEANING,
        note=None,
        source=SOURCE_TELEGRAM,
    )
    same_day = await assess_plant_soiling(
        session, plant_id=plant.id, last_complete_day=last, today=today
    )
    assert same_day.last_cleaning is not None
    assert (same_day.last_cleaning.day, same_day.dry_days) == (today, 0)


async def test_kwh_value_without_report_is_unknown(session) -> None:
    plant = await _plant(session)
    assert await latest_kwh_value(session, plant_id=plant.id) is None


async def test_digest_gathers_the_soiling_estimate(session) -> None:
    plant = await _plant(session)
    await _seed_sawtooth(session, plant, [0, 40, 100, 150], 210)
    metrics = await gather_daily_digest_metrics(
        session,
        plant_id=plant.id,
        target_date=START + timedelta(days=210),
        expected_daily_production_kwh=None,
    )
    assert metrics.soiling is not None
    assert metrics.soiling.dry_days == 60
    assert "Sujeira: 60 dias sem chuva forte. Perda estimada: 6%." in (
        render_daily_digest(metrics).text
    )


async def test_telegram_sujeira(session, monkeypatch) -> None:
    plant = await _plant(session)
    await _seed_sawtooth(session, plant, [0, 40, 100, 150], 200)
    monkeypatch.setattr(
        bot_service_module, "plant_local_today", lambda _tz: START + timedelta(days=201)
    )

    reply = await TelegramBotService(session).handle_command(plant.organization_id, "/sujeira")

    assert reply.startswith(
        "Sujeira nas placas\n\n"
        "Última lavagem das placas: chuva forte em 31/05, há 50 dias.\n"
        "Perda estimada hoje: 5% da produção"
    )


async def test_telegram_sujeira_needs_a_single_plant(session) -> None:
    organization_id = uuid.uuid4()
    await _plant(session, organization_id=organization_id)
    await _plant(session, organization_id=organization_id)

    reply = await TelegramBotService(session).handle_command(organization_id, "/sujeira")
    assert reply.startswith("Não sei de qual usina você quer saber.")


# --- API -------------------------------------------------------------------------------


async def _seed_api(factory) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    async with factory() as db:
        plant = await _plant(db)
        await _seed_sawtooth(db, plant, [0, 40, 100, 150], 200)
        other_org = uuid.uuid4()
        await _plant(db, organization_id=other_org)
        await db.commit()
        return plant.organization_id, other_org, plant.id


@pytest.fixture
def api_setup(monkeypatch):
    monkeypatch.setenv("MPLACAS_JWT_SECRET", "test-jwt-secret-at-least-32-bytes-long")
    get_settings.cache_clear()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    async def _create() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db_session, "SessionFactory", factory)
    monkeypatch.setattr(soiling_router, "SessionFactory", factory)
    monkeypatch.setattr(
        soiling_router, "plant_local_today", lambda _tz: START + timedelta(days=201)
    )
    org_a, org_b, plant_id = asyncio.run(_seed_api(factory))
    yield org_a, org_b, plant_id
    asyncio.run(engine.dispose())
    get_settings.cache_clear()


def test_api_returns_the_estimate(api_setup) -> None:
    org_a, _org_b, plant_id = api_setup
    token = encode_access_token(uuid.uuid4(), org_a, OperationsRole.READ.value)

    response = TestClient(app).get(
        "/soiling/status",
        headers={"Authorization": f"Bearer {token}"},
        params={"plant_id": str(plant_id)},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["plant_id"] == str(plant_id)
    assert (body["status"], body["dry_days"]) == (STATUS_ESTIMATED, 50)
    assert Decimal("0.095") <= Decimal(body["rate_percent_per_day"]) <= Decimal("0.105")
    assert body["last_cleaning"] == {
        "day": "2025-05-31",
        "kind": "RAIN",
        "dry_days_before": 50,
        "gain_percent": "4.4",
    }
    assert [event["day"] for event in body["events"]] == ["2025-05-31", "2025-04-11", "2025-02-10"]
    assert body["range_confidence_percent"] == 80
    assert (
        Decimal(body["low"]["loss_percent"])
        <= Decimal(body["loss_percent"])
        <= Decimal(body["high"]["loss_percent"])
    )
    assert body["low"].keys() == body["high"].keys() <= body.keys()
    assert (body["horizon_days"], body["cleaning_rain_mm"], body["tariff_brl_kwh"]) == (
        30,
        "5",
        None,
    )


def test_api_does_not_show_another_organization_plant(api_setup) -> None:
    _org_a, org_b, plant_id = api_setup
    token = encode_access_token(uuid.uuid4(), org_b, OperationsRole.ADMIN.value)

    response = TestClient(app).get(
        "/soiling/status",
        headers={"Authorization": f"Bearer {token}"},
        params={"plant_id": str(plant_id)},
    )

    assert response.status_code in (403, 404)
