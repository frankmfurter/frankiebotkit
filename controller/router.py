
from __future__ import annotations

from hooks import AppHooks
from handlers.handlers import (
    FlowCallbackHandler,
    FlowMessageHandler,
    CommandHandler,
    UnsupportedHandler,
)


class Router:
    def __init__(self, hooks: AppHooks):
        self._hooks = hooks

    async def route(self, scope, update):
        if update.callback_query:
            return FlowCallbackHandler()

        if update.message and update.message.text and update.message.text.startswith("/"):
            return CommandHandler()

        if update.message and update.message.text:
            chat_id = update.message.chat_id

            if await scope.flows.has_active_chat_flow(chat_id=chat_id):
                return FlowMessageHandler()

            return self._hooks.default_message_handler_factory()

        return UnsupportedHandler()
