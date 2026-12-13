from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import mplacas.collection.job as job_module
from mplacas.cloud_jobs import CommandResult, main, run_migrations
from mplacas.core.config import get_settings
from mplacas.db import models as _db_models  # noqa: F401  (registra tabela plants)
from mplacas.db.base import Base
from mplacas.db.models import Plant
from mplacas.organizations.db_models import DEFAULT_ORGANIZATION_ID, OrganizationRecord
from mplacas.orchestration.db_models import PipelineExecutionStatus
from mplacas.providers.base import (
    DailyEnergy,
    DeviceOverview,
    ProviderUnavailableError,
    SolarDevice,
    SolarProvider,
)
import mplacas.cloud_jobs as cloud_jobs

_TEST_ENGINES = []
_REAL_LIST_CONNECTED = cloud_jobs._list_connected_client_plants


@pytest.fixture(autouse=True)
def _no_connected_client_plants(monkeypatch):
    async def none() -> list:
        return []

    monkeypatch.setattr(cloud_jobs, "_list_connected_client_plants", none)


@pytest.fixture(autouse=True)
def _dispose_test_engines():
    yield
    while _TEST_ENGINES:
        cloud_jobs.asyncio.run(_TEST_ENGINES.pop().dispose())


class FakeSession:
    committed = False
    rolled_back = False

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True


def test_migrate_job_returns_zero(monkeypatch) -> None:
    monkeypatch.setenv("MPLACAS_DATABASE_URL", "sqlite+aiosqlite:///./synthetic.db")
    get_settings.cache_clear()


def test_smoke_job_executes_read_only_database_probe(monkeypatch) -> None:
    statements: list[str] = []

    class SmokeSession(FakeSession):
        async def execute(self, statement) -> None:
            statements.append(str(statement))

    monkeypatch.setattr(cloud_jobs, "SessionFactory", SmokeSession)

    cloud_jobs.asyncio.run(cloud_jobs.run_smoke_check())

    assert statements == ["SELECT 1"]
    assert SmokeSession.committed is False
    calls: list[list[str]] = []

    def runner(args, env):
        calls.append(args)
        return CommandResult(returncode=0, stdout="", stderr="")

    assert run_migrations(runner=runner) == 0
    assert calls[0][-2:] == ["upgrade", "head"]
    get_settings.cache_clear()


def test_operational_smoke_rejects_missing_configuration(monkeypatch) -> None:
    settings = SimpleNamespace(
        provider_secret_keys=None,
        telegram_bot_token=None,
        telegram_alert_chat_id=None,
        cloud_job_plant_name=None,
        cloud_job_expected_daily_production_kwh=None,
        cloud_job_expected_cycle_production_kwh=None,
    )
    monkeypatch.setattr(cloud_jobs, "get_settings", lambda: settings)

    with pytest.raises(RuntimeError, match="MPLACAS_PROVIDER_SECRET_KEYS") as exc_info:
        cloud_jobs._validate_operational_settings()

    message = str(exc_info.value)
    assert "MPLACAS_TELEGRAM_BOT_TOKEN" in message
    assert "MPLACAS_CLOUD_JOB_PLANT_NAME" in message


def test_operational_smoke_accepts_complete_configuration(monkeypatch) -> None:
    settings = SimpleNamespace(
        provider_secret_keys=SecretStr("1:chave"),
        telegram_bot_token=SecretStr("token"),
        telegram_alert_chat_id="123456",
        cloud_job_plant_name="Usina",
        cloud_job_expected_daily_production_kwh=Decimal("10"),
        cloud_job_expected_cycle_production_kwh=Decimal("5"),
    )
    monkeypatch.setattr(cloud_jobs, "get_settings", lambda: settings)

    cloud_jobs._validate_operational_settings()


def test_migrate_cli_returns_nonzero_on_failure(monkeypatch, capsys) -> None:
    monkeypatch.setenv("MPLACAS_DATABASE_URL", "postgresql://user:secret@db/mplacas")
    get_settings.cache_clear()

    def failing_runner(args, env):
        return CommandResult(
            returncode=1,
            stdout="",
            stderr="failed postgresql://user:secret@db/mplacas",
        )

    monkeypatch.setattr(cloud_jobs, "_run_command", failing_runner)

    assert main(["migrate"]) == 1
    captured = capsys.readouterr()
    assert "secret" not in captured.err
    assert "postgresql://" not in captured.err
    get_settings.cache_clear()


