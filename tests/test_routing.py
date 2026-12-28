import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from telegram import Update

from frankiebotkit.controller.router import Router
from frankiebotkit.handlers.handlers import (
    CommandHandler, FlowCallbackHandler, FlowMessageHandler, UnsupportedHandler,
)


USER = {"id": 42, "is_bot": False, "first_name": "Anna"}
CHAT = {"id": -100123, "type": "supergroup", "title": "Events"}
FILE = {"file_id": "file", "file_unique_id": "unique"}


def update_with_message(**fields):
    return Update.de_json({
        "update_id": 1,
        "message": {"message_id": 7, "date": 1700000000, "chat": CHAT, "from": USER, **fields},
    }, bot=None)


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.default = object()
        self.router = Router(SimpleNamespace(default_message_handler_factory=Mock(return_value=self.default)))
        self.scope = SimpleNamespace(flows=SimpleNamespace(has_active_chat_flow=AsyncMock(return_value=True)))

    async def test_user_input_reaches_active_flow(self):
        cases = {
            "text": {"text": "hello"},
            "photo": {"photo": [{**FILE, "width": 10, "height": 10}], "caption": "photo"},
            "video": {"video": {**FILE, "width": 10, "height": 10, "duration": 1}},
            "audio": {"audio": {**FILE, "duration": 1}},
            "voice": {"voice": {**FILE, "duration": 1}},
            "document": {"document": FILE, "caption": "file"},
            "sticker": {"sticker": {**FILE, "type": "regular", "width": 10, "height": 10,
                                     "is_animated": False, "is_video": False}},
            "location": {"location": {"latitude": 10.0, "longitude": 20.0}},
            "contact": {"contact": {"phone_number": "123", "first_name": "Anna"}},
            "poll": {"poll": {"id": "p", "question": "When?", "options": [
                {"text": "Today", "voter_count": 0, "persistent_id": "1"},
                {"text": "Tomorrow", "voter_count": 0, "persistent_id": "2"}],
                "total_voter_count": 0, "is_closed": False, "is_anonymous": True,
                "type": "regular", "allows_multiple_answers": False,
                "allows_revoting": False, "members_only": False}},
            "video_note": {"video_note": {**FILE, "length": 10, "duration": 1}},
            "dice": {"dice": {"emoji": "🎲", "value": 1}},
        }
        for kind, fields in cases.items():
            with self.subTest(kind=kind):
                result = await self.router.route(self.scope, update_with_message(**fields))
                self.assertIsInstance(result, FlowMessageHandler)
                self.scope.flows.has_active_chat_flow.assert_awaited_with(chat_id=CHAT["id"])

    async def test_service_messages_do_not_query_or_advance_flow(self):
        for fields in (
            {"new_chat_title": "New title"},
            {"new_chat_members": [USER]},
            {"left_chat_member": USER},
            {"delete_chat_photo": True},
            {"migrate_to_chat_id": -100456},
            {"group_chat_created": True},
        ):
            with self.subTest(fields=fields):
                result = await self.router.route(self.scope, update_with_message(**fields))
                self.assertIsInstance(result, UnsupportedHandler)
        self.scope.flows.has_active_chat_flow.assert_not_awaited()

    async def test_command_precedes_flow_and_inactive_input_keeps_default_behavior(self):
        result = await self.router.route(self.scope, update_with_message(text="/start"))
        self.assertIsInstance(result, CommandHandler)
        self.scope.flows.has_active_chat_flow.assert_not_awaited()
        self.scope.flows.has_active_chat_flow.return_value = False
        self.assertIs(await self.router.route(self.scope, update_with_message(text="hello")), self.default)
        result = await self.router.route(self.scope, update_with_message(document=FILE))
        self.assertIsInstance(result, UnsupportedHandler)

    async def test_callback_keeps_priority(self):
        update = Update.de_json({"update_id": 2, "callback_query": {
            "id": "q", "from": USER, "chat_instance": "c", "data": "chat|1|next",
        }}, bot=None)
        self.assertIsInstance(await self.router.route(self.scope, update), FlowCallbackHandler)
        self.scope.flows.has_active_chat_flow.assert_not_awaited()
