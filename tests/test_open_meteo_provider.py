from datetime import date
from decimal import Decimal

import httpx
import pytest

from mplacas.climate.open_meteo import (
    OpenMeteoHistoricalProvider,
    OpenMeteoProviderError,
)

_SUCCESS_PAYLOAD = {
    "daily_units": {
        "shortwave_radiation_sum": "MJ/m²",
        "cloud_cover_mean": "%",
        "precipitation_sum": "mm",
        "temperature_2m_mean": "°C",
    },
    "daily": {
        "time": ["2026-07-10"],
        "shortwave_radiation_sum": [3.6],
        "cloud_cover_mean": [40],
        "precipitation_sum": [1.5],
        "temperature_2m_mean": [28.4],
    },
}


class _SleepSpy:
    """Substituto para asyncio.sleep que registra as esperas sem dormir de verdade."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@pytest.mark.asyncio
async def test_parses_daily_open_meteo_response_and_converts_radiation() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["daily"] == (
            "shortwave_radiation_sum,cloud_cover_mean,precipitation_sum,"
            "temperature_2m_mean"
        )
        return httpx.Response(
            200,
            json={
                "daily_units": {
                    "shortwave_radiation_sum": "MJ/m²",
                    "cloud_cover_mean": "%",
                    "precipitation_sum": "mm",
                    "temperature_2m_mean": "°C",
                },
                "daily": {
                    "time": ["2026-07-10", "2026-07-11"],
                    "shortwave_radiation_sum": [3.6, 7.2],
                    "cloud_cover_mean": [40, 20],
                    "precipitation_sum": [1.5, 0],
                    "temperature_2m_mean": [28.4, 31.9],
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(
            base_url="https://weather.example/v1/archive",
            client=client,
        )
        observations = await provider.daily_observations(
            latitude=-17.7,
            longitude=-48.6,
            start_date=date(2026, 7, 10),
            end_date=date(2026, 7, 11),
        )

    assert len(observations) == 2
    assert observations[0].irradiation_kwh_m2 == Decimal("1.0")
    assert observations[0].cloud_cover_percent == Decimal("40")
    assert observations[0].precipitation_mm == Decimal("1.5")
    assert observations[0].temperature_mean_c == Decimal("28.4")
    assert observations[1].temperature_mean_c == Decimal("31.9")
    assert observations[0].source == "OPEN_METEO_ARCHIVE"


@pytest.mark.asyncio
async def test_parses_response_without_temperature_field() -> None:
    """Older/degraded payloads without temperature_2m_mean must not break collection."""

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "daily_units": {
                    "shortwave_radiation_sum": "MJ/m²",
                    "cloud_cover_mean": "%",
                    "precipitation_sum": "mm",
                },
                "daily": {
                    "time": ["2026-07-10", "2026-07-11"],
                    "shortwave_radiation_sum": [3.6, 7.2],
                    "cloud_cover_mean": [40, 20],
                    "precipitation_sum": [1.5, 0],
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client)
        observations = await provider.daily_observations(
            latitude=-17.7,
            longitude=-48.6,
            start_date=date(2026, 7, 10),
            end_date=date(2026, 7, 11),
        )

    assert len(observations) == 2
    assert observations[0].temperature_mean_c is None
    assert observations[1].temperature_mean_c is None
    assert observations[0].irradiation_kwh_m2 == Decimal("1.0")


@pytest.mark.asyncio
async def test_parses_response_with_null_temperature_for_a_single_day() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "daily_units": {
                    "shortwave_radiation_sum": "MJ/m²",
                    "cloud_cover_mean": "%",
                    "precipitation_sum": "mm",
                    "temperature_2m_mean": "°C",
                },
                "daily": {
                    "time": ["2026-07-10", "2026-07-11"],
                    "shortwave_radiation_sum": [3.6, 7.2],
                    "cloud_cover_mean": [40, 20],
                    "precipitation_sum": [1.5, 0],
                    "temperature_2m_mean": [None, 31.9],
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client)
        observations = await provider.daily_observations(
            latitude=-17.7,
            longitude=-48.6,
            start_date=date(2026, 7, 10),
            end_date=date(2026, 7, 11),
        )

    assert observations[0].temperature_mean_c is None
    assert observations[1].temperature_mean_c == Decimal("31.9")


@pytest.mark.asyncio
async def test_rejects_unexpected_temperature_unit() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "daily_units": {
                    "shortwave_radiation_sum": "MJ/m²",
                    "temperature_2m_mean": "°F",
                },
                "daily": {
                    "time": ["2026-07-10"],
                    "shortwave_radiation_sum": [3.6],
                    "cloud_cover_mean": [40],
                    "precipitation_sum": [0],
                    "temperature_2m_mean": [82.0],
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client)
        with pytest.raises(OpenMeteoProviderError, match="temperature unit"):
            await provider.daily_observations(
                latitude=-17.7,
                longitude=-48.6,
                start_date=date(2026, 7, 10),
                end_date=date(2026, 7, 10),
            )


@pytest.mark.asyncio
async def test_rejects_misaligned_daily_arrays() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "daily_units": {"shortwave_radiation_sum": "MJ/m²"},
                "daily": {
                    "time": ["2026-07-10"],
                    "shortwave_radiation_sum": [3.6, 7.2],
                    "cloud_cover_mean": [40],
                    "precipitation_sum": [0],
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client)
        with pytest.raises(OpenMeteoProviderError, match="misaligned"):
            await provider.daily_observations(
                latitude=-17.7,
                longitude=-48.6,
                start_date=date(2026, 7, 10),
                end_date=date(2026, 7, 10),
            )


@pytest.mark.asyncio
async def test_retries_timeout_and_succeeds_on_second_attempt() -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json=_SUCCESS_PAYLOAD)

    sleep = _SleepSpy()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client, sleep=sleep)
        observations = await provider.daily_observations(
            latitude=-17.7,
            longitude=-48.6,
            start_date=date(2026, 7, 10),
            end_date=date(2026, 7, 10),
        )

    assert len(observations) == 1
    assert attempts["count"] == 2
    assert len(sleep.calls) == 1


@pytest.mark.asyncio
async def test_exhausts_retries_after_repeated_timeouts() -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        raise httpx.ReadTimeout("slow", request=request)

    sleep = _SleepSpy()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client, sleep=sleep)
        with pytest.raises(OpenMeteoProviderError, match="weather provider request failed"):
            await provider.daily_observations(
                latitude=-17.7,
                longitude=-48.6,
                start_date=date(2026, 7, 10),
                end_date=date(2026, 7, 10),
            )

    assert attempts["count"] == 3
    assert len(sleep.calls) == 2


@pytest.mark.asyncio
async def test_retries_503_and_succeeds_on_second_attempt() -> None:
    attempts = {"count": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(503, text="service unavailable")
        return httpx.Response(200, json=_SUCCESS_PAYLOAD)

    sleep = _SleepSpy()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client, sleep=sleep)
        observations = await provider.daily_observations(
            latitude=-17.7,
            longitude=-48.6,
            start_date=date(2026, 7, 10),
            end_date=date(2026, 7, 10),
        )

    assert len(observations) == 1
    assert attempts["count"] == 2
    assert len(sleep.calls) == 1


@pytest.mark.asyncio
async def test_400_fails_immediately_without_retrying() -> None:
    attempts = {"count": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(400, text="bad request")

    sleep = _SleepSpy()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client, sleep=sleep)
        with pytest.raises(OpenMeteoProviderError, match="weather provider request failed"):
            await provider.daily_observations(
                latitude=-17.7,
                longitude=-48.6,
                start_date=date(2026, 7, 10),
                end_date=date(2026, 7, 10),
            )

    assert attempts["count"] == 1
    assert sleep.calls == []


@pytest.mark.asyncio
async def test_invalid_payload_fails_immediately_without_retrying() -> None:
    """Erros de parse/contrato não são transitórios: retentar não ajuda."""

    attempts = {"count": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(200, content=b"not json")

    sleep = _SleepSpy()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client, sleep=sleep)
        with pytest.raises(OpenMeteoProviderError, match="weather provider request failed"):
            await provider.daily_observations(
                latitude=-17.7,
                longitude=-48.6,
                start_date=date(2026, 7, 10),
                end_date=date(2026, 7, 10),
            )

    assert attempts["count"] == 1
    assert sleep.calls == []


@pytest.mark.asyncio
async def test_429_respects_retry_after_header() -> None:
    attempts = {"count": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "7"}, text="slow down")
        return httpx.Response(200, json=_SUCCESS_PAYLOAD)

    sleep = _SleepSpy()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client, sleep=sleep)
        observations = await provider.daily_observations(
            latitude=-17.7,
            longitude=-48.6,
            start_date=date(2026, 7, 10),
            end_date=date(2026, 7, 10),
        )

    assert len(observations) == 1
    assert attempts["count"] == 2
    assert sleep.calls == [7.0]


@pytest.mark.asyncio
async def test_429_retry_after_is_capped_at_thirty_seconds() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "120"}, text="slow down")

    sleep = _SleepSpy()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(client=client, sleep=sleep, max_attempts=2)
        with pytest.raises(OpenMeteoProviderError, match="weather provider request failed"):
            await provider.daily_observations(
                latitude=-17.7,
                longitude=-48.6,
                start_date=date(2026, 7, 10),
                end_date=date(2026, 7, 10),
            )

    assert sleep.calls == [30.0]


# --- Item 4 das melhorias: sol do dia medido por satélite -------------------

_ARCHIVE_URL = "https://weather.example/v1/archive"
_SATELLITE_URL = "https://satellite.example/v1/archive"


def _archive_payload(radiation: list[float | None]) -> dict:
    days = [f"2026-12-{10 + index:02d}" for index in range(len(radiation))]
    return {
        "daily_units": _SUCCESS_PAYLOAD["daily_units"],
        "daily": {
            "time": days,
            "shortwave_radiation_sum": radiation,
            "cloud_cover_mean": [50] * len(days),
            "precipitation_sum": [2.0] * len(days),
            "temperature_2m_mean": [25.0] * len(days),
        },
    }


def _satellite_payload(days: list[str], radiation: list[float | None], unit: str = "MJ/m²"):
    return {
        "daily_units": {"shortwave_radiation_sum": unit},
        "daily": {"time": days, "shortwave_radiation_sum": radiation},
    }


async def _collect(handler, *, satellite: bool = True, sleep=None, days: int = 2):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenMeteoHistoricalProvider(
            base_url=_ARCHIVE_URL,
            satellite_base_url=_SATELLITE_URL if satellite else None,
            client=client,
            sleep=sleep or _SleepSpy(),
        )
        return await provider.daily_observations(
            latitude=-17.7,
            longitude=-48.6,
            start_date=date(2026, 12, 10),
            end_date=date(2026, 12, 9 + days),
        )


@pytest.mark.asyncio
async def test_satellite_replaces_only_the_sun_and_says_where_it_came_from() -> None:
    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        if request.url.host == "satellite.example":
            return httpx.Response(
                200, json=_satellite_payload(["2026-12-10", "2026-12-11"], [25.2, None])
            )
        return httpx.Response(200, json=_archive_payload([18.0, 21.6]))

    observations = await _collect(handler)

    satellite_request = seen[1]
    assert satellite_request["daily"] == "shortwave_radiation_sum"
    assert satellite_request["models"] == "satellite_radiation_seamless"
    assert satellite_request["start_date"] == "2026-12-10"
    # 25,2 MJ/m² = 7 kWh/m², do satélite; nuvem e chuva seguem do arquivo.
    assert observations[0].irradiation_kwh_m2 == Decimal("7")
    assert observations[0].irradiation_source == "OPEN_METEO_SATELLITE"
    assert observations[0].cloud_cover_percent == Decimal("50")
    assert observations[0].source == "OPEN_METEO_ARCHIVE"
    # Dia sem valor do satélite fica com o arquivo e diz isso.
    assert observations[1].irradiation_kwh_m2 == Decimal("6")
    assert observations[1].irradiation_source == "OPEN_METEO_ARCHIVE"


@pytest.mark.asyncio
async def test_satellite_failure_keeps_the_archive_sun() -> None:
    sleep = _SleepSpy()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "satellite.example":
            return httpx.Response(503)
        return httpx.Response(200, json=_archive_payload([18.0, 21.6]))

    observations = await _collect(handler, sleep=sleep)

    assert [item.irradiation_kwh_m2 for item in observations] == [Decimal("5"), Decimal("6")]
    assert {item.irradiation_source for item in observations} == {"OPEN_METEO_ARCHIVE"}
    assert len(sleep.calls) == 2  # retentou o satélite antes de desistir


@pytest.mark.asyncio
async def test_satellite_with_an_unexpected_unit_is_ignored() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "satellite.example":
            return httpx.Response(
                200, json=_satellite_payload(["2026-12-10"], [7.0], unit="kWh/m²")
            )
        return httpx.Response(200, json=_archive_payload([18.0]))

    observations = await _collect(handler, days=1)

    assert observations[0].irradiation_kwh_m2 == Decimal("5")
    assert observations[0].irradiation_source == "OPEN_METEO_ARCHIVE"


@pytest.mark.asyncio
async def test_satellite_fills_a_day_the_archive_has_not_published_yet() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "satellite.example":
            return httpx.Response(
                200,
                json=_satellite_payload(
                    ["2026-12-10", "2026-12-11", "2026-12-12"], [18.0, 21.6, 14.4]
                ),
            )
        # O arquivo atrasa: o dia 11 vem sem sol e o dia 12 nem aparece.
        return httpx.Response(200, json=_archive_payload([18.0, None]))

    observations = await _collect(handler, days=3)

    by_day = {item.observation_date: item for item in observations}
    assert by_day[date(2026, 12, 11)].irradiation_kwh_m2 == Decimal("6")
    assert by_day[date(2026, 12, 11)].irradiation_source == "OPEN_METEO_SATELLITE"
    assert by_day[date(2026, 12, 11)].cloud_cover_percent == Decimal("50")
    assert by_day[date(2026, 12, 12)].irradiation_kwh_m2 == Decimal("4")
    assert by_day[date(2026, 12, 12)].cloud_cover_percent is None
    assert by_day[date(2026, 12, 12)].source == "OPEN_METEO_ARCHIVE"


@pytest.mark.asyncio
async def test_implausible_satellite_day_falls_back_to_the_archive() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "satellite.example":
            return httpx.Response(
                200, json=_satellite_payload(["2026-12-10", "2026-12-11"], [-3.0, 90.0])
            )
        return httpx.Response(200, json=_archive_payload([18.0, 21.6]))

    observations = await _collect(handler)

    assert [item.irradiation_kwh_m2 for item in observations] == [Decimal("5"), Decimal("6")]
    assert {item.irradiation_source for item in observations} == {"OPEN_METEO_ARCHIVE"}


@pytest.mark.asyncio
async def test_satellite_is_not_called_when_disabled() -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(200, json=_archive_payload([18.0]))

    observations = await _collect(handler, satellite=False, days=1)

    assert hosts == ["weather.example"]
    assert observations[0].irradiation_source == "OPEN_METEO_ARCHIVE"
