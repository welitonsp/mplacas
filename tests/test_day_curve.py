"""Curva do dia por inversor (item 3): conferência da unidade, coleta e API."""

from __future__ import annotations

import asyncio
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import mplacas.daycurve.router as day_curve_router
import mplacas.db.session as db_session
from mplacas.core.config import get_settings
from mplacas.core.jwt import encode_access_token
from mplacas.core.security import OperationsRole
from mplacas.daycurve.collect import collect_day_curves
from mplacas.daycurve.shape import (
    CheckedCurve,
    RawPoint,
    RejectedCurve,
    check_curve,
    parse_raw_curve,
    peak,
    plant_total,
)
from mplacas.db.base import Base
from mplacas.db.models import DailyEnergy, DataStatus, Device, DeviceDayCurve, Plant
from mplacas.main import app
from mplacas.organizations.db_models import OrganizationRecord

DAY = date(2026, 12, 14)


def _bell(start: int = 330, end: int = 1128, step: int = 5, peak_w: float = 600) -> list:
    """Curva em sino de ``start`` a ``end`` minutos, como a NEPViewer manda."""
    labels, values = [], []
    middle = (start + end) / 2
    half = (end - start) / 2
    minute = start
    while minute <= end:
        labels.append(f"{minute // 60:02d}:{minute % 60:02d}")
        x = (minute - middle) / half
        values.append(round(max(0.0, peak_w * (1 - x * x)), 1))
        minute += step
    return [labels, values]


def _payload(labels: list[str], values: list[Any]) -> dict[str, Any]:
    return {
        "legend": ["Production"],
        "xAxisData": labels,
        "series": [{"name": "Production", "data": values}],
        "weatherSeries": [],
    }


def _bell_kwh(labels: list[str], values: list[float]) -> Decimal:
    raw = parse_raw_curve(_payload(labels, values))
    total = Decimal(0)
    for a, b in zip(raw, raw[1:], strict=False):
        total += (a.value + b.value) / 2 * (b.minute - a.minute) / 60
    return total / 1000


# --- leitura crua -------------------------------------------------------------


def test_parse_drops_nulls_negatives_repeats_and_bad_labels() -> None:
    data = _payload(
        ["05:00", "05:05", "05:05", "xx", "05:15", "05:10", "05:20", "05:25"],
        [0, None, 7, 8, -1, 9, "12.5", True],
    )
    assert parse_raw_curve(data) == [
        RawPoint(300, Decimal(0)),
        RawPoint(305, Decimal(7)),
        RawPoint(310, Decimal(9)),
        RawPoint(320, Decimal("12.5")),
    ]


def test_parse_rejects_mismatched_or_missing_series() -> None:
    assert parse_raw_curve(None) == []
    assert parse_raw_curve({"xAxisData": ["05:00"], "series": []}) == []
    assert parse_raw_curve(_payload(["05:00", "05:05"], [1])) == []


# --- conferência da unidade -----------------------------------------------------


def test_power_in_watts_is_accepted_when_energy_matches_the_day() -> None:
    labels, values = _bell()
    daily = _bell_kwh(labels, values)
    result = check_curve(parse_raw_curve(_payload(labels, values)), daily.quantize(Decimal("0.1")))
    assert isinstance(result, CheckedCurve)
    assert result.reported_as == "POWER_W"
    assert result.points[0] == (330, 0)
    assert max(w for _, w in result.points) == 600
    assert abs(result.curve_kwh - daily) < Decimal("0.01")


def test_power_in_kilowatts_is_converted_to_watts() -> None:
    labels, values = _bell(peak_w=600)
    daily = _bell_kwh(labels, values)
    kw = [v / 1000 for v in values]
    result = check_curve(parse_raw_curve(_payload(labels, kw)), daily)
    assert isinstance(result, CheckedCurve)
    assert result.reported_as == "POWER_KW"
    assert max(w for _, w in result.points) == 600


