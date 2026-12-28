from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

from .controller.protocols import FlowManagerProtocol, HandlerProtocol, TelegramGatewayProtocol
from .db.uow import UnitOfWork
from .handlers.handlers import NoopDefaultMessageHandler
from .services.factory import Services
from .tg.factory import is_default_ptb_gateway_factory, ptb_gateway_factory

logger = logging.getLogger(__name__)

ServicesFactory = Callable[[UnitOfWork], object]
TelegramGatewayFactory = Callable[..., TelegramGatewayProtocol]
FlowOpsFactory = Callable[..., FlowManagerProtocol]
DefaultMessageHandlerFactory = Callable[[], HandlerProtocol]
UowFactory = Callable[[object], UnitOfWork]


def default_services_factory(uow: UnitOfWork) -> Services:
    return Services(uow)


def default_flow_ops_factory(uow: UnitOfWork, tg: TelegramGatewayProtocol) -> "FlowManager":
    from .flows.manager import FlowManager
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
    uses_default_telegram_gateway: bool = field(init=False)

    def __post_init__(self) -> None:
        # dataclasses.replace passes init fields from the original instance.
        # Rebuild a generated factory so it closes over the replacement bot.
        default_gateway = (self.telegram_gateway_factory is None
                           or is_default_ptb_gateway_factory(self.telegram_gateway_factory))
        object.__setattr__(self, "uses_default_telegram_gateway", default_gateway)
        if not default_gateway:
            logger.debug("Using custom telegram gateway factory")
            return
        if self.bot is None:
            raise ValueError("AppHooks requires bot when telegram_gateway_factory is not provided")
        logger.debug("Using PTB telegram gateway factory")
        object.__setattr__(self, "telegram_gateway_factory", ptb_gateway_factory(self.bot))
