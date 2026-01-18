from __future__ import annotations

from typing import Any

from controller.protocols import TelegramGatewayProtocol
from telegram.view import MessageView


class PTBTelegramGateway(TelegramGatewayProtocol):
    def __init__(self, bot) -> None:
        self._bot = bot

    def _normalize_payload(self, content: MessageView | dict[str, Any]) -> dict[str, Any]:
        if isinstance(content, MessageView):
            if content.buttons and content.reply_markup is None:
                raise ValueError("MessageView.buttons requires flow_kind and flow_id")
            return content.to_payload("", 0)
        return dict(content)

    async def send_message(self, chat_id: int, content: MessageView | dict[str, Any]) -> int:
        payload = self._normalize_payload(content)
        if "photo" in payload:
            caption = payload.pop("text", None)
            if caption is not None:
                payload["caption"] = caption
            message = await self._bot.send_photo(chat_id=chat_id, **payload)
        else:
            message = await self._bot.send_message(chat_id=chat_id, **payload)
        return message.message_id

    async def edit_message(self, chat_id: int, message_id: int, content: MessageView | dict[str, Any]) -> None:
        payload = self._normalize_payload(content)
        if "photo" in payload:
            photo = payload.pop("photo")
            caption = payload.pop("text", None)
            reply_markup = payload.pop("reply_markup", None)
            parse_mode = payload.get("parse_mode")
            if caption is not None or reply_markup is not None:
                await self._bot.edit_message_caption(
                    chat_id=chat_id,
                    message_id=message_id,
                    caption=caption,
                    parse_mode=parse_mode,
                    reply_markup=reply_markup,
                )
            return

        if "text" in payload:
            await self._bot.edit_message_text(chat_id=chat_id, message_id=message_id, **payload)
            return

        if "reply_markup" in payload and hasattr(self._bot, "edit_message_reply_markup"):
            await self._bot.edit_message_reply_markup(
                chat_id=chat_id, message_id=message_id, reply_markup=payload["reply_markup"]
            )

    async def answer_callback(self, callback_id: str, text: str | None = None, show_alert: bool = False) -> None:
        await self._bot.answer_callback_query(
            callback_query_id=callback_id,
            text=text,
            show_alert=show_alert,
        )

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        await self._bot.delete_message(chat_id=chat_id, message_id=message_id)