def _fake_expected_production_resolver(by_plant: dict[uuid.UUID, Decimal | None]):
    """Build a ``resolve_expected_daily_production`` double keyed by plant.

    ``None`` for a plant means "unavailable" (the plant is skipped).
    """

    async def _resolve(_session, *, plant_id, today=None):
        value = by_plant[plant_id]
        if value is None:
            return SimpleNamespace(
                expected=None,
                unavailable_reason="NO_PERFORMANCE_HISTORY",
                reference_complete_on=None,
            )
        return SimpleNamespace(
            expected=SimpleNamespace(expected_daily_production_kwh=value),
            unavailable_reason=None,
            reference_complete_on=None,
        )

    return _resolve


def _set_daily_pipeline_env(monkeypatch) -> None:
    monkeypatch.setenv("MPLACAS_TELEGRAM_BOT_TOKEN", "synthetic-token")
    monkeypatch.setenv("MPLACAS_TELEGRAM_ALERT_CHAT_ID", "synthetic-chat")
    get_settings.cache_clear()


def test_daily_pipeline_uses_yesterday_in_configured_timezone(monkeypatch) -> None:
    """Single-plant organization: unchanged behaviour (regression)."""
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000031")
    _set_daily_pipeline_env(monkeypatch)
    session = FakeSession()
    captured: dict[str, object] = {}

    async def fake_runtime(*args, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace()

    async def fake_list_plants(_organization_id):
        return [(plant_id, "Usina Caldas")]

    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: session)
    monkeypatch.setattr(cloud_jobs, "run_ledger_backed_daily_pipeline", fake_runtime)
    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(
        cloud_jobs,
        "resolve_expected_daily_production",
        _fake_expected_production_resolver({plant_id: Decimal("12.5")}),
    )

    now = datetime.fromisoformat("2026-07-13T00:30:00-03:00")
    cloud_jobs.asyncio.run(cloud_jobs.run_daily_pipeline(target_date=None, now=now))

    assert captured["plant_id"] == plant_id
    assert captured["target_date"].isoformat() == "2026-07-12"
    assert captured["expected_daily_production_kwh"] == Decimal("12.5")
    assert captured["outbox_max_attempts"] == 10
    assert session.committed is True
    get_settings.cache_clear()


def test_daily_pipeline_commits_failed_ledger_state(monkeypatch) -> None:
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000035")
    _set_daily_pipeline_env(monkeypatch)
    session = FakeSession()

    async def failing_runtime(*args, **kwargs):
        raise RuntimeError("pipeline failed after ledger update")

    async def fake_list_plants(_organization_id):
        return [(plant_id, "Usina Caldas")]

    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: session)
    monkeypatch.setattr(cloud_jobs, "run_ledger_backed_daily_pipeline", failing_runtime)
    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(
        cloud_jobs,
        "resolve_expected_daily_production",
        _fake_expected_production_resolver({plant_id: Decimal("12.5")}),
    )

    with pytest.raises(RuntimeError, match="pipeline failed"):
        cloud_jobs.asyncio.run(
            cloud_jobs.run_daily_pipeline(
                target_date="2026-07-15",
                now=datetime.fromisoformat("2026-07-16T00:30:00-03:00"),
            )
        )

    assert session.committed is True
    assert session.rolled_back is False
    get_settings.cache_clear()


def test_daily_pipeline_requires_plants_in_organization(monkeypatch) -> None:
    _set_daily_pipeline_env(monkeypatch)

    async def fake_list_plants(_organization_id):
        return []

    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)

    with pytest.raises(RuntimeError, match="no plants found"):
        cloud_jobs.asyncio.run(
            cloud_jobs.run_daily_pipeline(
                target_date="2026-07-15",
                now=datetime.fromisoformat("2026-07-16T00:30:00-03:00"),
            )
        )
    get_settings.cache_clear()