def test_cumulative_energy_becomes_power() -> None:
    labels = [f"{m // 60:02d}:{m % 60:02d}" for m in range(360, 1081, 5)]
    # 0,3 kWh por hora o dia todo: potência constante de 300 W.
    cumulative = [round(0.3 * (m - 360) / 60, 4) for m in range(360, 1081, 5)]
    result = check_curve(parse_raw_curve(_payload(labels, cumulative)), Decimal("3.6"))
    assert isinstance(result, CheckedCurve)
    assert result.reported_as == "CUMULATIVE_KWH"
    assert {w for _, w in result.points} == {300}
    assert result.curve_kwh == Decimal("3.600")


def test_curve_with_gaps_covering_part_of_the_day_is_still_accepted_in_watts() -> None:
    labels, values = _bell()
    daily = _bell_kwh(labels, values) / Decimal("0.7")
    result = check_curve(parse_raw_curve(_payload(labels, values)), daily)
    assert isinstance(result, CheckedCurve)
    assert result.reported_as == "POWER_W"


def test_long_gap_does_not_count_as_measured_energy() -> None:
    # 06:00–06:30 e 17:40–18:10 a 1 kW, com 11h10 sem leitura no meio: só a
    # hora lida conta (1 kWh), não a ponte de 670 min pelo buraco.
    minutes = [360 + 5 * i for i in range(7)] + [1060 + 5 * i for i in range(7)]
    labels = [f"{m // 60:02d}:{m % 60:02d}" for m in minutes]
    result = check_curve(parse_raw_curve(_payload(labels, [1000] * 14)), Decimal("1.2"))
    assert isinstance(result, CheckedCurve)
    assert result.curve_kwh == Decimal("1.000")


def test_curve_that_does_not_match_the_day_is_rejected_with_ratios() -> None:
    labels, values = _bell()
    result = check_curve(parse_raw_curve(_payload(labels, values)), Decimal("100"))
    assert isinstance(result, RejectedCurve)
    assert result.reason == "energy_mismatch"
    assert set(result.ratios) == {"POWER_W", "POWER_KW"}


def test_curve_without_daily_energy_or_points_is_rejected() -> None:
    labels, values = _bell()
    raw = parse_raw_curve(_payload(labels, values))
    assert check_curve(raw, None) == RejectedCurve("no_daily_energy", {})
    assert check_curve(raw, Decimal(0)) == RejectedCurve("no_daily_energy", {})
    assert check_curve(raw[:5], Decimal(3)) == RejectedCurve("too_few_points", {})


# --- soma da usina ----------------------------------------------------------------


def test_plant_total_interpolates_on_a_5_minute_grid() -> None:
    a = [(600, 100), (610, 300)]
    b = [(603, 50), (608, 50)]
    assert plant_total([a, b]) == [(600, 100), (605, 250), (610, 300)]


def test_plant_total_leaves_long_gaps_empty() -> None:
    a = [(600, 100), (700, 100)]
    total = plant_total([a])
    assert total[0] == (600, 100)
    assert total[1] == (605, None)
    assert total[-1] == (700, 100)
    assert plant_total([]) == []


def test_peak_picks_first_highest_value() -> None:
    assert peak([(600, 5), (605, None), (610, 9), (615, 9)]) == (610, 9)
    assert peak([(600, None)]) is None


# --- coleta ---------------------------------------------------------------------------


async def _org_plant(session: AsyncSession, organization_id: uuid.UUID | None = None) -> Plant:
    organization_id = organization_id or uuid.uuid4()
    session.add(
        OrganizationRecord(
            id=organization_id, name="Org", slug=f"org-{organization_id.hex[:8]}", active=True
        )
    )
    await session.flush()
    plant = Plant(name="Usina", organization_id=organization_id)
    session.add(plant)
    await session.flush()
    return plant


