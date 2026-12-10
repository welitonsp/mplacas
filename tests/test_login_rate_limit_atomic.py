from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mplacas.auth.db_models import LoginRateLimitRecord
from mplacas.auth.session_service import LoginRateLimitService


@pytest.mark.parametrize(
    "backend",
    ["sqlite", pytest.param("postgresql", marks=pytest.mark.postgres_integration)],
)
@pytest.mark.asyncio
async def test_parallel_failures_preserve_every_increment(backend, tmp_path) -> None:
    if backend == "postgresql":
        url = os.getenv("MPLACAS_TEST_POSTGRES_URL")
        if not url:
            pytest.skip("MPLACAS_TEST_POSTGRES_URL is not configured")
    else:
        url = f"sqlite+aiosqlite:///{tmp_path / 'rate-limit.db'}"

    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    key = f"test:{uuid.uuid4().hex}"
    try:
        if backend == "sqlite":
            async with engine.begin() as connection:
                await connection.run_sync(LoginRateLimitRecord.__table__.create)

        start = asyncio.Event()

        async def failure() -> None:
            async with factory() as session:
                await start.wait()
                await LoginRateLimitService(session).record_failure(
                    key, max_attempts=5, window_seconds=900, lockout_seconds=900
                )
                await session.commit()

        tasks = [asyncio.create_task(failure()) for _ in range(12)]
        start.set()
        await asyncio.gather(*tasks)
        async with factory() as session:
            record = await session.get(LoginRateLimitRecord, key)
            assert record is not None
            assert record.attempt_count == 12
            assert await LoginRateLimitService(session).is_locked(key)
    finally:
        try:
            async with factory() as session:
                await LoginRateLimitService(session).clear(key)
                await session.commit()
        finally:
            await engine.dispose()


@pytest.mark.asyncio
async def test_window_reset_does_not_remove_an_active_lock(tmp_path) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'window.db'}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(UTC)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(LoginRateLimitRecord.__table__.create)
        async with factory() as session:
            session.add_all([
                LoginRateLimitRecord(
                    key="expired-window", attempt_count=4,
                    first_attempt_at=now - timedelta(hours=1),
                ),
                LoginRateLimitRecord(
                    key="active-lock", attempt_count=5,
                    first_attempt_at=now - timedelta(hours=1),
                    locked_until=now + timedelta(hours=1),
                ),
            ])
            await session.commit()
        async with factory() as session:
            service = LoginRateLimitService(session)
            for key in ("expired-window", "active-lock"):
                await service.record_failure(
                    key, max_attempts=5, window_seconds=60, lockout_seconds=60
                )
            await session.commit()
        async with factory() as session:
            reset = await session.get(LoginRateLimitRecord, "expired-window")
            locked = await session.get(LoginRateLimitRecord, "active-lock")
            assert reset is not None and reset.attempt_count == 1
            assert reset.locked_until is None
            assert locked is not None and locked.attempt_count == 6
            assert await LoginRateLimitService(session).is_locked("active-lock")
    finally:
        await engine.dispose()