def test_daily_pipeline_runs_all_plants_and_survives_one_failure(monkeypatch) -> None:
    """ADR-069 § E9: 2-plant org, one fails, the other still runs; non-zero exit."""
    plant_a = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
    plant_b = uuid.UUID("00000000-0000-0000-0000-0000000000b2")
    _set_daily_pipeline_env(monkeypatch)

    calls: list[dict[str, object]] = []

    async def fake_runtime(*args, **kwargs):
        calls.append(kwargs)
        if kwargs["plant_id"] == plant_a:
            raise RuntimeError("provider unavailable for plant A")
        return SimpleNamespace()

    async def fake_list_plants(_organization_id):
        return [(plant_a, "Usina A"), (plant_b, "Usina B")]

    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())
    monkeypatch.setattr(cloud_jobs, "run_ledger_backed_daily_pipeline", fake_runtime)
    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(
        cloud_jobs,
        "resolve_expected_daily_production",
        # Distinct values per plant: proves there is no single env-derived
        # value shared across plants.
        _fake_expected_production_resolver({plant_a: Decimal("10.0"), plant_b: Decimal("25.0")}),
    )

    with pytest.raises(RuntimeError, match=str(plant_a)):
        cloud_jobs.asyncio.run(
            cloud_jobs.run_daily_pipeline(
                target_date="2026-07-15",
                now=datetime.fromisoformat("2026-07-16T00:30:00-03:00"),
            )
        )

    # Both plants were attempted, in deterministic order, each with its own
    # resolved expectation -- the failure of plant A did not skip plant B.
    assert len(calls) == 2
    assert calls[0]["plant_id"] == plant_a
    assert calls[0]["expected_daily_production_kwh"] == Decimal("10.0")
    assert calls[1]["plant_id"] == plant_b
    assert calls[1]["expected_daily_production_kwh"] == Decimal("25.0")
    get_settings.cache_clear()


def test_daily_pipeline_runs_plant_without_derivable_expectation_but_skips_alerts(
    monkeypatch,
) -> None:
    """ADR-069 § E9 correction.

    A plant with no derivable expectation (e.g. no seasonal baseline yet)
    must NOT be skipped entirely -- that would create a permanent deadlock:
    no baseline -> no expectation -> plant skipped -> performance/baseline
    step never runs -> no baseline forever. The plant must still go through
    ``run_ledger_backed_daily_pipeline`` (which runs climate/POA,
    performance and seasonal baseline); only alert dispatch is expected to
    be suppressed downstream (inside the pipeline runtime itself) via
    ``expected_daily_production_kwh=None``.
    """
    plant_a = uuid.UUID("00000000-0000-0000-0000-0000000000c3")
    plant_b = uuid.UUID("00000000-0000-0000-0000-0000000000d4")
    _set_daily_pipeline_env(monkeypatch)

    calls: list[dict[str, object]] = []

    async def fake_runtime(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace()

    async def fake_list_plants(_organization_id):
        return [(plant_a, "Usina Sem Historico"), (plant_b, "Usina Com Historico")]

    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())
    monkeypatch.setattr(cloud_jobs, "run_ledger_backed_daily_pipeline", fake_runtime)
    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(
        cloud_jobs,
        "resolve_expected_daily_production",
        _fake_expected_production_resolver({plant_a: None, plant_b: Decimal("9.0")}),
    )

    # No derivable expectation is not a failure: no exception, and both
    # plants are attempted -- the pipeline still runs for plant A.
    cloud_jobs.asyncio.run(
        cloud_jobs.run_daily_pipeline(
            target_date="2026-07-15",
            now=datetime.fromisoformat("2026-07-16T00:30:00-03:00"),
        )
    )

    assert len(calls) == 2
    assert calls[0]["plant_id"] == plant_a
    assert calls[0]["expected_daily_production_kwh"] is None
    assert calls[1]["plant_id"] == plant_b
    assert calls[1]["expected_daily_production_kwh"] == Decimal("9.0")
    get_settings.cache_clear()


