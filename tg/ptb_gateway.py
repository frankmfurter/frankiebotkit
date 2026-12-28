from __future__ import annotations

import logging
from typing import Any

from ..controller.protocols import TelegramGatewayProtocol
from telegram.error import BadRequest, TelegramError
from .view import MessageView

logger = logging.getLogger(__name__)

# Send-only Bot API options are retained in the original payload for retries
# that send a replacement. They are not accepted by either edit method.
_SEND_ONLY_OPTIONS = frozenset({
    "protect_content", "disable_notification", "message_thread_id",
    "reply_parameters", "reply_to_message_id", "allow_sending_without_reply",
    "message_effect_id", "allow_paid_broadcast", "direct_messages_topic_id",
    "suggested_post_parameters", "has_spoiler", "filename",
})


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
            # Link previews apply to text messages and are not accepted by send_photo.
            payload.pop("disable_web_page_preview", None)
            payload.pop("link_preview_options", None)
            caption = payload.pop("text", None)
            if caption is not None:
                payload["caption"] = caption
            message = await self._bot.send_photo(chat_id=chat_id, **payload)
        else:
            message = await self._bot.send_message(chat_id=chat_id, **payload)
        logger.debug("Sent message (chat_id=%s, message_id=%s)", chat_id, message.message_id)
        return message.message_id

    async def _replace_message(self, chat_id: int, message_id: int, payload: dict[str, Any]) -> int:
        replacement_id = await self.send_message(chat_id, payload)
        try:
            await self._bot.delete_message(chat_id=chat_id, message_id=message_id)
        except TelegramError:
            # The caller needs the delivered menu's ID even if the old one remains.
            logger.warning(
                "Could not delete old message (chat_id=%s, message_id=%s, replacement_id=%s)",
                chat_id, message_id, replacement_id, exc_info=True,
            )
        return replacement_id

    async def edit_message(self, chat_id: int, message_id: int, content: MessageView | dict[str, Any]) -> int:
        payload = self._normalize_payload(content)
        if "photo" in payload:
            return await self._replace_message(chat_id, message_id, payload)

        try:
            if "text" in payload:
                logger.debug("Editing text message (chat_id=%s, message_id=%s)", chat_id, message_id)
                edit_payload = {key: value for key, value in payload.items() if key not in _SEND_ONLY_OPTIONS}
                await self._bot.edit_message_text(chat_id=chat_id, message_id=message_id, **edit_payload)
                return message_id

            if "caption" in payload:
                logger.debug("Editing caption (chat_id=%s, message_id=%s)", chat_id, message_id)
                edit_payload = {
                    key: value for key, value in payload.items()
                    if key not in _SEND_ONLY_OPTIONS and key not in ("disable_web_page_preview", "link_preview_options")
                }
                await self._bot.edit_message_caption(chat_id=chat_id, message_id=message_id, **edit_payload)
                return message_id

            if "reply_markup" in payload and hasattr(self._bot, "edit_message_reply_markup"):
                logger.debug("Editing reply markup (chat_id=%s, message_id=%s)", chat_id, message_id)
                await self._bot.edit_message_reply_markup(
                    chat_id=chat_id, message_id=message_id, reply_markup=payload["reply_markup"]
                )
                return message_id
        except BadRequest as exc:
            reason = str(exc).casefold()
            if reason.startswith("message is not modified"):
                logger.debug("Message not modified (chat_id=%s, message_id=%s)", chat_id, message_id)
                return message_id
            if reason == "message to edit not found":
                if "text" in payload:
                    return await self.send_message(chat_id, payload)
                if "reply_markup" in payload and "caption" not in payload and payload["reply_markup"] is None:
                    return message_id
            if "text" in payload and reason in (
                "message can't be edited",
                "there is no text in the message to edit",
            ):
                return await self._replace_message(chat_id, message_id, payload)
            raise

        raise ValueError("Message edit requires text, caption, photo, or reply markup")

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