async def _seed_devices(
    session: AsyncSession, plant: Plant, daily: list[Decimal | None]
) -> list[Device]:
    devices = []
    for index, kwh in enumerate(daily, start=1):
        device = Device(plant_id=plant.id, provider="NEPVIEWER", serial_number=f"SN{index}")
        session.add(device)
        await session.flush()
        if kwh is not None:
            session.add(
                DailyEnergy(
                    device_id=device.id,
                    production_date=DAY,
                    energy_kwh=kwh,
                    status=DataStatus.CONSOLIDATED,
                    source="NEPVIEWER_V2",
                )
            )
        devices.append(device)
    await session.flush()
    return devices


class _Source:
    def __init__(self, payloads: dict[str, Any]) -> None:
        self.payloads = payloads
        self.calls: list[tuple[str, date]] = []

    async def get_day_power_curve_raw(self, serial_number: str, day: date) -> dict[str, Any]:
        self.calls.append((serial_number, day))
        payload = self.payloads[serial_number]
        if isinstance(payload, Exception):
            raise payload
        return payload


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


@pytest.mark.asyncio
async def test_collect_saves_checked_curves_and_skips_the_rest(session, caplog) -> None:
    labels, values = _bell()
    daily = _bell_kwh(labels, values)
    plant = await _org_plant(session)
    devices = await _seed_devices(session, plant, [daily, Decimal("50"), daily])
    source = _Source(
        {
            "SN1": _payload(labels, values),
            "SN2": _payload(labels, values),  # não bate com 50 kWh
            "SN3": RuntimeError("SN3 fora do ar"),
        }
    )

    saved = await collect_day_curves(
        session, source_client=source, plant_id=plant.id, day=DAY, source="NEPVIEWER_V2"
    )
    await session.commit()

    assert saved == 1
    assert source.calls == [("SN1", DAY), ("SN2", DAY), ("SN3", DAY)]
    rows = (await session.scalars(select(DeviceDayCurve))).all()
    assert [(row.device_id, row.curve_date, row.reported_as) for row in rows] == [
        (devices[0].id, DAY, "POWER_W")
    ]
    assert rows[0].points[0] == [330, 0]
    messages = [record.getMessage() for record in caplog.records]
    assert "day_curve_rejected" in messages and "day_curve_fetch_failed" in messages
    assert "SN2" not in caplog.text and "SN3" not in caplog.text

    # Repetir o dia substitui a curva em vez de duplicar.
    source.payloads["SN1"] = _payload(labels, [v / 1000 for v in values])
    source.payloads["SN3"] = _payload(labels, values)
    assert (
        await collect_day_curves(
            session, source_client=source, plant_id=plant.id, day=DAY, source="NEPVIEWER_V2"
        )
        == 2
    )
    await session.commit()
    rows = (
        await session.scalars(select(DeviceDayCurve).order_by(DeviceDayCurve.reported_as))
    ).all()
    assert sorted(row.reported_as for row in rows) == ["POWER_KW", "POWER_W"]


@pytest.mark.asyncio
async def test_run_solar_collection_never_fails_because_of_the_curve(monkeypatch) -> None:
    import mplacas.collection.job as job

    class _Boom:
        async def __aenter__(self):
            raise RuntimeError("banco fora")

        async def __aexit__(self, *_):
            return None

    monkeypatch.setattr(job, "SessionFactory", lambda: _Boom())
    await job._collect_day_curves_best_effort(
        client=object(), plant_id=uuid.uuid4(), target_date=DAY, provider="NEPVIEWER"
    )


# --- API ------------------------------------------------------------------------------


