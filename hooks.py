from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

from .controller.protocols import FlowManagerProtocol, HandlerProtocol, TelegramGatewayProtocol
from .db.uow import UnitOfWork
from .handlers.handlers import NoopDefaultMessageHandler
from .services.factory import Services
from .tg.factory import ptb_gateway_factory

logger = logging.getLogger(__name__)

ServicesFactory = Callable[[UnitOfWork], object]
TelegramGatewayFactory = Callable[..., TelegramGatewayProtocol]
FlowOpsFactory = Callable[..., FlowManagerProtocol]
DefaultMessageHandlerFactory = Callable[[], HandlerProtocol]
UowFactory = Callable[[object], UnitOfWork]


def default_services_factory(uow: UnitOfWork) -> Services:
    return Services(uow)


def default_flow_ops_factory(uow: UnitOfWork, tg: TelegramGatewayProtocol) -> "FlowManager":
    from frankiebotkit.flows.manager import FlowManager
    return FlowManager(uow=uow, tg=tg)


def default_uow_factory(db) -> UnitOfWork:
    return UnitOfWork(db)


@dataclass(frozen=True)
class AppHooks:
    telegram_gateway_factory: TelegramGatewayFactory | None = None
    services_factory: ServicesFactory = default_services_factory
    flow_ops_factory: FlowOpsFactory = default_flow_ops_factory
    uow_factory: UowFactory = default_uow_factory
    default_message_handler_factory: DefaultMessageHandlerFactory = lambda: NoopDefaultMessageHandler()
    bot: object | None = None

    def __post_init__(self) -> None:
        if self.telegram_gateway_factory is not None:
            logger.debug("Using custom telegram gateway factory")
            return
        if self.bot is None:
            raise ValueError("AppHooks requires bot when telegram_gateway_factory is not provided")
        logger.debug("Using PTB telegram gateway factory")
        object.__setattr__(self, "telegram_gateway_factory", ptb_gateway_factory(self.bot))
