import math
from datetime import date
from decimal import Decimal

import pytest

from mplacas.photovoltaic.poa import (
    MODEL_VERSION,
    DailySolarModelInput,
    _daily_diffuse_fraction,
    calculate_daily_solar_model,
)


def _input(**overrides) -> DailySolarModelInput:
    values = {
        "observation_date": date(2026, 6, 21),
        "latitude_degrees": Decimal("-17.744"),
        "ghi_kwh_m2": Decimal("5.100"),
        "array_tilt_degrees": Decimal("20"),
        "array_azimuth_degrees": Decimal("0"),
        "module_technology": "MONOCRYSTALLINE_SILICON",
        "climate_source": "OPEN_METEO",
        "ambient_temperature_c": Decimal("28.40"),
    }
    values.update(overrides)
    return DailySolarModelInput(**values)


def test_horizontal_plane_preserves_daily_ghi() -> None:
    result = calculate_daily_solar_model(
        _input(
            observation_date=date(2026, 3, 20),
            latitude_degrees=Decimal(0),
            ghi_kwh_m2=Decimal("5.000"),
            array_tilt_degrees=Decimal(0),
        )
    )

    assert result.model_version == MODEL_VERSION
    assert result.ghi_kwh_m2 == Decimal("5.000")
    assert result.poa_irradiation_kwh_m2 == Decimal("5.000")
    assert result.beam_horizontal_kwh_m2 + result.diffuse_horizontal_kwh_m2 == Decimal(
        "5.000"
    )


def test_north_facing_plane_wins_in_southern_hemisphere_winter() -> None:
    north = calculate_daily_solar_model(_input(array_azimuth_degrees=Decimal(0)))
    south = calculate_daily_solar_model(_input(array_azimuth_degrees=Decimal(180)))

    assert north.poa_irradiation_kwh_m2 == Decimal("6.562")
    assert south.poa_irradiation_kwh_m2 == Decimal("3.233")
    assert north.poa_irradiation_kwh_m2 > north.ghi_kwh_m2
    assert north.poa_irradiation_kwh_m2 > south.poa_irradiation_kwh_m2


def test_thermal_correction_is_explicit_and_reduces_hot_module_output() -> None:
    result = calculate_daily_solar_model(_input())

    assert result.cell_temperature_c == Decimal("47.15")
    assert result.temperature_coefficient_per_c == Decimal("-0.0040")
    assert result.temperature_factor == Decimal("0.9114")
    assert result.temperature_adjusted_poa_equivalent_kwh_m2 == Decimal("5.981")
    assert result.temperature_adjusted_poa_equivalent_kwh_m2 < result.poa_irradiation_kwh_m2
    assert "CELL_TEMPERATURE_NOCT_SIMPLIFIED" in result.quality_flags
    assert "AMBIENT_DAILY_MEAN" in result.quality_flags
    assert "WIND_UNAVAILABLE" in result.quality_flags


def test_missing_temperature_is_not_invented() -> None:
    result = calculate_daily_solar_model(_input(ambient_temperature_c=None))

    assert result.cell_temperature_c is None
    assert result.temperature_factor is None
    assert result.temperature_adjusted_poa_equivalent_kwh_m2 is None
    assert "TEMPERATURE_UNAVAILABLE" in result.quality_flags


@pytest.mark.parametrize(
    "overrides,error",
    [
        ({"ghi_kwh_m2": Decimal("-0.1")}, "GHI"),
        ({"array_tilt_degrees": Decimal("91")}, "tilt"),
        ({"array_azimuth_degrees": Decimal("360")}, "azimuth"),
        ({"module_technology": "UNKNOWN"}, "technology"),
        ({"climate_source": "   "}, "source"),
    ],
)
def test_invalid_model_inputs_fail_closed(overrides, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        calculate_daily_solar_model(_input(**overrides))


# INT-AUD-2026-12 E-06: correlação diária de Erbs (Duffie & Beckman, eq. 2.12.1),
# com ramos pelo ângulo do pôr do sol, no lugar dos coeficientes horários.
SHORT_DAY = math.radians(80.0)
LONG_DAY = math.radians(85.0)


def test_model_version_marks_the_daily_erbs_correction() -> None:
    assert MODEL_VERSION == "MPLACAS_POA_DAILY_ERBS_ISOTROPIC_V2"


@pytest.mark.parametrize(
    ("clearness_index", "sunset_hour_angle", "expected"),
    [
        (0.5, SHORT_DAY, 1 - 0.2727 * 0.5 + 2.4495 * 0.25 - 11.9514 * 0.125 + 9.3879 * 0.0625),
        (0.715, SHORT_DAY, 0.143),
        (0.9, SHORT_DAY, 0.143),
        (0.5, LONG_DAY, 1 + 0.2832 * 0.5 - 2.5557 * 0.25 + 0.8448 * 0.125),
        (0.722, LONG_DAY, 0.175),
        (0.9, LONG_DAY, 0.175),
    ],
)
def test_daily_diffuse_fraction_uses_daily_erbs_branches(
    clearness_index: float, sunset_hour_angle: float, expected: float
) -> None:
    assert _daily_diffuse_fraction(clearness_index, sunset_hour_angle) == pytest.approx(
        expected
    )


def test_daily_diffuse_fraction_stays_between_zero_and_one() -> None:
    for sunset_hour_angle in (SHORT_DAY, LONG_DAY):
        for step in range(101):
            fraction = _daily_diffuse_fraction(step / 100, sunset_hour_angle)
            assert 0.0 <= fraction <= 1.0


def test_overcast_day_is_almost_all_diffuse() -> None:
    assert _daily_diffuse_fraction(0.0, SHORT_DAY) == pytest.approx(1.0)
    assert _daily_diffuse_fraction(0.0, LONG_DAY) == pytest.approx(1.0)
