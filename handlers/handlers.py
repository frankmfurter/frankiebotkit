from __future__ import annotations

from typing import TYPE_CHECKING

from controller.protocols import HandlerProtocol
from handlers.commandregistry import get_command_handler
from telegram.view import MessageView

if TYPE_CHECKING:
    from telegram import Update


def parse_callback_data(callback_data: str) -> tuple[str, int, str, list[str]]:
    parts = callback_data.split("|")
    if len(parts) < 3:
        raise ValueError("Invalid callback data format")
    flow_kind = parts[0]
    try:
        flow_id = int(parts[1])
    except ValueError as exc:
        raise ValueError("Invalid callback flow id") from exc
    callback = parts[2]
    args = parts[3:]
    return flow_kind, flow_id, callback, args


async def _render_flow(scope, flow, view: MessageView | None) -> None:
    if view is None or flow.menu_message_id is None:
        return
    payload = view.to_payload(flow.flow_kind, flow.id)
    await scope.tg.edit_message(
        chat_id=flow.chat_id,
        message_id=flow.menu_message_id,
        content=payload,
    )


class FlowCallbackHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        cq = update.callback_query
        callback_id = cq.id
        callback_data = cq.data

        flow_kind, flow_id, callback, args = parse_callback_data(callback_data)

        if flow_kind == "card":
            flow = await scope.flows.load_card_by_id(flow_id)
        else:
            flow = await scope.flows.load_chat_flow_by_id(flow_id)

        if flow is None:
            await scope.tg.answer_callback(
                callback_id,
                text="This menu is no longer active. Send /start.",
                show_alert=True,
            )
            return

        await flow.handle_callback(callback, *args)

        ans = flow.result.callback_answer
        if ans is None:
            await scope.tg.answer_callback(callback_id)
        else:
            await scope.tg.answer_callback(callback_id, text=ans.text, show_alert=ans.show_alert)

        if flow.result.cleared or flow.result.replaced_by_flow_id is not None:
            return

        if flow_kind == "card":
            await scope.flows.save_card_flow(flow)
        else:
            await scope.flows.save_chat_flow(flow)

        if flow.result.skip_render:
            return

        await _render_flow(scope, flow, await flow.get_menu())


class FlowMessageHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        msg = update.message
        chat_id = msg.chat_id

        flow = await scope.flows.load_chat_flow(chat_id=chat_id)
        if flow is None:
            return

        await flow.handle_message(msg)

        if flow.result.cleared or flow.result.replaced_by_flow_id is not None:
            return

        await scope.flows.save_chat_flow(flow)

        if flow.result.skip_render:
            return

        await _render_flow(scope, flow, await flow.get_menu())


class CommandHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        text = update.message.text or ""
        parts = [part for part in text.lstrip("/").split(" ") if part]
        if not parts:
            return
        command = parts[0].split("@", 1)[0]
        args = parts[1:]

        handler_cls = get_command_handler(command)
        if handler_cls is None:
            return

        try:
            handler = handler_cls()
        except TypeError:
            handler = handler_cls(scope)
        await handler.handle_command(scope, update, args)


class UnsupportedHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        return


class NoopDefaultMessageHandler(HandlerProtocol):
    async def handle(self, scope, update: "Update") -> None:
        return
