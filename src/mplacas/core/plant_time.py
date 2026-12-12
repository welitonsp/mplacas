"""Calendar date at a plant (E-10, F-03).

"Hoje" de uma usina é a data no fuso da usina, nunca a do processo: o
servidor roda em UTC, e entre 21h e meia-noite em America/Sao_Paulo o
``date.today()`` do processo já é o dia seguinte.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_PLANT_TIMEZONE = "America/Sao_Paulo"


def plant_local_today(timezone: str | None, *, now: datetime | None = None) -> date:
    """Calendar date at the plant (the column defaults to America/Sao_Paulo)."""
    try:
        zone = ZoneInfo(timezone or DEFAULT_PLANT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        zone = ZoneInfo(DEFAULT_PLANT_TIMEZONE)
    return (now or datetime.now(zone)).astimezone(zone).date()