def test_daily_pipeline_runs_connected_client_plant_without_alerts(monkeypatch) -> None:
    """ADR-093: usina de cliente com conexão ativa entra na análise diária,
    mas sem expectativa — o alerta (chat do dono) não recebe dado de cliente."""
    owner_plant = uuid.UUID("00000000-0000-0000-0000-0000000000e5")
    client_plant = uuid.UUID("00000000-0000-0000-0000-0000000000f6")
    _set_daily_pipeline_env(monkeypatch)
    calls: list[dict[str, object]] = []

    async def fake_runtime(*args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace()

    async def fake_list_plants(_organization_id):
        return [(owner_plant, "Usina Dono")]

    async def fake_connected():
        # a do dono também tem conexão: não pode rodar duas vezes
        return [(client_plant, "Usina Cliente"), (owner_plant, "Usina Dono")]

    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())
    monkeypatch.setattr(cloud_jobs, "run_ledger_backed_daily_pipeline", fake_runtime)
    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(cloud_jobs, "_list_connected_client_plants", fake_connected)
    monkeypatch.setattr(
        cloud_jobs,
        "resolve_expected_daily_production",
        _fake_expected_production_resolver(
            {owner_plant: Decimal("12.0"), client_plant: Decimal("30.0")}
        ),
    )

    cloud_jobs.asyncio.run(
        cloud_jobs.run_daily_pipeline(
            target_date="2026-07-15",
            now=datetime.fromisoformat("2026-07-16T00:30:00-03:00"),
        )
    )

    assert [c["plant_id"] for c in calls] == [owner_plant, client_plant]
    assert calls[0]["expected_daily_production_kwh"] == Decimal("12.0")
    assert calls[1]["expected_daily_production_kwh"] is None
    get_settings.cache_clear()


def test_operational_watchdog_covers_connected_client_plant(monkeypatch) -> None:
    owner_plant = uuid.uuid4()
    client_plant = uuid.uuid4()
    now = datetime(2026, 8, 2, 12, tzinfo=UTC)
    seen: list[uuid.UUID] = []

    async def fake_list_plants(_organization_id):
        return [(owner_plant, "Usina Dono")]

    async def fake_connected():
        return [(client_plant, "Usina Cliente")]

    async def fake_latest(*args, **kwargs):
        seen.append(kwargs.get("plant_id", args[-1] if args else None))
        return SimpleNamespace(
            execution_id=uuid.uuid4(),
            status=PipelineExecutionStatus.SUCCEEDED,
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(hours=1),
        )

    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(cloud_jobs, "_list_connected_client_plants", fake_connected)
    monkeypatch.setattr(cloud_jobs, "get_latest_pipeline_execution", fake_latest)
    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())

    cloud_jobs.asyncio.run(cloud_jobs.run_operational_watchdog(now=now))
    assert len(seen) == 2
    get_settings.cache_clear()


def test_operational_watchdog_waits_for_client_plant_first_run(monkeypatch) -> None:
    """ADR-093: usina de cliente sem histórico ainda não é falha; a do dono é."""
    owner_plant = uuid.uuid4()
    client_plant = uuid.uuid4()
    now = datetime(2026, 8, 2, 12, tzinfo=UTC)
    fresh = SimpleNamespace(
        execution_id=uuid.uuid4(),
        status=PipelineExecutionStatus.SUCCEEDED,
        started_at=now - timedelta(hours=2),
        finished_at=now - timedelta(hours=1),
    )

    async def fake_list_plants(_organization_id):
        return [(owner_plant, "Usina Dono")]

    async def fake_connected():
        return [(client_plant, "Usina Cliente")]

    history = {owner_plant: fresh, client_plant: None}

    async def fake_latest(_session, *, plant_id):
        return history[plant_id]

    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(cloud_jobs, "_list_connected_client_plants", fake_connected)
    monkeypatch.setattr(cloud_jobs, "get_latest_pipeline_execution", fake_latest)
    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())

    cloud_jobs.asyncio.run(cloud_jobs.run_operational_watchdog(now=now))

    history[owner_plant] = None
    with pytest.raises(RuntimeError, match=str(owner_plant)):
        cloud_jobs.asyncio.run(cloud_jobs.run_operational_watchdog(now=now))
    get_settings.cache_clear()


