from __future__ import annotations

import argparse
import asyncio
import logging
import uuid
from datetime import date, datetime

from mplacas.job_bootstrap import ensure_valid_settings

if __name__ == "__main__":
    # Antes dos imports abaixo: mplacas.db.session lê as configurações no import
    # e um valor inválido viraria traceback pydantic (com o valor) no log público.
    ensure_valid_settings()

from mplacas.jobs import climate, collection, maintenance, notifications, pipeline, plants
from mplacas.jobs import providers, tariffs
from mplacas.jobs.common import (
    CommandResult as CommandResult,
    CommandRunner as CommandRunner,
    _destination_ref as _destination_ref,
    _required_decimal as _required_decimal,
    _resolve_target_date as _resolve_target_date,
    _run_command as _run_command,
)
from mplacas.jobs.pipeline import _NoPipelineHistoryError as _NoPipelineHistoryError
from mplacas.jobs.cli import build_parser
from mplacas.jobs.public_log import (
    OperatorError as OperatorError,
    _migration_failure_summary as _migration_failure_summary,
    _operator_reason as _operator_reason,
    _print_public_error as _print_public_error,
    _public_error_text as _public_error_text,
    _sanitize as _sanitize,
    _single_line_public as _single_line_public,
)

from mplacas.alerts.job import AlertJobSummary
from mplacas.alerts.outbox import dispatch_due_alert_outbox
from mplacas.alerts.telegram import TelegramAlertProvider
from mplacas.climate.open_meteo import OpenMeteoHistoricalProvider
from mplacas.collection.drain import drain_collection_queue
from mplacas.reports.drain import drain_report_exports
from mplacas.collection.job import run_solar_collection
from mplacas.collection.catch_up import missing_collection_days
from mplacas.core.config import get_settings
from mplacas.db.repositories.plant import PlantRepository
from mplacas.db.session import SessionFactory
from sqlalchemy.ext.asyncio import AsyncSession
from mplacas.db.session import engine as database_engine
from mplacas.db.tenant_context import set_platform_context
from mplacas.retention.service import RetentionService
from mplacas.retention.timeseries_service import (
    TimeSeriesRetentionService,
)
from mplacas.dayahead.service import outlook_fetcher
from mplacas.pvgis.service import pvgis_fetcher
from mplacas.recap.service import send_period_recaps
from mplacas.reports.daily_digest import send_daily_digest
from mplacas.observability.context import (
    bind_correlation_context,
    new_correlation_context,
)
from mplacas.observability.tracing import configure_observability, traced_operation
from opentelemetry.trace import Status, StatusCode
from mplacas.orchestration.runtime import run_ledger_backed_daily_pipeline
from mplacas.orchestration.status_service import get_latest_pipeline_execution
from mplacas.photovoltaic.read_service import resolve_expected_daily_production

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    observability = None
    database_url = ""
    correlation = new_correlation_context(request_id=f"job-{uuid.uuid4().hex}")
    with bind_correlation_context(correlation):
        try:
            settings = get_settings()
            database_url = settings.database_url
            observability = configure_observability(
                settings=settings,
                service_name=f"mplacas-job-{args.command}",
                engine=database_engine,
                # Log público (Actions): exceções saem só com o nome da classe.
                public_log=True,
            )
            with traced_operation("cloud_job", command=args.command) as span:
                try:
                    return int(args.handler(args))
                except Exception as exc:
                    span.record_exception(exc)
                    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                    logger.error(
                        "cloud_job_failed",
                        extra={
                            "command": args.command,
                            "error_code": type(exc).__name__,
                        },
                    )
                    _print_public_error(exc, database_url, correlation.request_id)
                    return 1
        except Exception as exc:
            logger.error("cloud_job_bootstrap_failed", extra={"error_code": type(exc).__name__})
            _print_public_error(exc, database_url, correlation.request_id)
            return 1
        finally:
            if observability is not None:
                observability.shutdown()


def _build_parser() -> argparse.ArgumentParser:
    # Resolve handlers at call time; preserve the historical CLI and test seams.
    return build_parser({
        "_handle_migrate": _handle_migrate,
        "_handle_smoke": _handle_smoke,
        "_handle_daily_pipeline": _handle_daily_pipeline,
        "_handle_outbox_dispatch": _handle_outbox_dispatch,
        "_handle_collect": _handle_collect,
        "_handle_collect_climate": _handle_collect_climate,
        "_handle_recalculate_analyses": _handle_recalculate_analyses,
        "_handle_import_tariffs": _handle_import_tariffs,
        "_handle_rotate_provider_secrets": _handle_rotate_provider_secrets,
        "_handle_drain_collection": _handle_drain_collection,
        "_handle_drain_report_exports": _handle_drain_report_exports,
        "_handle_retention": _handle_retention,
        "_handle_daily_digest": _handle_daily_digest,
        "_handle_operational_watchdog": _handle_operational_watchdog,
        "_handle_purge_discontinued_plants": _handle_purge_discontinued_plants,
        "_handle_probe_day_curve": _handle_probe_day_curve,
    })