async def _seed_api(factory) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    labels, values = _bell()
    daily = _bell_kwh(labels, values)
    async with factory() as db:
        plant = await _org_plant(db)
        await _seed_devices(db, plant, [daily, daily, Decimal("50"), None])
        source = _Source(
            {
                "SN1": _payload(labels, values),
                "SN2": _payload(labels, values),
                "SN3": _payload(labels, values),  # não fecha com 50 kWh
                "SN4": _payload(labels, values),  # sem produção no dia
            }
        )
        await collect_day_curves(
            db, source_client=source, plant_id=plant.id, day=DAY, source="NEPVIEWER_V2"
        )
        other = await _org_plant(db)
        await db.commit()
        return plant.organization_id, other.organization_id, plant.id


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
    monkeypatch.setattr(day_curve_router, "SessionFactory", factory)
    seeded = asyncio.run(_seed_api(factory))
    yield seeded
    asyncio.run(engine.dispose())
    get_settings.cache_clear()


def _get(org: uuid.UUID, plant_id: uuid.UUID, **params: str):
    token = encode_access_token(uuid.uuid4(), org, OperationsRole.READ.value)
    return TestClient(app).get(
        "/day-curve",
        headers={"Authorization": f"Bearer {token}"},
        params={"plant_id": str(plant_id), **params},
    )


def test_api_returns_latest_day_with_devices_and_total(api_setup) -> None:
    org, _other, plant_id = api_setup
    response = _get(org, plant_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["date"] == "2026-12-14"
    assert body["available_dates"] == ["2026-12-14"]
    assert [d["serial_number"] for d in body["devices"]] == ["SN1", "SN2"]
    first = body["devices"][0]
    assert (first["peak_w"], first["first_at"], first["last_at"]) == (600, "05:30", "18:45")
    assert first["points"][0] == ["05:30", 0]
    assert (first["coverage_percent"], first["day_energy_kwh"] is not None) == ("100", True)
    assert body["missing_devices"] == ["SN3"]
    assert body["total"]["peak_w"] == 1200
    assert body["total"]["points"][0] == ["05:30", 0]


def test_api_day_without_curve_is_empty(api_setup) -> None:
    org, _other, plant_id = api_setup
    body = _get(org, plant_id, date="2026-12-01").json()
    assert body["date"] == "2026-12-01"
    assert body["devices"] == []
    assert body["missing_devices"] == []
    assert body["total"] == {"peak_w": None, "peak_at": None, "points": []}
    assert body["available_dates"] == ["2026-12-14"]


def test_api_rejects_bad_date_and_other_organization(api_setup) -> None:
    org, other, plant_id = api_setup
    assert _get(org, plant_id, date="14/12/2026").status_code == 422
    assert _get(other, plant_id).status_code in (403, 404)


@pytest.mark.asyncio
async def test_queued_retry_also_saves_the_curve_inside_the_worker_transaction(session) -> None:
    from mplacas.collection.drain import _collect_day_curve_in_session

    labels, values = _bell()
    plant = await _org_plant(session)
    # Produção do dia só com flush, como no worker antes do commit.
    devices = await _seed_devices(session, plant, [_bell_kwh(labels, values)])
    source = _Source({"SN1": _payload(labels, values)})

    await _collect_day_curve_in_session(
        session, client=source, plant_id=plant.id, day=DAY, provider="NEPVIEWER"
    )
    await session.commit()

    rows = (await session.scalars(select(DeviceDayCurve))).all()
    assert [(row.device_id, row.reported_as) for row in rows] == [(devices[0].id, "POWER_W")]


@pytest.mark.asyncio
async def test_queued_retry_keeps_the_day_when_the_curve_fails(
    session, monkeypatch, caplog
) -> None:
    from mplacas.collection.drain import _collect_day_curve_in_session

    async def _boom(*args, **kwargs):
        raise RuntimeError("curva fora do ar")

    monkeypatch.setattr("mplacas.daycurve.collect.collect_day_curves", _boom)
    plant = await _org_plant(session)
    await _seed_devices(session, plant, [Decimal("3")])

    await _collect_day_curve_in_session(
        session, client=None, plant_id=plant.id, day=DAY, provider="NEPVIEWER"
    )
    await session.commit()

    assert (await session.scalars(select(DailyEnergy))).all()
    assert "day_curve_collection_failed" in [record.getMessage() for record in caplog.records]
