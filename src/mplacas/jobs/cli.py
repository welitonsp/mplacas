"""Pure CLI definition: no database, settings or job execution imports."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping


def build_parser(
    handlers: Mapping[str, Callable[[argparse.Namespace], int]],
) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m mplacas.cloud_jobs",
        description="Run Mplacas operational jobs without starting FastAPI.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    migrate = subparsers.add_parser("migrate", help="run Alembic migrations")
    migrate.set_defaults(handler=handlers["_handle_migrate"])

    smoke = subparsers.add_parser(
        "smoke",
        help="validate production configuration and database connectivity without mutations",
    )
    smoke.add_argument(
        "--operational",
        action="store_true",
        help="also validate configuration required by the full operational cycle",
    )
    smoke.set_defaults(handler=handlers["_handle_smoke"])

    daily = subparsers.add_parser("daily-pipeline", help="run the daily operational pipeline")
    daily.add_argument("--target-date", default=None, help="YYYY-MM-DD; defaults to yesterday")
    daily.set_defaults(handler=handlers["_handle_daily_pipeline"])

    outbox = subparsers.add_parser(
        "dispatch-outbox",
        help="deliver due transactional outbox events",
    )
    outbox.set_defaults(handler=handlers["_handle_outbox_dispatch"])

    collect = subparsers.add_parser(
        "collect",
        help="collect daily solar production from NEPViewer",
    )
    collect.add_argument("--target-date", default=None, help="YYYY-MM-DD; defaults to yesterday")
    collect.set_defaults(handler=handlers["_handle_collect"])

    climate = subparsers.add_parser(
        "collect-climate",
        help="fetch historical daily climate (sun) for every plant, no alerts (ADR-082)",
    )
    climate.add_argument("--start-date", required=True, help="YYYY-MM-DD")
    climate.add_argument("--end-date", required=True, help="YYYY-MM-DD, inclusive")
    climate.set_defaults(handler=handlers["_handle_collect_climate"])

    tariffs = subparsers.add_parser(
        "import-tariffs",
        help="import homologated tariffs from ANEEL open data (ADR-088)",
    )
    tariffs.add_argument("--dry-run", action="store_true", help="compare without writing")
    tariffs.add_argument(
        "--no-db",
        action="store_true",
        help="only download and summarize (no database access)",
    )
    tariffs.add_argument("--url", default=None, help="CSV URL (defaults to ANEEL open data)")
    tariffs.set_defaults(handler=handlers["_handle_import_tariffs"])

    rotate_secrets = subparsers.add_parser(
        "rotate-provider-secrets",
        help="re-encrypt provider accounts with the newest key (ADR-091)",
    )
    rotate_secrets.set_defaults(handler=handlers["_handle_rotate_provider_secrets"])

    meter = subparsers.add_parser(
        "meter-readings",
        help="read the lifetime total of Growatt plants without history access (ADR-098)",
    )
    meter.set_defaults(handler=handlers["_handle_meter_readings"])

    drain = subparsers.add_parser(
        "drain-collection",
        help="reprocess deferred solar collection tasks",
    )
    drain.set_defaults(handler=handlers["_handle_drain_collection"])

    drain_exports = subparsers.add_parser(
        "drain-report-exports",
        help="process pending async report export tasks",
    )
    drain_exports.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="number of tasks to process per run (default: 10)",
    )
    drain_exports.set_defaults(handler=handlers["_handle_drain_report_exports"])

    retention = subparsers.add_parser(
        "retention",
        help="purge terminal operational records past their retention window",
    )
    retention.set_defaults(handler=handlers["_handle_retention"])

    digest = subparsers.add_parser(
        "daily-digest",
        help="build and send the informational daily production digest",
    )
    digest.add_argument("--target-date", default=None, help="YYYY-MM-DD; defaults to yesterday")
    digest.set_defaults(handler=handlers["_handle_daily_digest"])

    watchdog = subparsers.add_parser(
        "operational-watchdog",
        help="fail when the daily pipeline ledger is absent, delayed, stuck or failed",
    )
    watchdog.set_defaults(handler=handlers["_handle_operational_watchdog"])

    claims = subparsers.add_parser(
        "provider-claims-report",
        help="read-only report of Growatt plants claimed by more than one connection",
    )
    claims.add_argument(
        "--totals-only",
        action="store_true",
        help="print only the count per rule (no plant, organization or serial)",
    )
    claims.add_argument(
        "--apply",
        action="store_true",
        help="before the report, insert the missing claims for active connections (insert only)",
    )
    claims.set_defaults(handler=handlers["_handle_provider_claims_report"])

    purge = subparsers.add_parser(
        "purge-discontinued-plants",
        help="permanently delete plants connected through a discontinued brand (ADR-101)",
    )
    purge.add_argument(
        "--apply",
        action="store_true",
        help="really delete (default: dry-run); requires --confirm-plant-count",
    )
    purge.add_argument(
        "--confirm-plant-count",
        type=int,
        default=None,
        help="number of plants expected to be selected; must match for --apply",
    )
    purge.add_argument(
        "--totals-only",
        action="store_true",
        help="accepted for symmetry: the output is always aggregate counts only",
    )
    purge.set_defaults(handler=handlers["_handle_purge_discontinued_plants"])
    return parser
