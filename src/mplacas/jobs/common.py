"""Shared job primitives; no database initialization."""

from __future__ import annotations

import hashlib
import os
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from mplacas.jobs.public_log import OperatorError


@dataclass(frozen=True, slots=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


CommandRunner = Callable[[list[str], Mapping[str, str]], CommandResult]


def _resolve_target_date(
    *,
    target_date: str | None,
    timezone_name: str,
    now: datetime | None = None,
) -> date:
    if target_date is not None:
        return datetime.strptime(target_date, "%Y-%m-%d").date()
    timezone = ZoneInfo(timezone_name)
    current = now.astimezone(timezone) if now is not None else datetime.now(timezone)
    return (current - timedelta(days=1)).date()


def _required_decimal(value: Decimal | None, env_name: str) -> Decimal:
    if value is None:
        raise OperatorError(f"{env_name} is required")
    if value <= 0:
        raise OperatorError(f"{env_name} must be positive")
    return value


def _destination_ref(chat_id: str) -> str:
    return f"telegram:{hashlib.sha256(chat_id.encode('utf-8')).hexdigest()[:16]}"


def _run_command(args: list[str], env: Mapping[str, str]) -> CommandResult:
    completed = subprocess.run(
        args,
        env={**os.environ, **env},
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    return CommandResult(
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )
