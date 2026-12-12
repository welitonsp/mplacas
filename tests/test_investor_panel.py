"""Painel do investidor: rota (`/energy/investor/latest`) e serviço (ADR-079)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import mplacas.db.session as db_session
import mplacas.intelligence.investor_service as investor_service
import mplacas.intelligence.router as intelligence_router
import mplacas.market.service as market_service
from mplacas.core.config import get_settings
from mplacas.core.jwt import encode_access_token
from mplacas.core.security import OperationsRole
from mplacas.db.base import Base
from mplacas.db.models import Plant
from mplacas.intelligence.investor_metrics import add_months
from mplacas.intelligence.investor_service import InvestorUnavailableReason, get_investor_panel
from mplacas.main import app
from mplacas.market.db_models import MarketIndexMonthlyRecord
from mplacas.organizations.db_models import OrganizationRecord

PLANT = uuid.UUID("00000000-0000-0000-0000-0000000000c1")
TODAY = date(2026, 10, 19)


async def _factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False), engine


async def _seed(factory, **plant_fields) -> tuple[uuid.UUID, uuid.UUID]:
    async with factory() as session:
        org_a, org_b = uuid.uuid4(), uuid.uuid4()
        session.add_all(
            [
                OrganizationRecord(id=org_a, name="A", slug=f"a-{org_a.hex[:8]}", active=True),
                OrganizationRecord(id=org_b, name="B", slug=f"b-{org_b.hex[:8]}", active=True),
            ]
        )
        session.add(Plant(id=PLANT, organization_id=org_a, name="Casa", **plant_fields))
        # 14 meses de CDI (1,1% a.m.) e IPCA (0,4% a.m.) já guardados.
        for k in range(0, 15):
            month = add_months("2025-08", k)
            session.add_all(
                [
                    MarketIndexMonthlyRecord(
                        index_code="CDI",
                        reference_month=month,
                        rate_percent=Decimal("1.1"),
                        source="TEST",
                    ),
                    MarketIndexMonthlyRecord(
                        index_code="IPCA",
                        reference_month=month,
                        rate_percent=Decimal("0.4"),
                        source="TEST",
                    ),
                ]
            )
        await session.commit()
        return org_a, org_b


def _snapshot(month: str, savings: str, version: str = "0.3.0") -> SimpleNamespace:
    return SimpleNamespace(
        report=SimpleNamespace(
            reference_month=month,
            calculation_version=version,
            metrics=(SimpleNamespace(key="estimated_savings_brl", value=savings),),
        )
    )


class _FakeSnapshots:
    items: tuple = ()

    def __init__(self, session, plant_scope=None) -> None:
        pass

    async def list_for_plant(self, *, plant_id):
        return type(self).items


@pytest.fixture(autouse=True)
def _reset_market_throttle():
    market_service._last_attempt.clear()


def test_service_returns_realized_and_projection_with_coverage_flags(monkeypatch) -> None:
    factory, engine = asyncio.run(_factory())
    asyncio.run(
        _seed(
            factory,
            investment_amount_brl=Decimal("11200.00"),
            commissioned_on=date(2025, 9, 1),
        )
    )
    _FakeSnapshots.items = (_snapshot("2026-08", "250.00", "0.2.0"), _snapshot("2026-09", "264.00"))
    monkeypatch.setattr(investor_service, "MonthlyReportSnapshotRepository", _FakeSnapshots)

    async def run():
        async with factory() as session:
            return await get_investor_panel(session, plant_id=PLANT, today=TODAY, bcb_client=None)

    panel = asyncio.run(run())
    asyncio.run(engine.dispose())

    assert panel.unavailable_reason is None
    assert panel.cycles_counted == 2
    assert panel.calculation_versions == ("0.2.0", "0.3.0")
    assert panel.includes_pre_correction_cycles is True
    assert panel.low_confidence_baseline is True
    assert panel.indices_as_of_month == "2026-09"
    assert panel.realized is not None
    assert panel.realized.months_elapsed == 12
    assert panel.realized.accumulated_savings_brl == Decimal("514.00")
    assert panel.projection is not None
    assert panel.projection.wire_b_applied is False  # sem fatura confirmada com Fio B
    assert panel.projection.irr_per_year is not None
    # CDI de 12 meses a 1,1% a.m. = 14,03% a.a.
    assert panel.cdi_12m_per_year == Decimal("0.1403")
    # Média de partida: os 2 meses existentes (≤ 12) e, com 2 meses, a confiança
    # continua baixa. Premissas conservadoras novas chegam ao painel.
    assert panel.projection.baseline_cycles == 2
    assert panel.projection.baseline_monthly_savings_brl == Decimal("257.00")
    # (250 + 264) ÷ 2 × 12 ÷ 11.200 = 27,5% do investimento ao ano.
    assert panel.projection.annual_saving_over_investment == Decimal("0.2754")
    assert panel.projection.irr_spread_over_cdi_per_year is not None
    assert panel.premises is not None
    assert panel.premises.om_per_year_fraction == Decimal("0.01")
    assert panel.premises.inverter_replacement_fraction == Decimal("0.35")
    assert panel.premises.inverter_replacement_years == (12, 24)


@pytest.mark.parametrize(
    ("plant_fields", "reason"),
    [
        ({}, InvestorUnavailableReason.INVESTMENT_NOT_REGISTERED),
        (
            {"investment_amount_brl": Decimal("11200.00")},
            InvestorUnavailableReason.COMMISSIONING_DATE_MISSING,
        ),
        (
            {"investment_amount_brl": Decimal("11200.00"), "commissioned_on": date(2025, 9, 1)},
            InvestorUnavailableReason.NO_CONSOLIDATED_SAVINGS,
        ),
    ],
)
def test_service_explains_what_is_missing(monkeypatch, plant_fields, reason) -> None:
    factory, engine = asyncio.run(_factory())
    asyncio.run(_seed(factory, **plant_fields))
    _FakeSnapshots.items = ()
    monkeypatch.setattr(investor_service, "MonthlyReportSnapshotRepository", _FakeSnapshots)

    async def run():
        async with factory() as session:
            return await get_investor_panel(session, plant_id=PLANT, today=TODAY, bcb_client=None)

    panel = asyncio.run(run())
    asyncio.run(engine.dispose())
    assert panel.unavailable_reason == reason
    assert panel.projection is None and panel.realized is None


def _panel(monkeypatch, snapshots, **plant_fields):
    factory, engine = asyncio.run(_factory())
    asyncio.run(_seed(factory, **plant_fields))
    _FakeSnapshots.items = snapshots
    monkeypatch.setattr(investor_service, "MonthlyReportSnapshotRepository", _FakeSnapshots)

    async def run():
        async with factory() as session:
            return await get_investor_panel(session, plant_id=PLANT, today=TODAY, bcb_client=None)

    panel = asyncio.run(run())
    asyncio.run(engine.dispose())
    return panel


def test_only_the_commissioning_month_bill_is_not_enough(monkeypatch) -> None:
    # A fatura do mês da ligação é de geração parcial e não entra na conta; o
    # motivo é "falta fatura", nunca "Banco Central indisponível".
    panel = _panel(
        monkeypatch,
        (_snapshot("2025-09", "120.00"),),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )
    assert panel.unavailable_reason == InvestorUnavailableReason.NO_CONSOLIDATED_SAVINGS
    assert panel.cycles_counted == 0


def test_short_version_string_is_not_flagged_as_pre_correction(monkeypatch) -> None:
    panel = _panel(
        monkeypatch,
        (_snapshot("2026-09", "264.00", "0.4"),),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )
    assert panel.includes_pre_correction_cycles is False


def test_route_is_tenant_scoped_and_serializes_unavailable_state(monkeypatch) -> None:
    monkeypatch.setenv("MPLACAS_JWT_SECRET", "test-jwt-secret-at-least-32-bytes-long")
    # Host do BCB fora da lista: a rota nunca sai para a rede, só usa o banco.
    monkeypatch.setenv("MPLACAS_EXTERNAL_HTTP_ALLOWED_HOSTS", "api.nepviewer.net")
    get_settings.cache_clear()
    factory, engine = asyncio.run(_factory())
    org_a, org_b = asyncio.run(_seed(factory))
    monkeypatch.setattr(db_session, "SessionFactory", factory)
    monkeypatch.setattr(intelligence_router, "SessionFactory", factory)
    token_a = encode_access_token(uuid.uuid4(), org_a, OperationsRole.READ.value)
    token_b = encode_access_token(uuid.uuid4(), org_b, OperationsRole.ADMIN.value)

    with TestClient(app) as client:
        own = client.get(
            f"/energy/investor/latest?plant_id={PLANT}",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        foreign = client.get(
            f"/energy/investor/latest?plant_id={PLANT}",
            headers={"Authorization": f"Bearer {token_b}"},
        )

    asyncio.run(engine.dispose())
    get_settings.cache_clear()
    assert own.status_code == 200
    body = own.json()
    assert body["unavailable_reason"] == "INVESTMENT_NOT_REGISTERED"
    assert body["projection"] is None
    assert body["indices"]["source"].startswith("Banco Central")
    assert foreign.status_code == 404


def test_cycle_computed_without_full_tariff_marks_the_estimate(monkeypatch) -> None:
    # 0.4.0, mas a vigência do ciclo não estava cadastrada (ADR-080): a
    # economia é um piso e o painel não pode tratá-la como corrigida.
    snapshot = _snapshot("2026-11", "300.00", "0.4.0")
    snapshot.report.metrics = snapshot.report.metrics + (
        SimpleNamespace(key="savings_tariff_source", value="BILL_TARIFF"),
    )
    panel = _panel(
        monkeypatch,
        (snapshot,),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )
    assert panel.includes_pre_correction_cycles is True

    full = _snapshot("2026-09", "612.16", "0.4.0")
    full.report.metrics = full.report.metrics + (
        SimpleNamespace(key="savings_tariff_source", value="DISTRIBUTOR_FULL_TARIFF"),
    )
    panel = _panel(
        monkeypatch,
        (full,),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )
    assert panel.includes_pre_correction_cycles is False


def test_serializer_exposes_the_new_projection_fields(monkeypatch) -> None:
    panel = _panel(
        monkeypatch,
        (_snapshot("2026-08", "250.00"), _snapshot("2026-09", "264.00")),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )
    body = intelligence_router._serialize_investor(panel)
    projection = body["projection"]
    assert isinstance(projection, dict)
    assert projection["baseline_cycles"] == 2
    assert projection["annual_saving_over_investment"] == "0.2754"
    spread = Decimal(str(projection["irr_spread_over_cdi_per_year"]))
    assert spread == Decimal(str(projection["irr_per_year"])) - Decimal(
        str(projection["cdi_net_per_year"])
    )
    last = projection["patrimony"][-1]  # type: ignore[index]
    # Deflacionado a partir de hoje: 13 meses desde a ligação (set/2025 → out/2026).
    deflator = (Decimal("1") + panel.premises.ipca_per_year) ** (Decimal(25 * 12 - 13) / 12)  # type: ignore[union-attr]
    nominal = Decimal(last["solar_path_brl"])
    assert abs(Decimal(last["solar_path_real_brl"]) - nominal / deflator) < Decimal("0.02")
    premises = body["premises"]
    assert isinstance(premises, dict)
    assert premises["inverter_replacement_years"] == [12, 24]
    assert premises["inverter_replacement_year"] == 12
    assert premises["om_per_year_fraction"] == "0.01"


def test_low_confidence_follows_the_trailing_window_not_the_bill_count(monkeypatch) -> None:
    # 14 faturas contíguas depois da ligação: a janela de 12 meses está cheia.
    months = [add_months("2025-09", k) for k in range(1, 15)]
    panel = _panel(
        monkeypatch,
        tuple(_snapshot(m, "250.00", "0.4.0") for m in months),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )
    assert panel.cycles_counted == 14
    assert panel.projection is not None and panel.projection.baseline_cycles == 12
    assert panel.low_confidence_baseline is False


def test_warning_flags_are_separated_by_cause(monkeypatch) -> None:
    kwargs = dict(investment_amount_brl=Decimal("11200.00"), commissioned_on=date(2025, 9, 1))
    # Versão anterior à 0.4.0: subestima; não é piso de tarifa.
    old = _panel(monkeypatch, (_snapshot("2026-08", "250.00", "0.2.0"),), **kwargs)
    assert old.pre_injection_fix is True and old.bill_tariff_floor is False
    assert old.includes_pre_correction_cycles is True
    # 0.4.0 sem tarifa homologada: piso; não é versão antiga.
    floor = _snapshot("2026-08", "250.00", "0.4.0")
    floor.report.metrics = floor.report.metrics + (
        SimpleNamespace(key="savings_tariff_source", value="BILL_TARIFF"),
    )
    only_floor = _panel(monkeypatch, (floor,), **kwargs)
    assert only_floor.pre_injection_fix is False and only_floor.bill_tariff_floor is True
    clean = _panel(monkeypatch, (_snapshot("2026-08", "250.00", "0.4.0"),), **kwargs)
    assert clean.pre_injection_fix is False and clean.bill_tariff_floor is False
    assert clean.includes_pre_correction_cycles is False
    body = intelligence_router._serialize_investor(old)
    assert body["pre_injection_fix"] is True and body["bill_tariff_floor"] is False


def test_commissioning_month_bill_does_not_raise_warnings_or_versions(monkeypatch) -> None:
    # A fatura do mês da ligação (setembro/2025) é antiga e BILL_TARIFF, mas está
    # fora da conta: não pode acender avisos nem entrar nas versões.
    partial = _snapshot("2025-09", "50.00", "0.1.0")
    partial.report.metrics = partial.report.metrics + (
        SimpleNamespace(key="savings_tariff_source", value="BILL_TARIFF"),
    )
    panel = _panel(
        monkeypatch,
        (partial, _snapshot("2026-08", "250.00", "0.4.0")),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )
    assert panel.calculation_versions == ("0.4.0",)
    assert panel.pre_injection_fix is False
    assert panel.bill_tariff_floor is False
    assert panel.includes_pre_correction_cycles is False


def test_real_series_is_deflated_from_today(monkeypatch) -> None:
    panel = _panel(
        monkeypatch,
        (_snapshot("2026-08", "250.00", "0.4.0"),),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )
    assert panel.projection is not None and panel.premises is not None
    # TODAY = 2026-10-19, ligação em 2025-09: 13 meses. No ano 1 (mês 12) o real
    # (k − 13 < 0) o real fica acima do nominal: ainda não passou a inflação até hoje.
    year1 = panel.projection.patrimony[1]
    year2 = panel.projection.patrimony[2]
    inflation = Decimal("1") + panel.premises.ipca_per_year
    exp1 = year1.cdi_path_brl / inflation ** (Decimal(-1) / 12)
    exp2 = year2.cdi_path_brl / inflation ** (Decimal(11) / 12)
    assert abs(year1.cdi_path_real_brl - exp1) < Decimal("0.02")
    assert abs(year2.cdi_path_real_brl - exp2) < Decimal("0.02")


def test_rebilled_month_uses_only_the_winning_cycle(monkeypatch) -> None:
    """INT-AUD-2026-12 F-01: num refaturamento só o ciclo vencedor conta, inclusive
    para versões e piso; refeita sem economia deixa o mês sem economia."""
    loser = _snapshot("2026-10", "100.00", "0.3.0")
    loser.report.metrics = loser.report.metrics + (
        SimpleNamespace(key="savings_tariff_source", value="BILL_TARIFF"),
    )
    winner = _snapshot("2026-10", "120.00", "0.4.0")
    winner.report.metrics = winner.report.metrics + (
        SimpleNamespace(key="savings_tariff_source", value="DISTRIBUTOR_FULL_TARIFF"),
    )
    other = _snapshot("2026-11", "130.00", "0.4.0")
    other.report.metrics = other.report.metrics + (
        SimpleNamespace(key="savings_tariff_source", value="DISTRIBUTOR_FULL_TARIFF"),
    )

    panel = _panel(
        monkeypatch,
        (loser, winner, other),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )

    assert panel.cycles_counted == 2
    assert panel.calculation_versions == ("0.4.0",)
    assert panel.includes_pre_correction_cycles is False

    empty_winner = _snapshot("2026-10", "", "0.4.0")
    panel = _panel(
        monkeypatch,
        (loser, empty_winner, other),
        investment_amount_brl=Decimal("11200.00"),
        commissioned_on=date(2025, 9, 1),
    )

    assert panel.cycles_counted == 1
    assert panel.includes_pre_correction_cycles is False



def test_without_today_the_panel_uses_the_plant_local_day(monkeypatch) -> None:
    """F-03: sem `today`, o painel usa a data no fuso da usina, não a do processo."""
    factory, engine = asyncio.run(_factory())
    asyncio.run(_seed(factory, timezone="America/Manaus"))
    _FakeSnapshots.items = ()
    monkeypatch.setattr(investor_service, "MonthlyReportSnapshotRepository", _FakeSnapshots)
    seen: list[str | None] = []

    def fake_local_today(timezone, **_):
        seen.append(timezone)
        return TODAY

    monkeypatch.setattr(investor_service, "plant_local_today", fake_local_today)

    async def run():
        async with factory() as session:
            return await get_investor_panel(session, plant_id=PLANT, bcb_client=None)

    asyncio.run(run())
    asyncio.run(engine.dispose())

    assert seen == ["America/Manaus"]


def test_routes_do_not_take_today_from_the_process_clock() -> None:
    """E-10/F-03: as rotas de investidor, ampliação e proposta não usam `date.today()`."""
    import inspect

    import mplacas.plants.router as plants_router

    assert "date.today()" not in inspect.getsource(intelligence_router)
    assert "date.today()" not in inspect.getsource(plants_router)


class _FakeBills2029:
    def __init__(self, session, plant_scope=None) -> None:
        pass

    async def latest(self, *, plant_id):
        bill = SimpleNamespace(
            reference_month="2029-02",
            compensated_kwh=Decimal("221"),
            wire_b_tariff_brl_kwh=Decimal("0.30"),
        )
        return SimpleNamespace(bill=bill)


@pytest.mark.parametrize(
    ("commissioned_on", "blocked"),
    [(date(2023, 6, 1), True), (date(2022, 6, 1), False)],
)
def test_gd_ii_bill_after_the_transition_is_blocked_like_the_expansion(
    monkeypatch, commissioned_on, blocked
) -> None:
    """F-08: GD II com fatura de 2029+ não projeta (Fio B do art. 17 sem regra)."""
    factory, engine = asyncio.run(_factory())
    asyncio.run(
        _seed(factory, investment_amount_brl=Decimal("20000.00"), commissioned_on=commissioned_on)
    )
    _FakeSnapshots.items = (_snapshot("2026-08", "250.00"), _snapshot("2026-09", "264.00"))
    monkeypatch.setattr(investor_service, "MonthlyReportSnapshotRepository", _FakeSnapshots)
    monkeypatch.setattr(investor_service, "ConfirmedBillReadRepository", _FakeBills2029)

    async def run():
        async with factory() as session:
            return await get_investor_panel(session, plant_id=PLANT, today=TODAY, bcb_client=None)

    panel = asyncio.run(run())
    asyncio.run(engine.dispose())

    if blocked:
        assert panel.unavailable_reason is InvestorUnavailableReason.TRANSITION_ENDED
        assert panel.projection is None
    else:
        # GD I fica fora da transição do Fio B: a fatura de 2029 não bloqueia.
        assert panel.unavailable_reason is None
        assert panel.projection is not None
