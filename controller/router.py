
from __future__ import annotations

import logging

from ..hooks import AppHooks
from ..handlers.handlers import (
    FlowCallbackHandler,
    FlowMessageHandler,
    CommandHandler,
    UnsupportedHandler,
)

logger = logging.getLogger(__name__)


def _is_chat_input(message) -> bool:
    # PTB's effective_attachment covers media, contacts, locations and polls.
    # Payment and invoice messages are service messages, not user input.
    if getattr(message, "successful_payment", None) or getattr(message, "invoice", None):
        return False
    return bool(
        message.text
        or getattr(message, "caption", None)
        or getattr(message, "effective_attachment", None)
        or getattr(message, "web_app_data", None)
    )


class Router:
    def __init__(self, hooks: AppHooks):
        self._hooks = hooks

    async def route(self, scope, update):
        if update.callback_query:
            logger.debug("Routing callback query")
            return FlowCallbackHandler()

        if update.message and update.message.text and update.message.text.startswith("/"):
            logger.debug("Routing command message")
            return CommandHandler()

        if update.message and _is_chat_input(update.message):
            chat_id = update.message.chat_id
            if await scope.flows.has_active_chat_flow(chat_id=chat_id):
                logger.debug("Routing to active chat flow (chat_id=%s)", chat_id)
                return FlowMessageHandler()
            if update.message.text:
                logger.debug("Routing to default message handler (chat_id=%s)", chat_id)
                return self._hooks.default_message_handler_factory()

        logger.debug("Routing to unsupported handler")
        return UnsupportedHandler()
