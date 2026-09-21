from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from ..controller.protocols import HandlerProtocol
from .commandregistry import get_command_handler
from ..tg.view import MessageView

if TYPE_CHECKING:
    from telegram import Update

logger = logging.getLogger(__name__)


def parse_callback_data(callback_data: str) -> tuple[str, int, str, list[str]]:
    parts = callback_data.split("|")
    if len(parts) < 3:
        logger.warning("Invalid callback data format")
        raise ValueError("Invalid callback data format")
    flow_kind = parts[0]
    try:
        flow_id = int(parts[1])
    except ValueError as exc:
        logger.warning("Invalid callback flow id")
        raise ValueError("Invalid callback flow id") from exc
    callback = parts[2]
    args = parts[3:]
    return flow_kind, flow_id, callback, args


async def _render_flow(scope, flow, view: MessageView | None) -> None:
    if view is None:
        logger.debug("Skipping flow render (flow_id=%s, flow_kind=%s)", flow.id, flow.flow_kind)
        return
    payload = view.to_payload(flow.flow_kind, flow.id)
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

    if message_id != flow.menu_message_id:
        flow.menu_message_id = message_id
        logger.info(
            "Flow menu message updated (flow_id=%s, flow_kind=%s, message_id=%s)",
            flow.id,
            flow.flow_kind,
            message_id,
        )
        if flow.flow_kind == "card":
            await scope.flows.save_card_flow(flow)
        else:
            await scope.flows.save_chat_flow(flow)


class FlowCallbackHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        cq = update.callback_query
        callback_id = cq.id
        callback_data = cq.data
        chat_id = getattr(getattr(cq, "message", None), "chat_id", None)

        flow_kind, flow_id, callback, args = parse_callback_data(callback_data)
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

        if flow is None:
            logger.info(
                "Callback flow not found (chat_id=%s, flow_kind=%s, flow_id=%s)",
                chat_id,
                flow_kind,
                flow_id,
            )
            await scope.tg.answer_callback(
                callback_id,
                text="This menu is no longer active. Send /start.",
                show_alert=True,
            )
            return

        flow.callback_user = cq.from_user
        flow.callback_user_id = getattr(cq.from_user, "id", None)
        await flow.handle_callback(callback, *args)

        ans = flow.result.callback_answer
        if ans is None:
            await scope.tg.answer_callback(callback_id)
        else:
            await scope.tg.answer_callback(callback_id, text=ans.text, show_alert=ans.show_alert)

        if flow.result.cleared or flow.result.replaced_by_flow_id is not None:
            logger.debug("Flow completed via callback (flow_id=%s)", flow.id)
            return

        if flow_kind == "card":
            await scope.flows.save_card_flow(flow)
        else:
            await scope.flows.save_chat_flow(flow)

        if flow.result.skip_render:
            logger.debug("Flow render skipped via callback (flow_id=%s)", flow.id)
            return

        await _render_flow(scope, flow, await flow.get_menu())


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

        if flow.result.cleared or flow.result.replaced_by_flow_id is not None:
            logger.debug("Flow completed via message (flow_id=%s)", flow.id)
            return

        await scope.flows.save_chat_flow(flow)

        if flow.result.skip_render:
            logger.debug("Flow render skipped via message (flow_id=%s)", flow.id)
            return

        await _render_flow(scope, flow, await flow.get_menu())


class CommandHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        text = update.message.text or ""
        parts = [part for part in text.lstrip("/").split(" ") if part]
        if not parts:
            logger.debug("Empty command message")
            return
        command = parts[0].split("@", 1)[0]
        args = parts[1:]
        chat_id = update.message.chat_id

        handler_cls = get_command_handler(command)
        if handler_cls is None:
            logger.info("Unknown command '%s' (chat_id=%s)", command, chat_id)
            return

        logger.info("Handling command '%s' (chat_id=%s)", command, chat_id)
        try:
            handler = handler_cls()
        except TypeError:
            handler = handler_cls(scope)
        await handler.handle_command(scope, update, args)


class UnsupportedHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        logger.debug("Unsupported update ignored")
        return


class NoopDefaultMessageHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        logger.debug("Noop message handler ignored update")
        return
