from __future__ import annotations

import asyncio
import threading

import pytest

from mplacas.auth import password, service
from mplacas.credentials.db_models import OperationalUserRecord


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["hash", "verify", "unknown"])
async def test_password_work_does_not_block_event_loop(monkeypatch, operation) -> None:
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    started = asyncio.Event()
    release = threading.Event()
    worker_threads = []
    hashes = []

    def fake_hash(raw: str) -> str:
        worker_threads.append(threading.get_ident())
        loop.call_soon_threadsafe(started.set)
        assert release.wait(timeout=5)
        return "encoded"

    def fake_verify(raw: str, encoded: str) -> bool:
        hashes.append(encoded)
        fake_hash(raw)
        return True

    monkeypatch.setattr(password, "hash_password", fake_hash)
    monkeypatch.setattr(service, "verify_password", fake_verify)
    if operation == "hash":
        task = asyncio.create_task(password.hash_password_async("synthetic-password"))
    else:
        user = OperationalUserRecord(password_hash="encoded") if operation == "verify" else None
        task = asyncio.create_task(
            service.verify_candidate_password(supplied_password="synthetic-password", user=user)
        )
    try:
        await asyncio.wait_for(started.wait(), timeout=3)
        assert not task.done()
        assert len(worker_threads) == 1
        assert worker_threads[0] != loop_thread
    finally:
        release.set()
    result = await asyncio.wait_for(task, timeout=3)
    if operation == "hash":
        assert result == "encoded"
    elif operation == "verify":
        assert result is True
        assert hashes == ["encoded"]
    else:
        assert result is False
        assert hashes == [service.DUMMY_PASSWORD_HASH]


@pytest.mark.asyncio
async def test_cancelled_password_work_does_not_release_running_worker() -> None:
    loop = asyncio.get_running_loop()
    first_started = asyncio.Event()
    second_started = asyncio.Event()
    release = threading.Event()
    order = []

    def work(label: str) -> str:
        order.append(label + ":start")
        if label == "first":
            loop.call_soon_threadsafe(first_started.set)
            assert release.wait(timeout=5)
        else:
            loop.call_soon_threadsafe(second_started.set)
        order.append(label + ":end")
        return label

    first = asyncio.create_task(password.run_password_work(work, "first"))
    second = None
    try:
        await asyncio.wait_for(first_started.wait(), timeout=3)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(password.run_password_work(work, "second"))
        await asyncio.sleep(0)
        assert not second_started.is_set()
    finally:
        release.set()
    assert second is not None
    assert await asyncio.wait_for(second, timeout=3) == "second"
    assert order == ["first:start", "first:end", "second:start", "second:end"]


@pytest.mark.asyncio
async def test_real_argon2_roundtrip_off_loop() -> None:
    raw = "synthetic-password-for-test"
    encoded = await password.hash_password_async(raw)
    assert encoded.startswith("$argon2id$")
    assert await password.run_password_work(password.verify_password, raw, encoded)
    assert not await password.run_password_work(password.verify_password, "wrong", encoded)


@pytest.mark.asyncio
async def test_password_queue_rejects_fifth_operation_and_recovers() -> None:
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()

    def work(raw: str) -> str:
        loop.call_soon_threadsafe(started.set)
        assert release.wait(timeout=5)
        return raw

    tasks = [asyncio.create_task(password.run_password_work(work, "first"))]
    try:
        await asyncio.wait_for(started.wait(), timeout=3)
        tasks.extend(
            asyncio.create_task(password.run_password_work(work, str(i))) for i in range(3)
        )
        await asyncio.sleep(0)
        with pytest.raises(password.PasswordWorkBusy):
            await password.run_password_work(work, "overflow")
    finally:
        release.set()
        await asyncio.gather(*tasks)
    assert await password.run_password_work(work, "recovered") == "recovered"
