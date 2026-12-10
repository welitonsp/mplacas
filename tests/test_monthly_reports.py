from __future__ import annotations

import csv
import io
import tomllib
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from mplacas import __version__
from mplacas.core.authorization import UNRESTRICTED_PLANT_SCOPE
from mplacas.core.config import get_settings
from mplacas.main import app
from mplacas.reports.service import (
    MonthlyEnergyReport,
    MonthlyReportTrend,
    ReportDiagnostic,
    ReportMetric,
    ReportTrendMetric,
    build_latest_monthly_report,
    monthly_report_to_csv,
)
from mplacas.reports.snapshot import MonthlyReportSnapshot
import mplacas.reports.router as reports_router
import mplacas.reports.projection as reports_projection


class FakeSession:
    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None


def _dashboard(plant_id: uuid.UUID) -> SimpleNamespace:
    def metric_trend(absolute: str, percent: str | None, direction: str) -> SimpleNamespace:
        return SimpleNamespace(
            absolute_delta=Decimal(absolute),
            percent_delta=Decimal(percent) if percent is not None else None,
            direction=SimpleNamespace(value=direction),
        )

    return SimpleNamespace(
        plant_id=plant_id,
        status=SimpleNamespace(value="HEALTHY"),
        headline="Ciclo sintético dentro dos parâmetros avaliados.",
        priority_actions=("Manter o acompanhamento periódico.",),
        current_cycle=SimpleNamespace(
            bill_id=uuid.UUID("00000000-0000-0000-0000-000000000133"),
            reference_month="2026-06",
            quality=SimpleNamespace(
                missing_days=0,
                provisional_days=1,
                incomplete_days=0,
                unavailable_days=0,
                estimated_days=0,
                meter_floor_kwh=Decimal("0"),
                partial_device_days=0,
            ),
            intelligence=SimpleNamespace(
                reconciliation=SimpleNamespace(
                    cycle_production_kwh=Decimal("100.000"),
                    imported_kwh=Decimal("20.000"),
                    injected_kwh=Decimal("40.000"),
                    estimated_self_consumption_kwh=Decimal("60.000"),
                    estimated_total_consumption_kwh=Decimal("80.000"),
                    self_consumption_rate_percent=Decimal("60.0"),
                    self_sufficiency_rate_percent=Decimal("75.0"),
                ),
                grid_dependency_rate_percent=Decimal("25.0"),
                exported_generation_rate_percent=Decimal("40.0"),
                credit_coverage_rate_percent=Decimal("80.0"),
                bill_energy_component_brl=Decimal("45.20"),
                estimated_savings_brl=Decimal("18.75"),
                savings_unavailable_reason=None,
                savings_tariff_brl_kwh=Decimal("1.145750"),
                savings_tariff_source="DISTRIBUTOR_FULL_TARIFF",
                flag_tariff_brl_kwh=None,
                non_energy_credits_brl=None,
                tariff_class=None,
                tariff_class_presumed=False,
                health_score=97,
                energy_balance_consistent=True,
                technical_health_score=None,
                data_quality_score=97,
                diagnostics=(
                    SimpleNamespace(
                        code="PROVISIONAL_DAILY_DATA",
                        severity=SimpleNamespace(value="WARNING"),
                        message="O ciclo possui 1 dia provisório.",
                        recommended_action="Aguardar a consolidação D+1.",
                    ),
                ),
            ),
        ),
        trend=SimpleNamespace(
            comparison=SimpleNamespace(
                current_reference_month="2026-06",
                previous_reference_month="2026-05",
                production=metric_trend("10.000", "11.1", "UP"),
                total_consumption=metric_trend("2.000", "2.6", "UP"),
                imported_energy=metric_trend("-3.000", "-13.0", "DOWN"),
                self_sufficiency_delta_points=Decimal("5.0"),
                health_score_delta=3,
            ),
            diagnostics=(
                SimpleNamespace(
                    code="PRODUCTION_TREND_UP",
                    severity="INFO",
                    message="A produção aumentou.",
                    recommended_action="Manter o acompanhamento.",
                ),
            ),
        ),
    )