def test_daily_pipeline_client_plant_failure_does_not_stop_owner(monkeypatch) -> None:
    owner_plant = uuid.uuid4()
    client_plant = uuid.uuid4()
    _set_daily_pipeline_env(monkeypatch)
    calls: list[uuid.UUID] = []

    async def fake_runtime(*args, **kwargs):
        calls.append(kwargs["plant_id"])
        if kwargs["plant_id"] == client_plant:
            raise RuntimeError("provider down")
        return SimpleNamespace()

    async def fake_list_plants(_organization_id):
        return [(owner_plant, "Usina Dono")]

    async def fake_connected():
        return [(client_plant, "Usina Cliente")]

    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())
    monkeypatch.setattr(cloud_jobs, "run_ledger_backed_daily_pipeline", fake_runtime)
    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(cloud_jobs, "_list_connected_client_plants", fake_connected)
    monkeypatch.setattr(
        cloud_jobs,
        "resolve_expected_daily_production",
        _fake_expected_production_resolver({owner_plant: Decimal("5"), client_plant: None}),
    )

    with pytest.raises(RuntimeError, match=str(client_plant)):
        cloud_jobs.asyncio.run(
            cloud_jobs.run_daily_pipeline(
                target_date="2026-07-15",
                now=datetime.fromisoformat("2026-07-16T00:30:00-03:00"),
            )
        )
    assert calls == [owner_plant, client_plant]
    get_settings.cache_clear()


def test_daily_pipeline_help() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["daily-pipeline", "--help"])
    assert exc.value.code == 0


def test_operational_watchdog_accepts_fresh_success(monkeypatch) -> None:
    """Single-plant organization: unchanged behaviour (regression)."""
    plant_id = uuid.uuid4()
    now = datetime(2026, 8, 2, 12, tzinfo=UTC)

    async def fake_list_plants(_organization_id):
        return [(plant_id, "Usina Watchdog")]

    async def fake_latest(*args, **kwargs):
        return SimpleNamespace(
            execution_id=uuid.uuid4(),
            status=PipelineExecutionStatus.SUCCEEDED,
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(hours=1),
        )

    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(cloud_jobs, "get_latest_pipeline_execution", fake_latest)
    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())

    cloud_jobs.asyncio.run(cloud_jobs.run_operational_watchdog(now=now))
    get_settings.cache_clear()


def test_operational_watchdog_requires_plants_in_organization(monkeypatch) -> None:
    async def fake_list_plants(_organization_id):
        return []

    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)

    with pytest.raises(RuntimeError, match="no plants found"):
        cloud_jobs.asyncio.run(
            cloud_jobs.run_operational_watchdog(now=datetime(2026, 8, 2, 12, tzinfo=UTC))
        )
    get_settings.cache_clear()


@pytest.mark.parametrize(
    "snapshot,error",
    [
        (None, "no execution history"),
        (
            SimpleNamespace(
                execution_id=uuid.uuid4(),
                status=PipelineExecutionStatus.FAILED,
                started_at=datetime(2026, 8, 2, 8, tzinfo=UTC),
                finished_at=datetime(2026, 8, 2, 9, tzinfo=UTC),
            ),
            "execution failed",
        ),
        (
            SimpleNamespace(
                execution_id=uuid.uuid4(),
                status=PipelineExecutionStatus.RUNNING,
                started_at=datetime(2026, 8, 2, 10, tzinfo=UTC),
                finished_at=None,
            ),
            "execution is stuck",
        ),
        (
            SimpleNamespace(
                execution_id=uuid.uuid4(),
                status=PipelineExecutionStatus.SUCCEEDED,
                started_at=datetime(2026, 8, 1, 7, tzinfo=UTC),
                finished_at=datetime(2026, 8, 1, 8, tzinfo=UTC),
            ),
            "delayed beyond 26 hours",
        ),
    ],
)
def test_operational_watchdog_fails_closed(monkeypatch, snapshot, error: str) -> None:
    plant_id = uuid.uuid4()

    async def fake_list_plants(_organization_id):
        return [(plant_id, "Usina Watchdog")]

    async def fake_latest(*args, **kwargs):
        return snapshot

    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(cloud_jobs, "get_latest_pipeline_execution", fake_latest)
    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())

    with pytest.raises(RuntimeError, match=error):
        cloud_jobs.asyncio.run(
            cloud_jobs.run_operational_watchdog(now=datetime(2026, 8, 2, 12, tzinfo=UTC))
        )
    get_settings.cache_clear()


