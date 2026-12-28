from __future__ import annotations

import logging
from typing import Protocol

logger = logging.getLogger(__name__)

class CommandHandlerProtocol(Protocol):
    async def handle_command(self, scope, update, args) -> None: ...


_command_registry: dict[str, type[CommandHandlerProtocol]] = {}


def command_handler(command: str):
    command = command.casefold()

    def decorator(handler_cls: type[CommandHandlerProtocol]):
        existing = _command_registry.get(command)
        if existing and existing is not handler_cls:
            raise RuntimeError(
                f"Duplicate command handler for '{command}': {existing} vs {handler_cls}"
            )
        _command_registry[command] = handler_cls
        logger.debug("Registered command handler '%s' -> %s", command, handler_cls)
        return handler_cls

    return decorator


def get_command_handler(command: str) -> type[CommandHandlerProtocol] | None:
    return _command_registry.get(command.casefold())
