from __future__ import annotations

import logging
from typing import Any

from ..controller.protocols import TelegramGatewayProtocol
from telegram.error import BadRequest
from .view import MessageView

logger = logging.getLogger(__name__)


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
        logger.debug("Sending message (chat_id=%s, has_photo=%s)", chat_id, "photo" in payload)
        if "photo" in payload:
            caption = payload.pop("text", None)
            if caption is not None:
                payload["caption"] = caption
            message = await self._bot.send_photo(chat_id=chat_id, **payload)
        else:
            message = await self._bot.send_message(chat_id=chat_id, **payload)
        logger.debug("Sent message (chat_id=%s, message_id=%s)", chat_id, message.message_id)
        return message.message_id

    async def edit_message(self, chat_id: int, message_id: int, content: MessageView | dict[str, Any]) -> int:
        payload = self._normalize_payload(content)
        if "photo" in payload:
            logger.info("Replacing photo message (chat_id=%s, message_id=%s)", chat_id, message_id)
            await self._bot.delete_message(chat_id=chat_id, message_id=message_id)
            return await self.send_message(chat_id=chat_id, content=payload)

        try:
            if "text" in payload:
                logger.debug("Editing text message (chat_id=%s, message_id=%s)", chat_id, message_id)
                await self._bot.edit_message_text(chat_id=chat_id, message_id=message_id, **payload)
                return message_id

            if "reply_markup" in payload and hasattr(self._bot, "edit_message_reply_markup"):
                logger.debug("Editing reply markup (chat_id=%s, message_id=%s)", chat_id, message_id)
                await self._bot.edit_message_reply_markup(
                    chat_id=chat_id, message_id=message_id, reply_markup=payload["reply_markup"]
                )
                return message_id
        except BadRequest as exc:
            if "Message is not modified" in str(exc):
                logger.debug("Message not modified (chat_id=%s, message_id=%s)", chat_id, message_id)
                return message_id
            logger.warning(
                "Edit failed, resending message (chat_id=%s, message_id=%s)",
                chat_id,
                message_id,
                exc_info=True,
            )
            await self._bot.delete_message(chat_id=chat_id, message_id=message_id)
            return await self.send_message(chat_id=chat_id, content=payload)

        return message_id

    async def answer_callback(self, callback_id: str, text: str | None = None, show_alert: bool = False) -> None:
        logger.debug("Answering callback (callback_id=%s, show_alert=%s)", callback_id, show_alert)
        await self._bot.answer_callback_query(
            callback_query_id=callback_id,
            text=text,
            show_alert=show_alert,
        )

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        logger.debug("Deleting message (chat_id=%s, message_id=%s)", chat_id, message_id)
        await self._bot.delete_message(chat_id=chat_id, message_id=message_id)

    async def set_message_reaction(self, chat_id: int, message_id: int, reaction: str) -> None:
        if not hasattr(self._bot, "set_message_reaction"):
            logger.debug("Bot does not support set_message_reaction (chat_id=%s, message_id=%s)", chat_id, message_id)
            return
        reaction_payload: list[Any] = [reaction]
        try:
            from telegram import ReactionTypeEmoji  # type: ignore

            reaction_payload = [ReactionTypeEmoji(emoji=reaction)]
        except Exception:
            reaction_payload = [reaction]
        await self._bot.set_message_reaction(
            chat_id=chat_id,
            message_id=message_id,
            reaction=reaction_payload,
        )

    async def get_chat(self, chat_id: int):
        logger.debug("Fetching chat (chat_id=%s)", chat_id)
        return await self._bot.get_chat(chat_id)

    async def get_chat_administrators(self, chat_id: int):
        logger.debug("Fetching chat administrators (chat_id=%s)", chat_id)
        return await self._bot.get_chat_administrators(chat_id)

    async def create_chat_invite_link(
        self,
        chat_id: int,
        *,
        expire_date=None,
        member_limit: int | None = None,
        name: str | None = None,
    ):
        logger.debug("Creating chat invite link (chat_id=%s)", chat_id)
        return await self._bot.create_chat_invite_link(
            chat_id=chat_id,
            expire_date=expire_date,
            member_limit=member_limit,
            name=name,
        )

    async def revoke_chat_invite_link(self, chat_id: int, invite_link: str):
        logger.debug("Revoking chat invite link (chat_id=%s)", chat_id)
        return await self._bot.revoke_chat_invite_link(
            chat_id=chat_id,
            invite_link=invite_link,
        )
