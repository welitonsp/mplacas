"""HTTP da previsão da próxima fatura (INT-014, ADR-104). Só leitura."""

from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Response

from mplacas.climate.open_meteo_forecast import OpenMeteoForecastProvider
from mplacas.core.config import get_settings
from mplacas.core.tenancy import ReadPlant
from mplacas.db.session import SessionFactory
from mplacas.db.tenant_context import set_principal_context
from mplacas.intelligence.forecast import (
    HorizonCycle,
    HorizonForecast,
    HorizonTotals,
    NextBillForecast,
    Scenario,
)
from mplacas.intelligence.forecast_service import (
    ForecastPlantNotFoundError,
    WeatherFetcher,
    get_next_bill_forecast,
)
from mplacas.market.service import bcb_host_allowed

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/energy", tags=["energy"])

# Créditos de dados exigidos pela licença CC-BY 4.0 do Open-Meteo.
WEATHER_ATTRIBUTION = {
    "name": "Open-Meteo",
    "url": "https://open-meteo.com/",
    "license": "CC BY 4.0",
}
# Previsão curta: não deixar a tela esperando o provedor.
_FORECAST_TIMEOUT_SECONDS = 8.0
_egress_warning_logged = False


def _text(value: Decimal | date | None) -> str | None:
    return None if value is None else str(value)


def _scenario(scenario: Scenario | None) -> dict[str, str | None] | None:
    if scenario is None:
        return None
    return {
        "production_kwh": _text(scenario.production_kwh),
        "injected_kwh": _text(scenario.injected_kwh),
        "grid_consumption_kwh": _text(scenario.grid_consumption_kwh),
        "compensated_kwh": _text(scenario.compensated_kwh),
        "credit_balance_end_kwh": _text(scenario.credit_balance_end_kwh),
        "shortfall_kwh": _text(scenario.shortfall_kwh),
        "bill_estimate_brl": _text(scenario.bill_estimate_brl),
    }


def _totals(totals: HorizonTotals | None) -> dict[str, str | None] | None:
    if totals is None:
        return None
    return {
        "production_kwh": _text(totals.production_kwh),
        "injected_kwh": _text(totals.injected_kwh),
        "grid_consumption_kwh": _text(totals.grid_consumption_kwh),
        "shortfall_kwh": _text(totals.shortfall_kwh),
        "bill_estimate_brl": _text(totals.bill_estimate_brl),
        "credit_balance_end_kwh": _text(totals.credit_balance_end_kwh),
        "lowest_credit_balance_kwh": _text(totals.lowest_credit_balance_kwh),
        "lowest_credit_balance_month": totals.lowest_credit_balance_month,
        "first_shortfall_month": totals.first_shortfall_month,
    }


def _horizon_cycle(cycle: HorizonCycle) -> dict[str, object]:
    return {
        "reference_month": cycle.reference_month,
        "cycle_start": _text(cycle.cycle_start),
        "expected_reading_date": _text(cycle.expected_reading_date),
        "cycle_days": cycle.cycle_days,
        "is_next_bill": cycle.is_next_bill,
        "consumption_method": cycle.consumption_method,
        "export_fraction": _text(cycle.export_fraction),
        "export_method": cycle.export_method,
        "scenarios": {
            "pessimistic": _scenario(cycle.pessimistic),
            "likely": _scenario(cycle.likely),
            "optimistic": _scenario(cycle.optimistic),
        },
    }


def serialize_horizon(horizon: HorizonForecast | None) -> dict[str, object] | None:
    if horizon is None:
        return None
    return {
        "model_version": horizon.model_version,
        "nature": "ESTIMATED",
        "available": horizon.available,
        "unavailable_reasons": list(horizon.unavailable_reasons),
        "cycles": [_horizon_cycle(cycle) for cycle in horizon.cycles],
        "totals": {
            "pessimistic": _totals(horizon.pessimistic),
            "likely": _totals(horizon.likely),
            "optimistic": _totals(horizon.optimistic),
        },
        "assumptions": list(horizon.assumptions),
        "warnings": list(horizon.warnings),
    }


def serialize_forecast(forecast: NextBillForecast) -> dict[str, object]:
    return {
        "model_version": forecast.model_version,
        "nature": "ESTIMATED",
        "available": forecast.available,
        "unavailable_reasons": list(forecast.unavailable_reasons),
        "reference_month": forecast.reference_month,
        "cycle_start": _text(forecast.cycle_start),
        "expected_reading_date": _text(forecast.expected_reading_date),
        "cycle_days": forecast.cycle_days,
        "days_by_source": dict(forecast.days_by_source),
        "yield_kwh_per_kwh_m2": _text(forecast.yield_kwh_per_kwh_m2),
        "yield_reference_days": forecast.yield_reference_days,
        "export_fraction": _text(forecast.export_fraction),
        "export_reference_cycles": forecast.export_reference_cycles,
        "consumption_method": forecast.consumption_method,
        "grid_daily_kwh": _text(forecast.grid_daily_kwh),
        "credit_balance_start_kwh": _text(forecast.credit_balance_start_kwh),
        "bill_estimate_unavailable_reason": forecast.bill_estimate_unavailable_reason,
        "wire_b_tariff_used_brl_kwh": _text(forecast.wire_b_tariff_used_brl_kwh),
        "scenarios": {
            "pessimistic": _scenario(forecast.pessimistic),
            "likely": _scenario(forecast.likely),
            "optimistic": _scenario(forecast.optimistic),
        },
        "warnings": list(forecast.warnings),
        "horizon": serialize_horizon(forecast.horizon),
        "weather_attribution": WEATHER_ATTRIBUTION,
    }


def weather_fetcher() -> WeatherFetcher | None:
    """Previsão do tempo, se o host estiver liberado na allowlist de saída."""
    global _egress_warning_logged
    settings = get_settings()
    base_url = settings.climate_forecast_base_url
    if not bcb_host_allowed(base_url, settings.external_http_allowed_host_set):
        if not _egress_warning_logged:
            _egress_warning_logged = True
            logger.warning("weather_forecast_egress_blocked", extra={"base_url": base_url})
        return None

    async def fetch(latitude: float, longitude: float) -> dict[date, Decimal]:
        provider = OpenMeteoForecastProvider(
            base_url=base_url,
            timeout_seconds=_FORECAST_TIMEOUT_SECONDS,
            max_attempts=1,
        )
        return await provider.daily_irradiation(latitude=latitude, longitude=longitude)

    return fetch


@router.get("/forecast/latest")
async def latest_forecast(scoped: ReadPlant, response: Response) -> dict[str, object]:
    """Previsão da próxima fatura (INT-014): produção, créditos e conta estimada.

    Traz também ``horizon``: os 12 próximos ciclos pelo normal de cada período.

    Estimativa em três cenários. Nada é gravado; a previsão do tempo fica só
    em memória por algumas horas.
    """
    today = datetime.now(ZoneInfo(get_settings().timezone)).date()
    async with SessionFactory() as session:
        await set_principal_context(session, scoped.principal)
        try:
            forecast = await get_next_bill_forecast(
                session,
                plant_id=scoped.plant_id,
                today=today,
                weather=weather_fetcher(),
                plant_scope=scoped.principal.plant_scope,
            )
        except ForecastPlantNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    response.headers["Cache-Control"] = "no-store"
    return serialize_forecast(forecast)
