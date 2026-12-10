from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from typing import TypeVar

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError

# Single instance — PasswordHasher is thread-safe and holds the param config.
_hasher = PasswordHasher()
# Dedicated executor: Argon2 is memory-hard. One operation per API process
# bounds concurrent allocations on the free Render instance. Cancellation of
# an awaiting request cannot start another operation while the worker is busy.
_PASSWORD_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mplacas-argon2")
_T = TypeVar("_T")
# At most one running and three queued operations per API process.
_PASSWORD_SLOTS = BoundedSemaphore(4)


class PasswordWorkBusy(Exception):
    """The bounded password executor cannot admit more work."""


def hash_password(raw: str) -> str:
    """Return an argon2id encoded hash of *raw*."""
    return _hasher.hash(raw)


def verify_password(raw: str, encoded: str) -> bool:
    """Return True if *raw* matches *encoded*, False otherwise. Never raises."""
    try:
        return _hasher.verify(encoded, raw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


async def run_password_work(operation: Callable[..., _T], *args: str) -> _T:
    """Offload pure password work, never a session or ORM object, from the event loop."""
    if not _PASSWORD_SLOTS.acquire(blocking=False):
        raise PasswordWorkBusy()
    try:
        future = _PASSWORD_EXECUTOR.submit(operation, *args)
    except BaseException:
        _PASSWORD_SLOTS.release()
        raise
    # Release only when the actual concurrent future finishes or is cancelled
    # before starting, not when the awaiting HTTP request is cancelled.
    future.add_done_callback(lambda _: _PASSWORD_SLOTS.release())
    return await asyncio.wrap_future(future)


async def hash_password_async(raw: str) -> str:
    return await run_password_work(hash_password, raw)
