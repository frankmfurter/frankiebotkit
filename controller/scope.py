from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol, TYPE_CHECKING

from ..hooks import AppHooks

if TYPE_CHECKING:
    from .protocols import FlowManagerProtocol, TelegramGatewayProtocol
    from ..db.uow import UnitOfWork
    from ..services.factory import Services

logger = logging.getLogger(__name__)


class Session(Protocol): ...
class Update(Protocol): ...

@dataclass
class Scope:
    db: Session
    uow: "UnitOfWork"
    services: "Services"
    tg: "TelegramGatewayProtocol"
    flows: "FlowManagerProtocol"

    @property
    def flow(self) -> "FlowManagerProtocol":
        return self.flows


class ScopeFactory:
    def __init__(self, db_session_factory, hooks: AppHooks):
        self._db_session_factory = db_session_factory
        self._hooks = hooks


    async def open(self) -> Scope:
        db = await self._db_session_factory()
        uow = self._hooks.uow_factory(db)
        tg = self._hooks.telegram_gateway_factory(db=db)
        services = self._hooks.services_factory(uow=uow)
        flow_ops = self._hooks.flow_ops_factory(uow=uow, tg=tg)
        scope = Scope(db=db, uow=uow, services=services, tg=tg, flows=flow_ops)
        if hasattr(flow_ops, "bind_scope"):
            flow_ops.bind_scope(scope)
        return scope

    async def close_ok(self, scope: Scope) -> None:
        await scope.uow.commit()
        await scope.db.close()

    async def close_err(self, scope: Scope, exc: Exception) -> None:
        await scope.uow.rollback()
        await scope.db.close()
