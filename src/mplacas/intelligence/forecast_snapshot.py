"""Guarda a previsão da próxima fatura uma vez por dia (INT-014, etapa 6).

O job diário chama ``record_next_bill_forecast`` para cada usina. A linha do
dia é gravada uma vez e nunca reescrita (a primeira vale), para que depois dê
para comparar o que foi previsto com a fatura que chegou (ADR-104).
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mplacas.db.models import NextBillForecastSnapshot
from mplacas.intelligence.forecast import NextBillForecast
from mplacas.intelligence.forecast_router import serialize_forecast
from mplacas.intelligence.forecast_service import WeatherFetcher, get_next_bill_forecast


def snapshot_values(
    forecast: NextBillForecast, *, plant_id: uuid.UUID, forecast_date: date
) -> dict[str, object]:
    likely = forecast.likely
    return {
        "id": uuid.uuid4(),
        "plant_id": plant_id,
        "forecast_date": forecast_date,
        "model_version": forecast.model_version,
        "available": forecast.available,
        "reference_month": forecast.reference_month,
        "cycle_start": forecast.cycle_start,
        "expected_reading_date": forecast.expected_reading_date,
        "likely_production_kwh": None if likely is None else likely.production_kwh,
        "likely_credit_balance_end_kwh": (
            None if likely is None else likely.credit_balance_end_kwh
        ),
        "likely_bill_estimate_brl": None if likely is None else likely.bill_estimate_brl,
        "payload": serialize_forecast(forecast),
    }


async def record_next_bill_forecast(
    session: AsyncSession,
    *,
    plant_id: uuid.UUID,
    today: date,
    weather: WeatherFetcher | None,
) -> bool:
    """Calcula e guarda a previsão do dia. Devolve ``True`` se gravou agora.

    Já havendo linha para a usina neste dia, nada muda (ON CONFLICT DO
    NOTHING): uma previsão guardada não é reescrita.
    """
    forecast = await get_next_bill_forecast(
        session, plant_id=plant_id, today=today, weather=weather
    )
    values = snapshot_values(forecast, plant_id=plant_id, forecast_date=today)
    dialect = session.sync_session.get_bind().dialect.name
    if dialect == "postgresql":
        statement = postgresql_insert(NextBillForecastSnapshot).values(**values)
    elif dialect == "sqlite":
        statement = sqlite_insert(NextBillForecastSnapshot).values(**values)  # type: ignore[assignment]
    else:
        raise RuntimeError("forecast snapshots require PostgreSQL or SQLite")
    result = await session.execute(
        statement.on_conflict_do_nothing(index_elements=["plant_id", "forecast_date"]).returning(
            NextBillForecastSnapshot.id
        )
    )
    return result.scalar_one_or_none() is not None