def test_operational_watchdog_checks_all_plants_and_fails_non_zero(monkeypatch) -> None:
    """ADR-069 § E9: 2-plant org, one unhealthy plant does not skip the other."""
    plant_healthy = uuid.UUID("00000000-0000-0000-0000-0000000000e5")
    plant_unhealthy = uuid.UUID("00000000-0000-0000-0000-0000000000f6")
    now = datetime(2026, 8, 2, 12, tzinfo=UTC)

    async def fake_list_plants(_organization_id):
        return [(plant_healthy, "Usina Saudavel"), (plant_unhealthy, "Usina Doente")]

    checked: list[uuid.UUID] = []

    async def fake_latest(_session, *, plant_id):
        checked.append(plant_id)
        if plant_id == plant_unhealthy:
            return SimpleNamespace(
                execution_id=uuid.uuid4(),
                status=PipelineExecutionStatus.FAILED,
                started_at=now - timedelta(hours=2),
                finished_at=now - timedelta(hours=1),
            )
        return SimpleNamespace(
            execution_id=uuid.uuid4(),
            status=PipelineExecutionStatus.SUCCEEDED,
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(hours=1),
        )

    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(cloud_jobs, "get_latest_pipeline_execution", fake_latest)
    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())

    with pytest.raises(RuntimeError, match=str(plant_unhealthy)):
        cloud_jobs.asyncio.run(cloud_jobs.run_operational_watchdog(now=now))

    # Both plants were checked; the unhealthy one did not stop the loop.
    assert set(checked) == {plant_healthy, plant_unhealthy}
    get_settings.cache_clear()


def test_outbox_dispatch_uses_configured_retry_policy(monkeypatch) -> None:
    monkeypatch.setenv("MPLACAS_TELEGRAM_BOT_TOKEN", "synthetic-token")
    monkeypatch.setenv("MPLACAS_TELEGRAM_ALERT_CHAT_ID", "synthetic-chat")
    monkeypatch.setenv("MPLACAS_OUTBOX_DISPATCH_BATCH_SIZE", "25")
    monkeypatch.setenv("MPLACAS_OUTBOX_MAX_ATTEMPTS", "7")
    monkeypatch.setenv("MPLACAS_OUTBOX_STALE_LOCK_TIMEOUT_MINUTES", "9")
    get_settings.cache_clear()
    captured: dict[str, object] = {}

    async def fake_dispatch(*args, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(evaluated=2, sent=2, skipped=0, failed=0)

    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())
    monkeypatch.setattr(cloud_jobs, "dispatch_due_alert_outbox", fake_dispatch)

    summary = cloud_jobs.asyncio.run(cloud_jobs.run_outbox_dispatch())

    assert summary.sent == 2
    assert captured["limit"] == 25
    assert captured["max_attempts"] == 7
    assert captured["stale_after"].total_seconds() == 9 * 60
    assert captured["destination_ref"].startswith("telegram:")
    get_settings.cache_clear()


def test_outbox_dispatch_job_fails_when_delivery_is_rescheduled(monkeypatch) -> None:
    monkeypatch.setenv("MPLACAS_TELEGRAM_BOT_TOKEN", "synthetic-token")
    monkeypatch.setenv("MPLACAS_TELEGRAM_ALERT_CHAT_ID", "synthetic-chat")
    get_settings.cache_clear()

    async def fake_dispatch(*args, **kwargs):
        return SimpleNamespace(evaluated=1, sent=0, skipped=0, failed=1)

    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: FakeSession())
    monkeypatch.setattr(cloud_jobs, "dispatch_due_alert_outbox", fake_dispatch)

    with pytest.raises(RuntimeError, match="outbox deliveries failed"):
        cloud_jobs.asyncio.run(cloud_jobs.run_outbox_dispatch())
    get_settings.cache_clear()


class _FailingSolarProvider(SolarProvider):
    """Simula uma NEPViewer indisponível na primeira coleta de usina nova."""

    async def list_devices(self) -> list[SolarDevice]:
        raise ProviderUnavailableError("nepviewer down")

    async def get_overview(self, serial_number: str) -> DeviceOverview:
        raise NotImplementedError

    async def get_daily_energy(
        self,
        serial_number: str,
        start: date,
        end: date,
        *,
        expect_complete: bool = False,
    ) -> list[DailyEnergy]:
        return []


