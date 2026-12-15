from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from mplacas.data_quality import require_decimal, require_source


@dataclass(frozen=True, slots=True)
class DailyClimateObservation:
    observation_date: date
    irradiation_kwh_m2: Decimal | None
    cloud_cover_percent: Decimal | None = None
    precipitation_mm: Decimal | None = None
    temperature_mean_c: Decimal | None = None
    source: str = "UNSPECIFIED"
    #: De onde veio o número do sol (item 4 das melhorias): o satélite do
    #: Open-Meteo quando ele cobre o dia, senão a reanálise do arquivo.
    #: ``None`` em linhas antigas e em fontes que não dizem.
    irradiation_source: str | None = None

    def validate(self) -> None:
        if self.irradiation_source is not None:
            require_source(self.irradiation_source)
        for field, value in (
            ("irradiation", self.irradiation_kwh_m2),
            ("cloud cover", self.cloud_cover_percent),
            ("precipitation", self.precipitation_mm),
            ("temperature", self.temperature_mean_c),
        ):
            if value is not None:
                require_decimal(value, field)
        if self.irradiation_kwh_m2 is not None and self.irradiation_kwh_m2 < 0:
            raise ValueError("irradiation cannot be negative")
        if self.irradiation_kwh_m2 is not None:
            # NUMERIC(10, 3): reject overflow before persistence, not a physical ceiling.
            require_decimal(
                self.irradiation_kwh_m2, "irradiation", maximum=Decimal("9999999.999")
            )
        if (
            self.cloud_cover_percent is not None
            and not Decimal("0") <= self.cloud_cover_percent <= Decimal("100")
        ):
            raise ValueError("cloud cover must be between 0 and 100 percent")
        if self.precipitation_mm is not None and self.precipitation_mm < 0:
            raise ValueError("precipitation cannot be negative")
        if self.precipitation_mm is not None:
            # NUMERIC(10, 2).
            require_decimal(
                self.precipitation_mm, "precipitation", maximum=Decimal("99999999.99")
            )
        if (
            self.temperature_mean_c is not None
            and not Decimal("-90") <= self.temperature_mean_c <= Decimal("60")
        ):
            raise ValueError("temperature must be within plausible Earth surface range")
