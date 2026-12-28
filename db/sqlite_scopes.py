"""Serialize managed sessions that share SQLite's single physical connection."""

import asyncio
import weakref

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import StaticPool


class SharedConnectionBusy(Exception):
    """A nonblocking scope could not acquire the shared SQLite connection."""


class _ConnectionGate:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.owner = None
        self.waiters = 0

    async def acquire(self, *, skip_locked: bool) -> None:
        task = asyncio.current_task()
        if self.lock.locked() or self.waiters:
            if skip_locked:
                raise SharedConnectionBusy
            if self.owner is task:
                raise RuntimeError("Nested scopes cannot share a SQLite connection")
        self.waiters += 1
        try:
            await self.lock.acquire()
        finally:
            self.waiters -= 1
        self.owner = task

    def release(self) -> None:
        self.owner = None
        self.lock.release()


_gates = weakref.WeakKeyDictionary()


async def acquire_sqlite_scope(session, *, skip_locked: bool = False):
    # Custom session implementations and non-SQLite engines retain their normal
    # behavior. StaticPool is the only SQLite pool that shares one connection.
    if not isinstance(session, AsyncSession):
        return None
    engine = session.get_bind().engine
    if engine.dialect.name != "sqlite" or not isinstance(engine.pool, StaticPool):
        return None
    gate = _gates.setdefault(engine.pool, _ConnectionGate())
    await gate.acquire(skip_locked=skip_locked)
    return gate
