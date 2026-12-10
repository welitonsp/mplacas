"""SQL counterparts of canonical rules for bounded aggregate queries."""
from sqlalchemy import or_
from sqlalchemy.sql.elements import ColumnElement

from mplacas.data_quality import MAX_DAILY_ENERGY_KWH
from mplacas.db.models import DailyEnergy, DataStatus, Device


def usable_energy_predicates(
    *, consolidated_only: bool = False
) -> tuple[ColumnElement[bool], ...]:
    """Exclude invalid numerics and explicit non-operating dates.

    The upper finite bound excludes PostgreSQL NaN and infinities.
    Unknown legacy dates are not fabricated. Requires a join with Device.
    """
    statuses = (
        (DataStatus.CONSOLIDATED,)
        if consolidated_only
        else (DataStatus.CONSOLIDATED, DataStatus.PROVISIONAL, DataStatus.INCOMPLETE)
    )
    return (
        DailyEnergy.status.in_(statuses),
        DailyEnergy.energy_kwh >= 0,
        DailyEnergy.energy_kwh <= MAX_DAILY_ENERGY_KWH,
        or_(Device.active_from.is_(None), DailyEnergy.production_date >= Device.active_from),
        or_(Device.retired_on.is_(None), DailyEnergy.production_date < Device.retired_on),
    )
