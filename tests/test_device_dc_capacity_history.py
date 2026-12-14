"""Histórico da potência DC por inversor (trocas datadas, só acrescenta)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from mplacas.db.dc_capacity_history import dc_capacity_on_day
from mplacas.db.models import DeviceDcCapacityChange

D = Decimal
A = uuid.uuid4()
B = uuid.uuid4()


def _change(
    device: uuid.UUID,
    day: date,
    previous: str | None,
    new: str | None,
    *,
    second: int = 0,
) -> DeviceDcCapacityChange:
    return DeviceDcCapacityChange(
        device_id=device,
        changed_on=day,
        previous_dc_capacity_kwp=None if previous is None else D(previous),
        new_dc_capacity_kwp=None if new is None else D(new),
        source="OWNER_SETTINGS",
        recorded_at=datetime(2026, 12, 14, 12, 0, second, tzinfo=UTC),
    )


def test_without_changes_the_current_capacity_holds() -> None:
    current = {A: D("5"), B: None}
    assert dc_capacity_on_day(current, [], date(2025, 1, 1)) == current


def test_each_day_gets_the_capacity_in_force() -> None:
    changes = [
        _change(A, date(2026, 12, 10), "3", "4"),
        _change(A, date(2026, 12, 14), "4", "5"),
        _change(B, date(2026, 12, 14), None, "2"),
    ]
    current = {A: D("5"), B: D("2")}

    def on(day: date) -> dict[uuid.UUID, Decimal | None]:
        return dc_capacity_on_day(current, changes, day)

    assert on(date(2026, 12, 9)) == {A: D("3"), B: None}
    # O valor novo vale a partir do dia da troca.
    assert on(date(2026, 12, 10)) == {A: D("4"), B: None}
    assert on(date(2026, 12, 13)) == {A: D("4"), B: None}
    assert on(date(2026, 12, 14)) == {A: D("5"), B: D("2")}


def test_two_changes_on_the_same_day_keep_the_value_before_the_first() -> None:
    changes = [
        _change(A, date(2026, 12, 14), "4", "4.5", second=1),
        _change(A, date(2026, 12, 14), "3", "4", second=0),
    ]
    assert dc_capacity_on_day({A: D("4.5")}, changes, date(2026, 12, 13)) == {A: D("3")}


def test_changes_of_other_devices_are_ignored() -> None:
    changes = [_change(B, date(2026, 12, 14), "1", "2")]
    assert dc_capacity_on_day({A: D("5")}, changes, date(2026, 1, 1)) == {A: D("5")}