def _report(plant_id: uuid.UUID) -> MonthlyEnergyReport:
    return MonthlyEnergyReport(
        schema_version="1.0",
        calculation_version="0.2.0",
        plant_id=plant_id,
        bill_id=uuid.UUID("00000000-0000-0000-0000-000000000133"),
        reference_month="2026-06",
        status="HEALTHY",
        headline="Ciclo sintético dentro dos parâmetros avaliados.",
        metrics=(
            ReportMetric(
                key="cycle_production_kwh",
                label="Produção do ciclo",
                value="100.000",
                unit="kWh",
                nature="MEASURED_AGGREGATE",
                source="DAILY_ENERGY_AGGREGATE",
            ),
        ),
        quality=(
            ReportMetric(
                key="missing_days",
                label="Dias ausentes",
                value="0",
                unit="days",
                nature="QUALITY_COUNT",
                source="MPLACAS_DETERMINISTIC_ENGINE",
            ),
        ),
        diagnostics=(
            ReportDiagnostic(
                code="CYCLE_WITHIN_EXPECTED_PARAMETERS",
                severity="INFO",
                message="O ciclo está dentro dos parâmetros avaliados.",
                recommended_action="Manter o acompanhamento periódico.",
            ),
        ),
        priority_actions=("Manter o acompanhamento periódico.",),
        trend=MonthlyReportTrend(
            current_reference_month="2026-06",
            previous_reference_month="2026-05",
            metrics=(
                ReportTrendMetric(
                    key="production",
                    label="Produção",
                    absolute_delta="10.000",
                    unit="kWh",
                    percent_delta="11.1",
                    direction="UP",
                ),
            ),
            diagnostics=(),
        ),
    )


def _snapshot(report: MonthlyEnergyReport) -> MonthlyReportSnapshot:
    return MonthlyReportSnapshot(
        id=uuid.UUID("00000000-0000-0000-0000-000000000134"),
        report=report,
        payload_sha256="a" * 64,
        created_at=datetime(2026, 7, 19, tzinfo=UTC),
    )


def test_package_version_matches_pyproject() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    assert __version__ == pyproject["project"]["version"] == "0.5.0"


@pytest.mark.asyncio
async def test_monthly_report_projects_the_existing_deterministic_dashboard(monkeypatch) -> None:
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000033")
    dashboard = _dashboard(plant_id)
    received: dict[str, object] = {}

    async def fake_dashboard(session, **kwargs):
        received.update(kwargs)
        return dashboard

    monkeypatch.setattr(reports_projection, "build_executive_dashboard", fake_dashboard)
    report = await build_latest_monthly_report(
        object(),
        plant_id=plant_id,
        expected_production_kwh=Decimal("120"),
        stable_tolerance_percent=Decimal("3.0"),
    )

    assert received == {
        "plant_id": plant_id,
        "expected_production_kwh": Decimal("120"),
        "stable_tolerance_percent": Decimal("3.0"),
        "plant_scope": UNRESTRICTED_PLANT_SCOPE,
    }
    assert report.calculation_version == "0.5.0"
    assert report.reference_month == "2026-06"
    assert report.metrics[0].nature == "PROVISIONAL_OR_ESTIMATED_AGGREGATE"
    metrics = {item.key: item for item in report.metrics}
    assert metrics["energy_integrity_model_version"].value == "INT_002_V1"
    assert metrics["energy_balance_consistent"].value == "true"
    assert metrics["technical_health_score"].value == ""
    assert metrics["data_quality_score"].value == "97"
    assert report.metrics[0].source == "DAILY_ENERGY_AGGREGATE"
    assert any(item.key == "health_score" for item in report.metrics)
    assert report.trend is not None
    assert report.trend.metrics[0].direction == "UP"

    exported = monthly_report_to_csv(report)
    assert exported.startswith("\ufeff")
    rows = list(csv.DictReader(io.StringIO(exported.removeprefix("\ufeff"))))
    assert any(row["key"] == "calculation_version" for row in rows)
    assert any(row["key"] == "cycle_production_kwh" for row in rows)
    assert any(row["section"] == "diagnostic" for row in rows)
    assert "password" not in exported.casefold()
    assert "token" not in exported.casefold()


