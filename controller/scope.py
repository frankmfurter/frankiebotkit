from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Protocol, TYPE_CHECKING

from ..hooks import AppHooks
from ..db.sqlite_scopes import acquire_sqlite_scope

if TYPE_CHECKING:
    from .protocols import FlowManagerProtocol, TelegramGatewayProtocol
    from ..db.uow import UnitOfWork
    from ..services.factory import Services

logger = logging.getLogger(__name__)


async def _await_cleanup(
    awaitable: Awaitable[None],
    *,
    propagate_cancellation: bool = True,
) -> None:
    """Finish cleanup despite cancellation, then optionally restore cancellation."""
    cleanup_task = asyncio.ensure_future(awaitable)
    cancellation: asyncio.CancelledError | None = None

    while True:
        try:
            await asyncio.shield(cleanup_task)
        except asyncio.CancelledError as exc:
            if cancellation is None:
                cancellation = exc
            if cleanup_task.done():
                break
        else:
            break

    cleanup_task.result()
    if cancellation is not None and propagate_cancellation:
        raise cancellation


def _build_services(factory, uow):
    # Select the calling convention before invoking the factory. A TypeError
    # raised by the factory itself must propagate without a second invocation.
    factory_signature = inspect.signature(factory)
    try:
        factory_signature.bind(uow)
    except TypeError:
        factory_signature.bind(uow=uow)
        return factory(uow=uow)
    return factory(uow)


class Session(Protocol): ...
class Update(Protocol): ...

@dataclass
class Scope:
    db: Session
    uow: "UnitOfWork"
    services: "Services"
    tg: "TelegramGatewayProtocol"
    flows: "FlowManagerProtocol"
    _connection_gate: object | None = field(default=None, repr=False)

    @property
    def flow(self) -> "FlowManagerProtocol":
        return self.flows


class ScopeFactory:
    def __init__(self, db_session_factory, hooks: AppHooks):
        self._db_session_factory = db_session_factory
        self._hooks = hooks

    async def open(self, *, skip_locked: bool = False) -> Scope:
        db = await self._db_session_factory()
        gate = None
        try:
            gate = await acquire_sqlite_scope(db, skip_locked=skip_locked)
            uow = self._hooks.uow_factory(db)
            tg = self._hooks.telegram_gateway_factory(db=db)
            services = _build_services(self._hooks.services_factory, uow)
            flow_ops = self._hooks.flow_ops_factory(uow=uow, tg=tg)
            scope = Scope(db=db, uow=uow, services=services, tg=tg, flows=flow_ops, _connection_gate=gate)
            if hasattr(flow_ops, "bind_scope"):
                flow_ops.bind_scope(scope)
            return scope
        except BaseException:
            try:
                await _await_cleanup(db.close(), propagate_cancellation=False)
            except BaseException:
                logger.exception("Failed to close DB session after scope construction failed")
            finally:
                if gate is not None:
                    gate.release()
            raise

    @asynccontextmanager
    async def transaction(self, *, skip_locked: bool = False) -> AsyncIterator[Scope]:
        """Open a scope, commit on success, and roll back on any failure."""
        scope = await self.open(skip_locked=True) if skip_locked else await self.open()
        try:
            yield scope
        except BaseException as exc:
            await self.close_err(scope, exc)
            raise
        else:
            await self.close_ok(scope)

    async def close_ok(self, scope: Scope) -> None:
        try:
            await scope.uow.commit()
        except BaseException as exc:
            await self.close_err(scope, exc)
            raise
        try:
            await _await_cleanup(scope.db.close())
        finally:
            self._release_gate(scope)

    async def close_err(self, scope: Scope, exc: BaseException) -> None:
        try:
            await _await_cleanup(scope.uow.rollback(), propagate_cancellation=False)
        except BaseException:
            logger.exception(
                "Failed to roll back scope while handling %s",
                type(exc).__name__,
            )
        try:
            await _await_cleanup(scope.db.close(), propagate_cancellation=False)
        except BaseException:
            logger.exception(
                "Failed to close DB session while handling %s",
                type(exc).__name__,
            )
        finally:
            self._release_gate(scope)

    @staticmethod
    def _release_gate(scope: Scope) -> None:
        if scope._connection_gate is not None:
            scope._connection_gate.release()
            scope._connection_gate = None


@asynccontextmanager
async def managed_scope(factory: ScopeFactory, *, skip_locked: bool = False) -> AsyncIterator[Scope]:
    # New factories manage their own transaction. Older injected factories
    # may expose only open/close_ok/close_err, without a skip_locked argument.
    transaction = getattr(factory, "transaction", None)
    if transaction is not None:
        can_skip = (
            skip_locked and isinstance(factory, ScopeFactory)
            and "skip_locked" in inspect.signature(factory.open).parameters
            and "skip_locked" in inspect.signature(transaction).parameters
        )
        async with (transaction(skip_locked=True) if can_skip else transaction()) as scope:
            yield scope
        return

    scope = await factory.open()
    try:
        yield scope
        await factory.close_ok(scope)
    except BaseException as exc:
        # Cancellation must release the transaction and propagate to the caller.
        try:
            await factory.close_err(scope, exc)
        except Exception:
            logger.exception("Failed to clean up scope")
        raise
