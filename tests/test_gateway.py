import unittest
import inspect
from unittest.mock import AsyncMock, call

from telegram import Bot
from telegram.error import BadRequest, TimedOut

from frankiebotkit import MessageView
from frankiebotkit.tg.ptb_gateway import PTBTelegramGateway
from frankiebotkit.tg.view import build_button


class CallbackButtonTests(unittest.TestCase):
    def test_generated_fields_reject_reserved_delimiter(self):
        for kind, button in (
            ("flow|kind", ("Label", "action")),
            ("flow", ("Label", "action|other")),
            ("flow", ("Label", "action", "arg|other")),
        ):
            with self.subTest(kind=kind, button=button):
                with self.assertRaisesRegex(ValueError, "reserved delimiter"):
                    build_button(button, kind, 12)

    def test_existing_format_and_raw_buttons_are_preserved(self):
        self.assertEqual(build_button(("Label", "action", "arg"), "flow", 12),
                         {"text": "Label", "callback_data": "flow|12|action|arg"})
        self.assertEqual(build_button(("Label", {"callback_data": "raw|data"}), "flow", 12),
                         {"text": "Label", "callback_data": "raw|data"})


class GatewayEditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock()
        self.bot.send_message.return_value.message_id = 20
        self.bot.send_photo.return_value.message_id = 21
        self.gateway = PTBTelegramGateway(self.bot)

    async def test_send_only_options_are_omitted_from_text_edit_but_preserved_for_replacement(self):
        markup = {"inline_keyboard": [[{"text": "OK", "callback_data": "ok"}]]}
        content = MessageView(
            text="Menu", reply_markup=markup, disable_web_page_preview=True,
            extra={"protect_content": True, "disable_notification": True, "message_thread_id": 12},
        )
        self.assertEqual(await self.gateway.send_message(1, content), 20)
        self.assertTrue(self.bot.send_message.await_args.kwargs["protect_content"])
        self.assertEqual(await self.gateway.edit_message(1, 10, content), 10)
        kwargs = self.bot.edit_message_text.await_args.kwargs
        self.assertEqual(kwargs, {
            "chat_id": 1, "message_id": 10, "text": "Menu", "parse_mode": "HTML",
            "reply_markup": markup, "disable_web_page_preview": True,
        })
        inspect.signature(Bot.edit_message_text).bind(None, **kwargs)
        self.bot.edit_message_text.side_effect = BadRequest("Message can't be edited")
        self.assertEqual(await self.gateway.edit_message(1, 10, content), 20)
        self.assertEqual(self.bot.send_message.await_args.kwargs, content.to_payload("", 0) | {"chat_id": 1})

    async def test_caption_edit_filters_send_options_and_preserves_formatting(self):
        markup = {"inline_keyboard": [[{"text": "OK", "callback_data": "ok"}]]}
        content = {
            "caption": "Menu", "parse_mode": "HTML", "reply_markup": markup,
            "show_caption_above_media": True, "protect_content": True,
            "disable_notification": True, "reply_parameters": {"message_id": 3},
            "link_preview_options": {"is_disabled": True},
        }
        self.assertEqual(await self.gateway.edit_message(1, 10, content), 10)
        kwargs = self.bot.edit_message_caption.await_args.kwargs
        self.assertEqual(kwargs, {
            "chat_id": 1, "message_id": 10, "caption": "Menu", "parse_mode": "HTML",
            "reply_markup": markup, "show_caption_above_media": True,
        })
        inspect.signature(Bot.edit_message_caption).bind(None, **kwargs)
        self.assertTrue(content["protect_content"])

    async def test_invalid_content_leaves_original_intact(self):
        self.bot.edit_message_text.side_effect = BadRequest("Can't parse entities")
        with self.assertRaisesRegex(BadRequest, "parse entities"):
            await self.gateway.edit_message(1, 10, MessageView(text="<b>oops"))
        self.bot.delete_message.assert_not_awaited()
        self.bot.send_message.assert_not_awaited()

    async def test_missing_message_resends_text_without_delete(self):
        self.bot.edit_message_text.side_effect = BadRequest("Message to edit not found")
        result = await self.gateway.edit_message(1, 10, {"text": "Menu"})
        self.assertEqual(result, 20)
        self.bot.send_message.assert_awaited_once_with(chat_id=1, text="Menu")
        self.bot.delete_message.assert_not_awaited()

    async def test_uneditable_message_is_replaced_before_cleanup(self):
        self.bot.edit_message_text.side_effect = BadRequest("There is no text in the message to edit")
        self.bot.delete_message.side_effect = BadRequest("Message can't be deleted")
        with self.assertLogs("frankiebotkit.tg.ptb_gateway", level="WARNING"):
            result = await self.gateway.edit_message(1, 10, {"text": "Menu"})
        self.assertEqual(result, 20)
        self.assertEqual(self.bot.mock_calls, [
            call.edit_message_text(chat_id=1, message_id=10, text="Menu"),
            call.send_message(chat_id=1, text="Menu"),
            call.delete_message(chat_id=1, message_id=10),
        ])

    async def test_failed_replacement_preserves_old_menu(self):
        self.bot.edit_message_text.side_effect = BadRequest("Message can't be edited")
        self.bot.send_message.side_effect = TimedOut()
        self.bot.send_photo.side_effect = TimedOut()
        for content in ({"text": "Menu"}, {"photo": "file-id"}):
            with self.subTest(content=content), self.assertRaises(TimedOut):
                await self.gateway.edit_message(1, 10, content)
        self.bot.delete_message.assert_not_awaited()

    async def test_photo_replacement_sends_caption_before_deleting(self):
        result = await self.gateway.edit_message(1, 10, {"photo": "file-id", "text": "Menu"})
        self.assertEqual(result, 21)
        self.assertEqual(self.bot.mock_calls, [
            call.send_photo(chat_id=1, photo="file-id", caption="Menu"),
            call.delete_message(chat_id=1, message_id=10),
        ])

    async def test_photo_drops_text_previews_and_keeps_photo_options(self):
        content = MessageView(
            photo="file-id", text="Menu", disable_web_page_preview=True,
            extra={"link_preview_options": {"is_disabled": True}, "protect_content": True},
        )
        for replace in (False, True):
            with self.subTest(replace=replace):
                self.bot.reset_mock()
                if replace:
                    result = await self.gateway.edit_message(1, 10, content)
                else:
                    result = await self.gateway.send_message(1, content)
                self.assertEqual(result, 21)
                kwargs = self.bot.send_photo.await_args.kwargs
                self.assertNotIn("disable_web_page_preview", kwargs)
                self.assertNotIn("link_preview_options", kwargs)
                self.assertTrue(kwargs["protect_content"])
                self.assertEqual(kwargs["caption"], "Menu")
                inspect.signature(Bot.send_photo).bind(None, **kwargs)

    async def test_text_keeps_preview_options(self):
        await self.gateway.send_message(1, {
            "text": "Menu", "link_preview_options": {"is_disabled": True},
        })
        kwargs = self.bot.send_message.await_args.kwargs
        self.assertEqual(kwargs["link_preview_options"], {"is_disabled": True})
        inspect.signature(Bot.send_message).bind(None, **kwargs)

    async def test_caption_edits_preserve_options_and_markup(self):
        markup = {"inline_keyboard": [[{"text": "OK", "callback_data": "ok"}]]}
        cases = (
            ({"caption": "new", "parse_mode": "HTML", "reply_markup": markup},
             {"caption": "new", "parse_mode": "HTML", "reply_markup": markup}),
            (MessageView(extra={"caption": "new"}, reply_markup=markup),
             {"caption": "new", "parse_mode": "HTML", "reply_markup": markup}),
            ({"caption": ""}, {"caption": ""}),
        )
        for content, expected in cases:
            with self.subTest(content=content):
                self.bot.reset_mock()
                self.assertEqual(await self.gateway.edit_message(1, 10, content), 10)
                self.bot.edit_message_caption.assert_awaited_once_with(
                    chat_id=1, message_id=10, **expected
                )
                inspect.signature(Bot.edit_message_caption).bind(
                    None, chat_id=1, message_id=10, **expected
                )
                self.bot.edit_message_text.assert_not_awaited()
                self.bot.edit_message_reply_markup.assert_not_awaited()

    async def test_caption_errors_do_not_replace_or_delete(self):
        edit = self.bot.edit_message_caption
        edit.side_effect = BadRequest("Message is not modified: same caption")
        self.assertEqual(await self.gateway.edit_message(1, 10, {"caption": "new"}), 10)
        for reason in ("Message to edit not found", "Message can't be edited", "Can't parse entities"):
            edit.side_effect = BadRequest(reason)
            with self.subTest(reason=reason), self.assertRaises(BadRequest):
                await self.gateway.edit_message(1, 10, {"caption": "new", "reply_markup": None})
        self.bot.send_message.assert_not_awaited()
        self.bot.send_photo.assert_not_awaited()
        self.bot.delete_message.assert_not_awaited()

    async def test_unsupported_edit_is_rejected(self):
        with self.assertRaises(ValueError):
            await self.gateway.edit_message(1, 10, {})

    async def test_markup_only_edits_never_replace_the_message(self):
        edit = self.bot.edit_message_reply_markup
        for reason in ("Message is not modified: same markup", "Message to edit not found"):
            edit.side_effect = BadRequest(reason)
            self.assertEqual(await self.gateway.edit_message(1, 10, MessageView(buttons=[])), 10)
        edit.side_effect = BadRequest("Button_data_invalid")
        with self.assertRaises(BadRequest):
            await self.gateway.edit_message(1, 10, {"reply_markup": {"inline_keyboard": [[]]}})
        self.bot.send_message.assert_not_awaited()
        self.bot.delete_message.assert_not_awaited()
