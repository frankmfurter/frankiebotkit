from __future__ import annotations

from controller.protocols import HandlerFactoryProtocol, HandlerProtocol
from handlers.handlers import (
    FlowCallbackHandler,
    FlowMessageHandler,
    CommandHandler,
    UnsupportedHandler,
)


class DefaultHandlerFactory(HandlerFactoryProtocol):
    def __init__(self) -> None:
        pass

    def for_callback(self) -> HandlerProtocol:
        return FlowCallbackHandler()

    def for_command(self) -> HandlerProtocol:
        return CommandHandler()

    def for_message(self) -> HandlerProtocol:
        return FlowMessageHandler()

    def for_unsupported(self) -> HandlerProtocol:
        return UnsupportedHandler()
