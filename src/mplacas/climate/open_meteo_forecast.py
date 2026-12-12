"""Previsão de irradiação diária do Open-Meteo (INT-014, plano da previsão).

Só a irradiação (``shortwave_radiation_sum``): é a única grandeza que a
previsão da próxima fatura usa. Plano gratuito, sem chave e sem cobrança, para
uso não comercial (termos conferidos em 12/12/2026; ver
docs/PLANO_INT_014_PREVISAO.md). Nada é gravado no banco.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from mplacas.climate.open_meteo import OpenMeteoHistoricalProvider, OpenMeteoProviderError

FORECAST_BASE_URL = "https://api.open-meteo.com/v1/forecast"
# Limites da API: até 16 dias à frente e até 92 para trás. Os dias para trás
# cobrem o atraso do arquivo histórico (alguns dias) no ciclo em andamento.
MAXIMUM_FORECAST_DAYS = 16
DEFAULT_PAST_DAYS = 7
_MJ_PER_KWH = Decimal("3.6")


class OpenMeteoForecastProvider(OpenMeteoHistoricalProvider):
    SOURCE = "OPEN_METEO_FORECAST"

    def __init__(self, *, base_url: str = FORECAST_BASE_URL, **kwargs: Any) -> None:
        super().__init__(base_url=base_url, **kwargs)

    async def daily_irradiation(
        self,
        *,
        latitude: float,
        longitude: float,
        past_days: int = DEFAULT_PAST_DAYS,
        forecast_days: int = MAXIMUM_FORECAST_DAYS,
    ) -> dict[date, Decimal]:
        """kWh/m² por dia local da usina, de ``past_days`` atrás até o fim da previsão."""
        if not 0 <= past_days <= 92:
            raise ValueError("past_days must be between 0 and 92")
        if not 1 <= forecast_days <= MAXIMUM_FORECAST_DAYS:
            raise ValueError("forecast_days must be between 1 and 16")
        params: dict[str, str | float] = {
            "latitude": latitude,
            "longitude": longitude,
            "daily": "shortwave_radiation_sum",
            "timezone": "auto",
            "past_days": past_days,
            "forecast_days": forecast_days,
        }
        payload = await self._fetch_with_retry(params)
        return parse_forecast_irradiation(payload)


def parse_forecast_irradiation(payload: Any) -> dict[date, Decimal]:
    if not isinstance(payload, dict):
        raise OpenMeteoProviderError("weather provider returned an invalid payload")
    if payload.get("error"):
        raise OpenMeteoProviderError("weather provider rejected the request")
    daily = payload.get("daily")
    units = payload.get("daily_units")
    if not isinstance(daily, dict) or not isinstance(units, dict):
        raise OpenMeteoProviderError("weather provider omitted daily data")
    if units.get("shortwave_radiation_sum") != "MJ/m²":
        raise OpenMeteoProviderError("unexpected solar radiation unit")
    dates = daily.get("time")
    radiation = daily.get("shortwave_radiation_sum")
    if not isinstance(dates, list) or not isinstance(radiation, list):
        raise OpenMeteoProviderError("weather provider returned incomplete daily arrays")
    if len(dates) != len(radiation):
        raise OpenMeteoProviderError("weather provider returned misaligned daily arrays")
    result: dict[date, Decimal] = {}
    for raw_date, raw_radiation in zip(dates, radiation, strict=True):
        if raw_radiation is None:
            # Dia sem valor fica de fora; o motor usa outra fonte para ele.
            continue
        try:
            day = date.fromisoformat(str(raw_date))
            value = Decimal(str(raw_radiation))
        except (ValueError, InvalidOperation) as exc:
            raise OpenMeteoProviderError("weather provider returned invalid daily values") from exc
        if not value.is_finite() or value < 0:
            raise OpenMeteoProviderError("weather provider returned invalid daily values")
        result[day] = value / _MJ_PER_KWH
    return result
