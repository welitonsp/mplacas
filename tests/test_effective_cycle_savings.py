"""INT-AUD-2026-12 F-01/F-09: um ciclo por mês, o refaturamento mais recente vence."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from mplacas.intelligence.investor_service import effective_cycle_savings


def _snapshot(month: str, value: str | None, *, with_metric: bool = True) -> SimpleNamespace:
    metrics = (
        [SimpleNamespace(key="estimated_savings_brl", value="" if value is None else value)]
        if with_metric
        else []
    )
    return SimpleNamespace(report=SimpleNamespace(reference_month=month, metrics=metrics))


def _values(cycles) -> dict[str, Decimal | None]:
    return {cycle.reference_month: cycle.value for cycle in cycles}


def test_latest_rebilling_wins_whatever_its_value() -> None:
    cycles = effective_cycle_savings(
        [
            _snapshot("2024-02", "100"),
            _snapshot("2024-02", "120"),
            _snapshot("2024-03", "50"),
            _snapshot("2024-03", None),
        ],
        None,
    )
    assert _values(cycles) == {"2024-02": Decimal("120"), "2024-03": None}


def test_unreadable_values_become_none_and_commissioning_month_is_excluded() -> None:
    cycles = effective_cycle_savings(
        [
            _snapshot("2024-01", "999"),
            _snapshot("2024-02", "abc"),
            _snapshot("2024-03", "NaN"),
            _snapshot("2024-04", "-Infinity"),
            _snapshot("2024-05", None, with_metric=False),
            _snapshot("2024-06", "10.50"),
        ],
        "2024-01",
    )
    assert _values(cycles) == {
        "2024-02": None,
        "2024-03": None,
        "2024-04": None,
        "2024-05": None,
        "2024-06": Decimal("10.50"),
    }
    assert [cycle.reference_month for cycle in cycles] == sorted(_values(cycles))