def _handle_rotate_provider_secrets(_args: argparse.Namespace) -> int:
    asyncio.run(rotate_provider_secrets())
    return 0


def _handle_migrate(_args: argparse.Namespace) -> int:
    return run_migrations()


def _handle_smoke(args: argparse.Namespace) -> int:
    asyncio.run(run_smoke_check(validate_operational_config=args.operational))
    return 0


def _handle_daily_pipeline(args: argparse.Namespace) -> int:
    target_date = args.target_date
    asyncio.run(run_daily_pipeline(target_date=target_date))
    return 0


def _handle_outbox_dispatch(_args: argparse.Namespace) -> int:
    asyncio.run(run_outbox_dispatch())
    return 0


def _handle_import_tariffs(args: argparse.Namespace) -> int:
    from mplacas.tariffs.aneel_import import AneelImportError

    try:
        return _import_tariffs(args)
    except AneelImportError as exc:
        # Texto nosso sobre a base pública da ANEEL (contagens, colunas): é o
        # que o workflow import-tariffs transforma em anotação.
        raise OperatorError(str(exc)) from exc


def _import_tariffs(args: argparse.Namespace) -> int:
    return tariffs._import_tariffs(
        args=args,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
    )


def _handle_collect_climate(args: argparse.Namespace) -> int:
    return climate._handle_collect_climate(
        args=args,
        get_settings=get_settings,
        OpenMeteoHistoricalProvider=OpenMeteoHistoricalProvider,
        _list_organization_plants=_list_organization_plants,
        logger=logger,
    )


def _handle_recalculate_analyses(args: argparse.Namespace) -> int:
    return climate._handle_recalculate_analyses(
        args=args,
        _list_organization_plants=_list_organization_plants,
        logger=logger,
    )


def _handle_collect(args: argparse.Namespace) -> int:
    asyncio.run(run_collection(target_date=args.target_date))
    return 0


def _handle_drain_collection(_args: argparse.Namespace) -> int:
    asyncio.run(run_collection_drain())
    return 0


def _handle_drain_report_exports(args: argparse.Namespace) -> int:
    asyncio.run(run_report_export_drain(batch_size=args.batch_size))
    return 0


def _handle_retention(_args: argparse.Namespace) -> int:
    asyncio.run(run_retention())
    return 0


def _handle_daily_digest(args: argparse.Namespace) -> int:
    asyncio.run(run_daily_digest(target_date=args.target_date))
    return 0


def _handle_operational_watchdog(_args: argparse.Namespace) -> int:
    asyncio.run(run_operational_watchdog())
    return 0


def _handle_purge_discontinued_plants(args: argparse.Namespace) -> int:
    # Saída sempre só com contagens; falhas pelo caminho público de main().
    if args.apply and args.confirm_plant_count is None:
        raise OperatorError("--apply exige --confirm-plant-count com a quantidade esperada")
    text = asyncio.run(
        run_purge_discontinued_plants(
            apply=args.apply, confirm_plant_count=args.confirm_plant_count
        )
    )
    print(text)
    return 0


def _handle_probe_day_curve(args: argparse.Namespace) -> int:
    # Saída só com a forma da resposta (repositório e log públicos).
    try:
        day = date.fromisoformat(args.date)
    except ValueError as exc:
        raise OperatorError("--date must be YYYY-MM-DD") from exc
    print(asyncio.run(run_day_curve_probe(day=day)))
    return 0


async def run_day_curve_probe(*, day: date) -> str:
    from mplacas.jobs.day_curve_probe import run_day_curve_probe as _probe
    from mplacas.providers.factory import build_client

    return await _probe(
        day=day,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        build_client=build_client,
        logger=logger,
    )


async def run_purge_discontinued_plants(
    *, apply: bool = False, confirm_plant_count: int | None = None
) -> str:
    return await providers.run_purge_discontinued_plants(
        apply=apply,
        confirm_plant_count=confirm_plant_count,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
    )


async def run_operational_watchdog(*, now: datetime | None = None) -> None:
    await pipeline.run_operational_watchdog(
        now=now,
        _list_pipeline_plants=_list_pipeline_plants,
        _check_plant_pipeline_health=_check_plant_pipeline_health,
        logger=logger,
    )


async def _check_plant_pipeline_health(
    *, plant_id: uuid.UUID, current_time: datetime
) -> None:
    await pipeline._check_plant_pipeline_health(
        plant_id=plant_id,
        current_time=current_time,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        get_latest_pipeline_execution=get_latest_pipeline_execution,
        logger=logger,
    )


async def run_collection(
    *,
    target_date: str | None,
    now: datetime | None = None,
) -> None:
    await collection.run_collection(
        target_date=target_date,
        now=now,
        get_settings=get_settings,
        _resolve_target_date=_resolve_target_date,
        _count_active_provider_accounts=_count_active_provider_accounts,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        logger=logger,
        run_solar_collection=run_solar_collection,
        _record_provider_outcome=_record_provider_outcome,
        _missing_collection_days=missing_collection_days,
    )


async def _count_active_provider_accounts() -> int:
    return await collection._count_active_provider_accounts(
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
    )