async def _sqlite_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    _TEST_ENGINES.append(engine)

    @event.listens_for(engine.sync_engine, "connect")
    def _set_fk_pragma(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add(
            OrganizationRecord(
                id=DEFAULT_ORGANIZATION_ID,
                name="Default",
                slug="default",
                active=True,
            )
        )
        await session.commit()
    return factory


def test_run_collection_without_connected_plants_fails_visibly(monkeypatch, caplog) -> None:
    """ADR-091, fase 7: sem conexão por usina não há conta global de reserva,
    e o job falha em vez de terminar verde sem coletar nada."""
    import logging

    monkeypatch.setenv("MPLACAS_CLOUD_JOB_PLANT_NAME", "Usina Nova")
    get_settings.cache_clear()

    factory = cloud_jobs.asyncio.run(_sqlite_factory())
    monkeypatch.setattr(cloud_jobs, "SessionFactory", factory)
    monkeypatch.setattr(job_module, "SessionFactory", factory)

    def fake_build(_provider, **_kwargs):
        raise AssertionError("no provider should be built without a connection")

    monkeypatch.setattr(job_module, "build_resilient_provider", fake_build)

    now = datetime.fromisoformat("2026-07-19T00:30:00-03:00")
    with (
        caplog.at_level(logging.WARNING),
        pytest.raises(RuntimeError, match="active provider account"),
    ):
        cloud_jobs.asyncio.run(cloud_jobs.run_collection(target_date="2026-07-18", now=now))

    assert "cloud_job_collection_no_active_accounts" in caplog.text

    async def _no_plant_created() -> None:
        async with factory() as session:
            assert (
                await session.execute(select(Plant).where(Plant.name == "Usina Nova"))
            ).scalar_one_or_none() is None

    cloud_jobs.asyncio.run(_no_plant_created())
    get_settings.cache_clear()


def test_list_organization_plants_orders_by_name_then_id(monkeypatch) -> None:
    """ADR-069 § E9: the fan-out plant listing used by daily-pipeline/watchdog."""
    factory = cloud_jobs.asyncio.run(_sqlite_factory())
    monkeypatch.setattr(cloud_jobs, "SessionFactory", factory)

    low_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    high_id = uuid.UUID("00000000-0000-0000-0000-000000000002")
    other_org_id = uuid.uuid4()

    async def _seed() -> None:
        async with factory() as session:
            session.add(
                OrganizationRecord(id=other_org_id, name="Other", slug="other-org", active=True)
            )
            await session.flush()
            session.add(Plant(id=high_id, organization_id=DEFAULT_ORGANIZATION_ID, name="Zulu"))
            session.add(Plant(id=low_id, organization_id=DEFAULT_ORGANIZATION_ID, name="Alpha"))
            session.add(
                Plant(id=uuid.uuid4(), organization_id=other_org_id, name="Not In Default Org")
            )
            await session.commit()

    cloud_jobs.asyncio.run(_seed())

    plants = cloud_jobs.asyncio.run(cloud_jobs._list_organization_plants(DEFAULT_ORGANIZATION_ID))

    assert plants == [(low_id, "Alpha"), (high_id, "Zulu")]


def test_list_connected_client_plants_only_active_outside_default(monkeypatch) -> None:
    """ADR-093: entra a usina de cliente com conexão ativa — sem conexão,
    conexão desativada ou usina do dono ficam de fora."""
    from mplacas.providers.db_models import ProviderAccountRecord

    factory = cloud_jobs.asyncio.run(_sqlite_factory())
    monkeypatch.setattr(cloud_jobs, "SessionFactory", factory)
    client_org = uuid.uuid4()
    connected = uuid.uuid4()
    disconnected = uuid.uuid4()
    no_account = uuid.uuid4()
    owner = uuid.uuid4()

    def _account(plant_id: uuid.UUID, active: bool) -> ProviderAccountRecord:
        return ProviderAccountRecord(
            plant_id=plant_id,
            provider="GROWATT",
            login_hint="c***",
            account_fingerprint=uuid.uuid4().hex if active else None,
            ciphertext=b"x" if active else None,
            key_version=1 if active else None,
            active=active,
        )

    async def _seed() -> None:
        async with factory() as session:
            session.add(OrganizationRecord(id=client_org, name="Cli", slug="cli", active=True))
            await session.flush()
            session.add_all(
                [
                    Plant(id=connected, organization_id=client_org, name="Ligada"),
                    Plant(id=disconnected, organization_id=client_org, name="Desligada"),
                    Plant(id=no_account, organization_id=client_org, name="Sem Conta"),
                    Plant(id=owner, organization_id=DEFAULT_ORGANIZATION_ID, name="Dono"),
                ]
            )
            await session.flush()
            session.add_all(
                [_account(connected, True), _account(disconnected, False), _account(owner, True)]
            )
            await session.commit()

    cloud_jobs.asyncio.run(_seed())

    assert cloud_jobs.asyncio.run(_REAL_LIST_CONNECTED()) == [(connected, "Ligada")]


def test_daily_pipeline_cli_exits_non_zero_on_partial_failure(monkeypatch) -> None:
    """O agendador precisa de saída diferente de zero para alertar."""

    async def failing_run(**_kwargs):
        raise RuntimeError("daily pipeline failed for plant(s): Usina B (...)")

    monkeypatch.setattr(cloud_jobs, "run_daily_pipeline", failing_run)

    assert main(["daily-pipeline"]) == 1


def _patch_daily_pipeline_plant(monkeypatch, plant_id) -> FakeSession:
    session = FakeSession()

    async def fake_runtime(*args, **kwargs):
        return SimpleNamespace()

    async def fake_list_plants(_organization_id):
        return [(plant_id, "Usina Caldas")]

    monkeypatch.setattr(cloud_jobs, "SessionFactory", lambda: session)
    monkeypatch.setattr(cloud_jobs, "run_ledger_backed_daily_pipeline", fake_runtime)
    monkeypatch.setattr(cloud_jobs, "_list_organization_plants", fake_list_plants)
    monkeypatch.setattr(
        cloud_jobs,
        "resolve_expected_daily_production",
        _fake_expected_production_resolver({plant_id: Decimal("12.5")}),
    )
    return session


def test_daily_pipeline_records_next_bill_forecast_for_today(monkeypatch) -> None:
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000041")
    _set_daily_pipeline_env(monkeypatch)
    _patch_daily_pipeline_plant(monkeypatch, plant_id)
    calls: list[dict[str, object]] = []

    async def fake_record(session, **kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(cloud_jobs, "_record_next_bill_forecast", fake_record)
    cloud_jobs.asyncio.run(
        cloud_jobs.run_daily_pipeline(
            target_date=None, now=datetime.fromisoformat("2026-07-13T00:30:00-03:00")
        )
    )

    # Análise de ontem; previsão com a data de hoje.
    assert calls == [{"plant_id": plant_id, "today": date(2026, 7, 13)}]
    get_settings.cache_clear()


def test_daily_pipeline_skips_forecast_when_reprocessing_a_date(monkeypatch) -> None:
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000042")
    _set_daily_pipeline_env(monkeypatch)
    _patch_daily_pipeline_plant(monkeypatch, plant_id)
    calls: list[object] = []

    async def fake_record(session, **kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(cloud_jobs, "_record_next_bill_forecast", fake_record)
    cloud_jobs.asyncio.run(
        cloud_jobs.run_daily_pipeline(
            target_date="2026-07-10", now=datetime.fromisoformat("2026-07-13T00:30:00-03:00")
        )
    )

    assert calls == []
    get_settings.cache_clear()


def test_daily_pipeline_forecast_failure_does_not_fail_job(monkeypatch, caplog) -> None:
    plant_id = uuid.UUID("00000000-0000-0000-0000-000000000043")
    _set_daily_pipeline_env(monkeypatch)
    session = _patch_daily_pipeline_plant(monkeypatch, plant_id)

    async def broken_record(session, **kwargs):
        raise RuntimeError("weather down")

    monkeypatch.setattr(cloud_jobs, "_record_next_bill_forecast", broken_record)
    with caplog.at_level("WARNING"):
        cloud_jobs.asyncio.run(
            cloud_jobs.run_daily_pipeline(
                target_date=None, now=datetime.fromisoformat("2026-07-13T00:30:00-03:00")
            )
        )

    assert session.committed is True
    assert "cloud_job_next_bill_forecast_failed" in caplog.text
    get_settings.cache_clear()
