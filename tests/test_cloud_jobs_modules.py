"""MPL-009: exercise the standalone CLI without executing any cloud job."""

from __future__ import annotations

import argparse

import pytest

from mplacas.jobs.cli import build_parser
from mplacas.jobs.public_log import OperatorError, _public_error_text


_COMMANDS = {
    "migrate": "_handle_migrate",
    "smoke": "_handle_smoke",
    "daily-pipeline": "_handle_daily_pipeline",
    "dispatch-outbox": "_handle_outbox_dispatch",
    "collect": "_handle_collect",
    "collect-climate": "_handle_collect_climate",
    "recalculate-analyses": "_handle_recalculate_analyses",
    "import-tariffs": "_handle_import_tariffs",
    "rotate-provider-secrets": "_handle_rotate_provider_secrets",
    "drain-collection": "_handle_drain_collection",
    "drain-report-exports": "_handle_drain_report_exports",
    "retention": "_handle_retention",
    "daily-digest": "_handle_daily_digest",
    "operational-watchdog": "_handle_operational_watchdog",
    "purge-discontinued-plants": "_handle_purge_discontinued_plants",
    "probe-day-curve": "_handle_probe_day_curve",
}


@pytest.mark.parametrize("command, handler_name", list(_COMMANDS.items()))
def test_every_command_dispatches_to_injected_handler(command, handler_name) -> None:
    def fake_handler(args: argparse.Namespace) -> int:
        assert args.command == command
        return 42

    def unexpected(_args: argparse.Namespace) -> int:
        pytest.fail("wrong handler selected")

    handlers = {name: unexpected for name in _COMMANDS.values()}
    handlers[handler_name] = fake_handler
    parser = build_parser(handlers)
    argv = [command]
    if command in {"collect-climate", "recalculate-analyses"}:
        argv += ["--start-date", "2026-01-01", "--end-date", "2026-01-02"]
    if command == "probe-day-curve":
        argv += ["--date", "2026-01-01"]
    args = parser.parse_args(argv)
    assert args.handler(args) == 42


def test_destructive_command_defaults_to_dry_run() -> None:
    parser = build_parser(dict.fromkeys(_COMMANDS.values(), lambda args: 0))
    args = parser.parse_args(["purge-discontinued-plants"])
    assert args.apply is False
    assert args.confirm_plant_count is None


def test_safe_logging_does_not_print_third_party_exception_text() -> None:
    assert _public_error_text(RuntimeError("private value"), "") == "RuntimeError"
    assert _public_error_text(OperatorError("safe message"), "") == "safe message"