def test_monthly_report_endpoints_are_protected_and_export_csv(monkeypatch, tmp_path) -> None:
    """Read access is now granted exclusively by a persisted READ credential
    (there is no more static ``MPLACAS_OPERATIONS_READ_API_KEY``), so this
    test seeds one, restricted to ``plant_id``, in a real sqlite database."""
    import asyncio

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from mplacas.core.security import OperationsRole
    from mplacas.credentials.service import CredentialService
    from mplacas.db.base import Base
    from mplacas.db.models import Plant
    from mplacas.organizations.db_models import OrganizationRecord

    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000033")
    monkeypatch.setenv("MPLACAS_OPERATIONS_API_KEY", "synthetic-admin-key")
    monkeypatch.setenv(
        "MPLACAS_DATABASE_URL",
        f"sqlite+aiosqlite:///{tmp_path}/monthly-reports.db",
    )
    get_settings.cache_clear()

    import mplacas.db.session as db_session

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path}/monthly-reports.db",
        poolclass=NullPool,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _prepare() -> str:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            org = OrganizationRecord(name="Org Relatorio", slug="org-relatorio", active=True)
            session.add(org)
            await session.flush()
            session.add(Plant(id=plant_id, organization_id=org.id, name="Usina Relatorio"))
            await session.flush()
            _, secret = await CredentialService(session).create(
                name="cred-read-relatorio",
                role=OperationsRole.READ,
                organization_id=org.id,
                plant_ids=frozenset({plant_id}),
            )
            await session.commit()
            return secret

    secret = asyncio.run(_prepare())
    monkeypatch.setattr(db_session, "SessionFactory", factory)

    report = _report(plant_id)
    snapshot = _snapshot(report)

    async def fake_report(**kwargs):
        assert kwargs["plant_id"] == plant_id
        assert kwargs["principal"].plant_scope.allows(plant_id)
        assert kwargs["principal"].plant_scope.is_restricted
        return snapshot

    monkeypatch.setattr(reports_router, "_build_report", fake_report)
    monkeypatch.setattr(reports_router, "SessionFactory", lambda: FakeSession())
    client = TestClient(app)

    unauthorized = client.get(
        "/reports/monthly/latest",
        params={"plant_id": str(plant_id)},
    )
    assert unauthorized.status_code == 401

    response = client.get(
        "/reports/monthly/latest",
        headers={"X-API-Key": secret},
        params={"plant_id": str(plant_id)},
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["etag"] == f'"{snapshot.payload_sha256}"'
    assert response.headers["x-mplacas-report-snapshot"] == str(snapshot.id)
    payload = response.json()
    assert payload["calculation_version"] == "0.2.0"
    assert payload["metrics"][0]["source"] == "DAILY_ENERGY_AGGREGATE"

    csv_response = client.get(
        "/reports/monthly/latest.csv",
        headers={"X-API-Key": secret},
        params={"plant_id": str(plant_id)},
    )
    assert csv_response.status_code == 200
    assert csv_response.headers["cache-control"] == "no-store"
    assert csv_response.headers["x-content-type-options"] == "nosniff"
    assert csv_response.headers["etag"] == f'"{snapshot.payload_sha256}"'
    assert "mplacas-monthly-2026-06" in csv_response.headers["content-disposition"]
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
    assert "cycle_production_kwh" in csv_response.text

    get_settings.cache_clear()
    asyncio.run(engine.dispose())