async def _record_provider_outcome(
    plant_id: uuid.UUID, *, box, failure: str | None
) -> None:
    await collection._record_provider_outcome(
        plant_id=plant_id,
        box=box,
        failure=failure,
        _write_provider_outcome=_write_provider_outcome,
        logger=logger,
    )


async def _write_provider_outcome(
    plant_id: uuid.UUID, *, box, failure: str | None
) -> None:
    await collection._write_provider_outcome(
        plant_id=plant_id,
        box=box,
        failure=failure,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
    )


async def run_retention() -> None:
    await maintenance.run_retention(
        get_settings=get_settings,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        RetentionService=RetentionService,
        TimeSeriesRetentionService=TimeSeriesRetentionService,
        logger=logger,
    )


async def run_smoke_check(*, validate_operational_config: bool = False) -> None:
    await maintenance.run_smoke_check(
        validate_operational_config=validate_operational_config,
        _validate_operational_settings=_validate_operational_settings,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        logger=logger,
    )


def _validate_operational_settings() -> None:
    maintenance._validate_operational_settings(
        get_settings=get_settings,
        _required_decimal=_required_decimal,
    )


async def run_report_export_drain(*, batch_size: int = 10) -> None:
    await maintenance.run_report_export_drain(
        batch_size=batch_size,
        drain_report_exports=drain_report_exports,
        logger=logger,
    )


async def run_collection_drain() -> None:
    await maintenance.run_collection_drain(
        drain_collection_queue=drain_collection_queue,
        logger=logger,
    )


def run_migrations(
    *,
    runner: CommandRunner | None = None,
) -> int:
    return maintenance.run_migrations(
        runner=runner,
        get_settings=get_settings,
        _run_command=_run_command,
        logger=logger,
    )


async def run_daily_pipeline(
    *,
    target_date: str | None,
    now: datetime | None = None,
) -> None:
    await pipeline.run_daily_pipeline(
        target_date=target_date,
        now=now,
        get_settings=get_settings,
        _resolve_target_date=_resolve_target_date,
        OpenMeteoHistoricalProvider=OpenMeteoHistoricalProvider,
        TelegramAlertProvider=TelegramAlertProvider,
        _list_pipeline_plants=_list_pipeline_plants,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        resolve_expected_daily_production=resolve_expected_daily_production,
        run_ledger_backed_daily_pipeline=run_ledger_backed_daily_pipeline,
        _destination_ref=_destination_ref,
        logger=logger,
        record_next_bill_forecast=_record_next_bill_forecast,
    )


async def _record_next_bill_forecast(
    session: AsyncSession, *, plant_id: uuid.UUID, today: date
) -> bool:
    """Previsão da próxima fatura do dia, guardada pelo job (INT-014, etapa 6)."""
    from mplacas.intelligence.forecast_router import weather_fetcher
    from mplacas.intelligence.forecast_snapshot import record_next_bill_forecast

    return await record_next_bill_forecast(
        session, plant_id=plant_id, today=today, weather=weather_fetcher()
    )


async def run_daily_digest(
    *,
    target_date: str | None,
    now: datetime | None = None,
) -> None:
    await notifications.run_daily_digest(
        target_date=target_date,
        now=now,
        get_settings=get_settings,
        _resolve_plant_id=_resolve_plant_id,
        resolve_expected_daily_production=resolve_expected_daily_production,
        _resolve_target_date=_resolve_target_date,
        TelegramAlertProvider=TelegramAlertProvider,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        send_daily_digest=send_daily_digest,
        logger=logger,
        outlook_fetcher=outlook_fetcher,
        send_period_recaps=send_period_recaps,
        pvgis_fetcher=pvgis_fetcher,
    )


async def run_outbox_dispatch() -> AlertJobSummary:
    return await notifications.run_outbox_dispatch(
        get_settings=get_settings,
        TelegramAlertProvider=TelegramAlertProvider,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        dispatch_due_alert_outbox=dispatch_due_alert_outbox,
        _destination_ref=_destination_ref,
        logger=logger,
    )


async def rotate_provider_secrets() -> None:
    await providers.rotate_provider_secrets(
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        logger=logger,
    )


async def _resolve_plant_id(plant_name: str) -> uuid.UUID:
    return await plants._resolve_plant_id(
        plant_name=plant_name,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
        PlantRepository=PlantRepository,
    )


async def _list_pipeline_plants() -> list[tuple[uuid.UUID, str, bool]]:
    return await plants._list_pipeline_plants(
        _list_organization_plants=_list_organization_plants,
        _list_connected_client_plants=_list_connected_client_plants,
    )


async def _list_connected_client_plants() -> list[tuple[uuid.UUID, str]]:
    return await plants._list_connected_client_plants(
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
    )


async def _list_organization_plants(
    organization_id: uuid.UUID,
) -> list[tuple[uuid.UUID, str]]:
    return await plants._list_organization_plants(
        organization_id=organization_id,
        SessionFactory=SessionFactory,
        set_platform_context=set_platform_context,
    )


if __name__ == "__main__":
    raise SystemExit(main())
