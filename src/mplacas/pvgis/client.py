"""Cliente do PVcalc do PVGIS (Comissão Europeia, JRC). Gratuito, sem chave.

Uma chamada devolve a produção média de cada mês de um sistema fixo, pela
localização, inclinação, orientação e sombra do relevo (``usehorizon=1``),
com o sol de uma série de anos medida por satélite. Nada é gravado no banco:
o número só muda se a configuração da usina mudar, então fica em memória.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

PVGIS_BASE_URL = "https://re.jrc.ec.europa.eu/api/v5_3/PVcalc"
#: Perdas do sistema (cabos, inversor, sujeira média…), o padrão do próprio PVGIS.
DEFAULT_SYSTEM_LOSS_PERCENT = Decimal(14)


class PvgisError(RuntimeError):
    """O PVGIS não respondeu ou respondeu algo que não dá para usar."""


@dataclass(frozen=True, slots=True)
class PvgisSystem:
    latitude: Decimal
    longitude: Decimal
    peak_power_kwp: Decimal
    tilt_degrees: Decimal
    #: Bússola, como no cadastro da usina: 0 = norte, 90 = leste, 180 = sul, 270 = oeste.
    azimuth_degrees: Decimal
    loss_percent: Decimal = DEFAULT_SYSTEM_LOSS_PERCENT

    @property
    def pvgis_aspect(self) -> Decimal:
        """Convenção do PVGIS: 0 = sul, 90 = oeste, −90 = leste, ±180 = norte."""
        return self.azimuth_degrees - 180

    def params(self) -> dict[str, str]:
        return {
            "lat": str(self.latitude),
            "lon": str(self.longitude),
            "peakpower": str(self.peak_power_kwp),
            "loss": str(self.loss_percent),
            "angle": str(self.tilt_degrees),
            "aspect": str(self.pvgis_aspect),
            "usehorizon": "1",
            "outputformat": "json",
        }


@dataclass(frozen=True, slots=True)
class PvgisEstimate:
    #: kWh médios de cada mês, de 1 (janeiro) a 12.
    monthly_kwh: dict[int, Decimal]
    yearly_kwh: Decimal
    radiation_db: str | None = None
    year_min: int | None = None
    year_max: int | None = None


def _decimal(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise PvgisError("PVGIS returned a non-numeric value")
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise PvgisError("PVGIS returned a non-numeric value") from exc
    if not number.is_finite() or number < 0:
        raise PvgisError("PVGIS returned an invalid value")
    return number


def _optional_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def parse_pvcalc(payload: Any) -> PvgisEstimate:
    if not isinstance(payload, dict):
        raise PvgisError("PVGIS returned an invalid payload")
    outputs = payload.get("outputs")
    monthly = outputs.get("monthly") if isinstance(outputs, dict) else None
    fixed = monthly.get("fixed") if isinstance(monthly, dict) else None
    if not isinstance(fixed, list):
        raise PvgisError("PVGIS payload has no monthly results")
    months: dict[int, Decimal] = {}
    for entry in fixed:
        if not isinstance(entry, dict):
            raise PvgisError("PVGIS returned an invalid month")
        month = entry.get("month")
        if not isinstance(month, int) or isinstance(month, bool) or not 1 <= month <= 12:
            raise PvgisError("PVGIS returned an invalid month")
        if month in months:
            raise PvgisError("PVGIS returned a repeated month")
        months[month] = _decimal(entry.get("E_m"))
    if len(months) != 12:
        raise PvgisError("PVGIS did not return all twelve months")
    totals = outputs.get("totals") if isinstance(outputs, dict) else None
    total_fixed = totals.get("fixed") if isinstance(totals, dict) else None
    yearly = (
        _decimal(total_fixed["E_y"])
        if isinstance(total_fixed, dict) and "E_y" in total_fixed
        else sum(months.values(), Decimal(0))
    )
    inputs = payload.get("inputs")
    meteo = inputs.get("meteo_data") if isinstance(inputs, dict) else None
    radiation_db = None
    year_min = year_max = None
    if isinstance(meteo, dict):
        raw_db = meteo.get("radiation_db")
        radiation_db = raw_db if isinstance(raw_db, str) and raw_db else None
        year_min = _optional_int(meteo.get("year_min"))
        year_max = _optional_int(meteo.get("year_max"))
    return PvgisEstimate(
        monthly_kwh=dict(sorted(months.items())),
        yearly_kwh=yearly,
        radiation_db=radiation_db,
        year_min=year_min,
        year_max=year_max,
    )


async def fetch_pvcalc(
    system: PvgisSystem,
    *,
    base_url: str = PVGIS_BASE_URL,
    timeout_seconds: float = 15.0,
    client: httpx.AsyncClient | None = None,
) -> PvgisEstimate:
    """Uma tentativa só: quem chama guarda o resultado e mostra "indisponível" se falhar."""
    try:
        if client is not None:
            response = await client.get(
                base_url, params=system.params(), timeout=timeout_seconds
            )
        else:
            async with httpx.AsyncClient(timeout=timeout_seconds) as own_client:
                response = await own_client.get(base_url, params=system.params())
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise PvgisError("PVGIS request failed") from exc
    return parse_pvcalc(payload)
