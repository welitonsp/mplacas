"""Sonda da curva do dia (item 3): só forma da resposta, nunca valores nem serial."""

from __future__ import annotations

import json
import logging
from datetime import date
from types import SimpleNamespace

import httpx
import pytest

from mplacas.jobs.day_curve_probe import describe_day_curve, run_day_curve_probe
from mplacas.jobs.public_log import OperatorError
from mplacas.providers.nepviewer.client import NepViewerClient


def _five_minute_day() -> dict[str, object]:
    labels = [f"{h:02d}:{m:02d}" for h in range(5, 19) for m in range(0, 60, 5)]
    values = [None if i < 3 else round(i * 1.7, 1) for i in range(len(labels))]
    return {
        "xAxisData": labels,
        "series": [{"name": "Production", "data": values}],
        "weatherSeries": [],
    }


def test_describe_reports_step_and_counts_without_values() -> None:
    lines = describe_day_curve(_five_minute_day())
    text = "\n".join(lines)
    assert "horários: 168 (molde 99:99)" in text
    assert "de 05:00 a 18:55" in text
    assert "passo em minutos: mediana 5, menor 5, maior 5, distintos [5]" in text
    assert "série 0 (Production): 168 valores, 165 preenchidos, 165 acima de zero" in text
    # nenhum valor de potência aparece
    assert "285.6" not in text and "1.7" not in text


def test_describe_survives_unexpected_shapes() -> None:
    assert describe_day_curve([1, 2]) == ["resposta: list, não é objeto"]
    lines = describe_day_curve({"foo": 1})
    assert lines == ["chaves: foo", "xAxisData: ausente", "series: ausente"]
    lines = describe_day_curve(
        {"xAxisData": ["2026-12-14 06:00:00", "2026-12-14 06:10:00"], "series": ["x"]}
    )
    assert "horários: 2 (molde 9999-99-99 99:99:99)" in lines
    assert "passo em minutos: mediana 10, menor 10, maior 10, distintos [10]" in lines
    assert "série 0: str" in lines


@pytest.mark.asyncio
async def test_client_requests_day_curve_with_types_1() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/sign-in"):
            return httpx.Response(200, json={"data": {"tokenInfo": {"token": "t"}}})
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"data": _five_minute_day()})

    async with NepViewerClient(
        account="user@example.com", password="secret", transport=httpx.MockTransport(handler)
    ) as client:
        data = await client.get_day_power_curve_raw("SN1", date(2026, 12, 14))

    assert seen == [
        {
            "sn": "SN1",
            "types": 1,
            "date": "2026-12-14",
            "minInterval": 1,
            "lines": ["Production"],
            "weatherHours": False,
        }
    ]
    assert len(data["xAxisData"]) == 168


class _Session:
    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class _FakeClient:
    def __init__(self, fail_curve: bool = False) -> None:
        self.closed = False
        self.fail_curve = fail_curve

    async def list_devices(self) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(serial_number="SECRET-SN-1"),
            SimpleNamespace(serial_number="SECRET-SN-2"),
        ]

    async def get_day_power_curve_raw(self, serial: str, day: date) -> dict[str, object]:
        if self.fail_curve and serial.endswith("2"):
            raise RuntimeError("boom SECRET-SN-2")
        return _five_minute_day()

    async def aclose(self) -> None:
        self.closed = True


def _patch_accounts(monkeypatch: pytest.MonkeyPatch, providers: list[str]) -> None:
    records = [SimpleNamespace(provider=p) for p in providers]

    class _Service:
        def __init__(self, *_: object) -> None:
            pass

        async def list_active(self) -> list[SimpleNamespace]:
            return records

        def open(self, record: SimpleNamespace) -> SimpleNamespace:
            return SimpleNamespace(login="dono@example.com", password="senha-secreta")

    monkeypatch.setattr("mplacas.providers.accounts.ProviderAccountService", _Service)
    monkeypatch.setattr("mplacas.core.secret_box.secret_box_from_settings", lambda: object())


async def _noop(_: object) -> None:
    return None


@pytest.mark.asyncio
async def test_probe_prints_only_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_accounts(monkeypatch, ["NEPVIEWER"])
    client = _FakeClient(fail_curve=True)
    built: list[dict[str, object]] = []

    def build_client(provider: str, **kwargs: object) -> _FakeClient:
        built.append({"provider": provider, **kwargs})
        return client

    text = await run_day_curve_probe(
        day=date(2026, 12, 14),
        SessionFactory=lambda: _Session(),  # type: ignore[arg-type,return-value]
        set_platform_context=_noop,  # type: ignore[arg-type]
        build_client=build_client,
        logger=logging.getLogger("test"),
    )

    assert built[0]["provider"] == "NEPVIEWER"
    assert client.closed
    assert "usina 1: 2 inversor(es)" in text
    assert "inversor 1:" in text
    assert "inversor 2: falhou (RuntimeError)" in text
    assert "passo em minutos: mediana 5" in text
    for secret in ("SECRET-SN", "dono@example.com", "senha-secreta", "boom"):
        assert secret not in text


@pytest.mark.asyncio
async def test_probe_without_nep_connection_is_an_operator_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_accounts(monkeypatch, [])
    with pytest.raises(OperatorError):
        await run_day_curve_probe(
            day=date(2026, 12, 14),
            SessionFactory=lambda: _Session(),  # type: ignore[arg-type,return-value]
            set_platform_context=_noop,  # type: ignore[arg-type]
            build_client=lambda *a, **k: _FakeClient(),
            logger=logging.getLogger("test"),
        )


def test_cli_exposes_probe_command() -> None:
    from mplacas import cloud_jobs

    args = cloud_jobs._build_parser().parse_args(["probe-day-curve", "--date", "2026-12-14"])
    assert args.date == "2026-12-14"
    assert args.handler.__name__ == "_handle_probe_day_curve"
