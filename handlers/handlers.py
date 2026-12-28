from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from telegram.error import BadRequest, NetworkError

from ..constructors import construct_registered
from ..controller.protocols import HandlerProtocol
from .commandregistry import get_command_handler
from ..tg.view import MessageView

if TYPE_CHECKING:
    from telegram import Update

logger = logging.getLogger(__name__)


def _parse_callback(callback_data: str | None) -> tuple[str, int, str, list[str], str | None]:
    if not isinstance(callback_data, str):
        raise ValueError("Missing callback data")
    parts = callback_data.split("|")
    if len(parts) < 3:
        logger.warning("Invalid callback data format")
        raise ValueError("Invalid callback data format")
    flow_kind = parts[0]
    if flow_kind not in ("card", "chat"):
        raise ValueError("Invalid callback flow kind")
    identity = parts[1].split("~")
    if len(identity) > 2 or (len(identity) == 2 and (
        len(identity[1]) != 8 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in identity[1])
    )):
        raise ValueError("Invalid callback render identity")
    try:
        flow_id = int(identity[0])
    except ValueError as exc:
        logger.warning("Invalid callback flow id")
        raise ValueError("Invalid callback flow id") from exc
    callback = parts[2]
    args = parts[3:]
    return flow_kind, flow_id, callback, args, identity[1] if len(identity) == 2 else None


def parse_callback_data(callback_data: str | None) -> tuple[str, int, str, list[str]]:
    # Keep the public parser's original return shape for existing callers.
    kind, flow_id, callback, args, _ = _parse_callback(callback_data)
    return kind, flow_id, callback, args


async def _render_flow(scope, flow, view: MessageView | None) -> None:
    if view is None:
        logger.debug("Skipping flow render (flow_id=%s, flow_kind=%s)", flow.id, flow.flow_kind)
        return
    payload = flow.render_payload(view)
    if flow.menu_message_id is None:
        logger.debug("Sending flow menu (flow_id=%s, chat_id=%s)", flow.id, flow.chat_id)
        message_id = await scope.tg.send_message(chat_id=flow.chat_id, content=payload)
    else:
        logger.debug(
            "Editing flow menu (flow_id=%s, chat_id=%s, message_id=%s)",
            flow.id,
            flow.chat_id,
            flow.menu_message_id,
        )
        message_id = await scope.tg.edit_message(
            chat_id=flow.chat_id,
            message_id=flow.menu_message_id,
            content=payload,
        )

    flow.menu_message_id = message_id


async def _finish_flow(scope, flow, flow_kind: str) -> None:
    if flow.result.finished:
        return
    if not flow.result.skip_render:
        view = await flow.get_menu()
        if flow.result.finished:
            return
        if view is None:
            await flow._remove_menu()
            flow.render_id = None
        else:
            await _render_flow(scope, flow, view)

    # Menu generation can change state or context even when Telegram edits
    # the existing message in place.
    if flow_kind == "card":
        await scope.flows.save_card_flow(flow)
    else:
        await scope.flows.save_chat_flow(flow)


class FlowCallbackHandler(HandlerProtocol):
    async def _answer(self, scope, callback_id: str, **options) -> None:
        try:
            await scope.tg.answer_callback(callback_id, **options)
        except BadRequest as exc:
            # An expired acknowledgement cannot undo work already performed
            # by the handler (e.g. deleting a Telegram message).
            if not str(exc).casefold().startswith("query is too old"):
                raise
            logger.info("Callback expired before it could be answered")
        except NetworkError:
            # A failed acknowledgement must not roll back completed business work.
            logger.warning("Callback acknowledgement failed due to a network error")

    async def _answer_inactive(self, scope, callback_id: str) -> None:
        await self._answer(
            scope, callback_id,
            text="This menu is no longer active. Send /start.",
            show_alert=True,
        )

    async def handle(self, scope, update: "Update") -> None:
        cq = update.callback_query
        callback_id = cq.id
        chat_id = getattr(cq.message, "chat_id", None)
        message_id = getattr(cq.message, "message_id", None)
        if chat_id is None or message_id is None:
            await self._answer_inactive(scope, callback_id)
            return

        try:
            flow_kind, flow_id, callback, args, render_id = _parse_callback(cq.data)
        except ValueError:
            await self._answer_inactive(scope, callback_id)
            return
        logger.info(
            "Handling callback (chat_id=%s, flow_kind=%s, flow_id=%s, callback=%s)",
            chat_id,
            flow_kind,
            flow_id,
            callback,
        )

        if flow_kind == "card":
            flow = await scope.flows.load_card_by_id(flow_id)
        else:
            flow = await scope.flows.load_chat_flow_by_id(flow_id)

        if (flow is None or flow.chat_id != chat_id or flow.menu_message_id != message_id
                or getattr(flow, "render_id", None) != render_id):
            logger.info(
                "Inactive callback menu (chat_id=%s, flow_kind=%s, flow_id=%s)",
                chat_id,
                flow_kind,
                flow_id,
            )
            await self._answer_inactive(scope, callback_id)
            return

        flow.callback_user = cq.from_user
        flow.callback_user_id = getattr(cq.from_user, "id", None)
        await flow.handle_callback(callback, *args)

        ans = flow.result.callback_answer
        if ans is None:
            await self._answer(scope, callback_id)
        else:
            await self._answer(scope, callback_id, text=ans.text, show_alert=ans.show_alert)

        await _finish_flow(scope, flow, flow_kind)


class FlowMessageHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        msg = update.message
        chat_id = msg.chat_id

        flow = await scope.flows.load_chat_flow(chat_id=chat_id)
        if flow is None:
            logger.debug("No active chat flow (chat_id=%s)", chat_id)
            return

        logger.info("Handling flow message (chat_id=%s, flow_id=%s)", chat_id, flow.id)
        await flow.handle_message(msg)

        await _finish_flow(scope, flow, "chat")


class CommandHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        text = update.message.text or ""
        parts = text.lstrip("/").split()
        if not parts:
            logger.debug("Empty command message")
            return
        command, addressed, recipient = parts[0].partition("@")
        if addressed:
            try:
                username = update.message.get_bot().username
            except (AttributeError, RuntimeError):
                logger.debug("Cannot determine bot username for addressed command")
                return
            if not username or recipient.casefold() != username.casefold():
                return
        args = parts[1:]
        chat_id = update.message.chat_id

        handler_cls = get_command_handler(command)
        if handler_cls is None:
            logger.info("Unknown command '%s' (chat_id=%s)", command, chat_id)
            return

        logger.info("Handling command '%s' (chat_id=%s)", command, chat_id)
        handler = construct_registered(handler_cls, (), (scope,))
        await handler.handle_command(scope, update, args)


class UnsupportedHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        logger.debug("Unsupported update ignored")
        return


class NoopDefaultMessageHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        logger.debug("Noop message handler ignored update")
        return
