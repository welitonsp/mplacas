"""E-06: recálculo do histórico em blocos, sem coleta e sem alerta."""

from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace

from mplacas.orchestration import history_recalculation as job


class _FakeSession:
    def __init__(self, commits: list[str]) -> None:
        self._commits = commits

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def commit(self) -> None:
        self._commits.append("commit")


def _summary() -> SimpleNamespace:
    counts = SimpleNamespace(inserted=1, updated=0, unchanged=0, skipped=0)
    return SimpleNamespace(
        performance=counts, seasonal_baseline=counts, loss_taxonomy=counts
    )


async def test_recalculates_each_plant_in_calendar_chunks(monkeypatch) -> None:
    calls: list[tuple[uuid.UUID, date, int]] = []
    commits: list[str] = []

    async def fake_recalculate(_session, *, plant_id, target_date, window_days):
        calls.append((plant_id, target_date, window_days))
        return _summary()

    async def fake_context(_session) -> None:
        return None

    monkeypatch.setattr(job, "SessionFactory", lambda: _FakeSession(commits))
    monkeypatch.setattr(job, "set_platform_context", fake_context)
    monkeypatch.setattr(job, "recalculate_trailing_window", fake_recalculate)
    first, second = uuid.uuid4(), uuid.uuid4()

    failures = await job.run_history_recalculation(
        start=date(2026, 1, 1),
        end=date(2026, 2, 15),
        plants=[(first, "A"), (second, "B")],
    )

    assert failures == []
    # 46 dias: um bloco de 31 (1/jan a 31/jan) e um de 15 (1/fev a 15/fev).
    assert calls == [
        (first, date(2026, 2, 1), 31),
        (first, date(2026, 2, 16), 15),
        (second, date(2026, 2, 1), 31),
        (second, date(2026, 2, 16), 15),
    ]
    assert len(commits) == 4


async def test_a_failed_chunk_stops_that_plant_and_keeps_the_others(monkeypatch) -> None:
    broken, healthy = uuid.uuid4(), uuid.uuid4()
    calls: list[uuid.UUID] = []

    async def fake_recalculate(_session, *, plant_id, target_date, window_days):
        calls.append(plant_id)
        if plant_id == broken:
            raise RuntimeError("falha")
        return _summary()

    async def fake_context(_session) -> None:
        return None

    monkeypatch.setattr(job, "SessionFactory", lambda: _FakeSession([]))
    monkeypatch.setattr(job, "set_platform_context", fake_context)
    monkeypatch.setattr(job, "recalculate_trailing_window", fake_recalculate)

    failures = await job.run_history_recalculation(
        start=date(2026, 1, 1),
        end=date(2026, 2, 15),
        plants=[(broken, "A"), (healthy, "B")],
    )

    assert failures == [f"{broken} 2026-01-01..2026-02-15"]
    assert calls == [broken, healthy, healthy]
