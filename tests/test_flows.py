import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from telegram.error import BadRequest, TimedOut

from frankiebotkit import CardFlow, ChatFlow, MessageView
from frankiebotkit.db.models import Base
from frankiebotkit.db.uow import UnitOfWork
from frankiebotkit.flows.flows import FlowResult
from frankiebotkit.flows.manager import FlowManager
from frankiebotkit.handlers.handlers import FlowCallbackHandler, FlowMessageHandler


def callback_update(data, chat_id=111, message_id=5):
    query = SimpleNamespace(
        id="query",
        data=data,
        message=SimpleNamespace(chat_id=chat_id, message_id=message_id),
        from_user=SimpleNamespace(id=222),
    )
    return SimpleNamespace(callback_query=query)


class CallbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.scope = SimpleNamespace(tg=AsyncMock(), flows=AsyncMock())
        self.flow = SimpleNamespace(
            id=1,
            chat_id=111,
            menu_message_id=5,
            handle_callback=AsyncMock(),
            result=FlowResult(skip_render=True),
        )
        self.scope.flows.load_card_by_id.return_value = self.flow
        self.scope.flows.load_chat_flow_by_id.return_value = self.flow

    async def test_expired_alert_still_saves_the_transition(self):
        self.flow.result.callback_answer = SimpleNamespace(text="OK", show_alert=True)
        self.scope.tg.answer_callback.side_effect = BadRequest(
            "Query is too old and response timeout expired or query ID is invalid"
        )
        await FlowCallbackHandler().handle(self.scope, callback_update("chat|1|ok"))
        self.scope.flows.save_chat_flow.assert_awaited_once_with(self.flow)

    async def test_other_callback_errors_are_visible(self):
        self.scope.tg.answer_callback.side_effect = BadRequest("Message is too long")
        with self.assertRaisesRegex(BadRequest, "too long"):
            await FlowCallbackHandler().handle(self.scope, callback_update("card|1|ok"))

    async def test_expiry_from_business_logic_is_not_suppressed(self):
        self.flow.handle_callback.side_effect = BadRequest("Query is too old")
        with self.assertRaisesRegex(BadRequest, "too old"):
            await FlowCallbackHandler().handle(self.scope, callback_update("card|1|ok"))
        self.scope.tg.answer_callback.assert_not_awaited()

    async def test_rejects_foreign_or_stale_menu(self):
        for kind in ("chat", "card"):
            for chat_id, message_id in ((222, 5), (111, 6)):
                with self.subTest(kind=kind, chat_id=chat_id, message_id=message_id):
                    self.scope.tg.reset_mock()
                    update = callback_update(f"{kind}|1|ok", chat_id, message_id)
                    await FlowCallbackHandler().handle(self.scope, update)
                    self.flow.handle_callback.assert_not_awaited()
                    self.scope.tg.answer_callback.assert_awaited_once_with(
                        "query", text="This menu is no longer active. Send /start.", show_alert=True
                    )

    async def test_invalid_queries_are_answered_without_loading_flows(self):
        inline = callback_update("card|1|ok")
        inline.callback_query.message = None
        for update in (
            inline,
            callback_update("other|1|ok"),
            callback_update("card|None|ok"),
            callback_update(None),
        ):
            self.scope.tg.reset_mock()
            await FlowCallbackHandler().handle(self.scope, update)
            self.scope.tg.answer_callback.assert_awaited_once()
        self.scope.flows.load_card_by_id.assert_not_awaited()
        self.scope.flows.load_chat_flow_by_id.assert_not_awaited()

    async def test_valid_group_menu_accepts_another_participant(self):
        self.flow.chat_id = -111
        await FlowCallbackHandler().handle(self.scope, callback_update("chat|1|ok|arg", chat_id=-111))
        self.flow.handle_callback.assert_awaited_once_with("ok", "arg")
        self.assertEqual(self.flow.callback_user_id, 222)
        self.scope.flows.save_chat_flow.assert_awaited_once_with(self.flow)


class CardContext(BaseModel):
    clicked: bool = False


class MenuCard(CardFlow):
    flow_type = "test.menu"
    context_model = CardContext

    async def get_menu(self):
        return MessageView(text="Menu", buttons=[("OK", "ok")])

    async def handle_callback(self, data):
        self.context.clicked = data == "ok"
        self.result.skip_render = True


class MenuChat(ChatFlow):
    flow_type = "test.chat"
    context_model = CardContext

    async def get_menu(self):
        return MessageView(text="Menu", buttons=[("OK", "ok")])


class SilentCard(MenuCard):
    flow_type = "test.silent_card"

    async def get_menu(self):
        return None


class BrokenMenuCard(MenuCard):
    flow_type = "test.broken_menu"

    async def get_menu(self):
        raise ValueError("menu failed")


class InvalidButtonCard(MenuCard):
    flow_type = "test.invalid_button"

    async def get_menu(self):
        return MessageView(text="Menu", buttons=[("Missing callback",)])


class SilentChat(MenuChat):
    flow_type = "test.silent_chat"

    async def get_menu(self):
        return None


class BrokenMenuChat(MenuChat):
    flow_type = "test.broken_chat"

    async def get_menu(self):
        raise ValueError("menu failed")


class ClosingCard(MenuCard):
    flow_type = "test.closing_card"

    async def get_menu(self):
        return None if self.state == "closed" else await super().get_menu()

    async def handle_callback(self, data):
        self.state = "closed"
        self.context.clicked = True


class ClosingChat(MenuChat):
    flow_type = "test.closing_chat"

    async def get_menu(self):
        return None if self.state == "closed" else await super().get_menu()

    async def handle_callback(self, data):
        self.state = "closed"
        self.context.clicked = True

    async def handle_message(self, message):
        self.state = "closed"
        self.context.clicked = True


class StatefulChat(MenuChat):
    flow_type = "test.stateful_chat"

    async def get_menu(self):
        self.state += ".rendered"
        self.context.clicked = True
        return await super().get_menu()

    async def handle_message(self, message):
        self.state = "handled"
        self.context.clicked = False


class StatefulCard(MenuCard):
    flow_type = "test.stateful_card"

    async def get_menu(self):
        self.state += ".rendered"
        self.context.clicked = True
        return await super().get_menu()


class FlowReplacementTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite://")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.db = await self.enterAsyncContext(AsyncSession(engine))
        self.tg = AsyncMock()
        self.tg.send_message.return_value = 5
        self.tg.edit_message.return_value = 5
        self.uow = UnitOfWork(self.db)
        self.flows = FlowManager(self.uow, self.tg)
        self.scope = SimpleNamespace(tg=self.tg, flows=self.flows)

    def sent_data(self):
        return self.tg.send_message.call_args.kwargs["content"]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]

    def edited_data(self):
        return self.tg.edit_message.call_args.kwargs["content"]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]

    async def test_no_menu_after_callback_invalidates_both_flow_kinds(self):
        for flow_type, start, load in (
            (ClosingCard, self.flows.send_card, self.flows.load_card_by_id),
            (ClosingChat, self.flows.start_chat_flow, self.flows.load_chat_flow_by_id),
        ):
            with self.subTest(flow_type=flow_type):
                original = await start(111, flow_type)
                data = self.sent_data()
                with patch.object(flow_type, "handle_callback", autospec=True) as handle:
                    async def close(flow, action):
                        flow.state = "closed"
                        flow.context.clicked = True
                    handle.side_effect = close
                    await FlowCallbackHandler().handle(self.scope, callback_update(data))
                    await self.db.commit()
                    self.db.expire_all()
                    await FlowCallbackHandler().handle(self.scope, callback_update(data))
                    handle.assert_awaited_once()
                persisted = await load(original.id)
                self.assertEqual(persisted.state, "closed")
                self.assertTrue(persisted.context.clicked)
                self.assertIsNone(persisted.menu_message_id)
                self.assertIsNone(persisted.render_id)

    async def test_no_menu_after_message_removes_old_keyboard(self):
        original = await self.flows.start_chat_flow(111, ClosingChat)
        data = self.sent_data()
        await self.dispatch_message()
        persisted = await self.flows.load_chat_flow_by_id(original.id)
        self.assertEqual(persisted.state, "closed")
        self.assertIsNone(persisted.menu_message_id)
        self.assertIsNone(persisted.render_id)
        with patch.object(ClosingChat, "handle_callback") as handle:
            await FlowCallbackHandler().handle(self.scope, callback_update(data))
            handle.assert_not_awaited()
        self.tg.delete_message.assert_awaited_once_with(111, 5)

    async def test_failed_replacement_preserves_original_and_snapshot(self):
        for start, replace, broken, load in (
            (self.flows.send_card, self.flows.replace_card, BrokenMenuCard, self.flows.load_card_by_id),
            (self.flows.start_chat_flow, self.flows.replace_chat_flow, BrokenMenuChat, self.flows.load_chat_flow_by_id),
        ):
            with self.subTest(broken=broken):
                original_type = MenuCard if broken is BrokenMenuCard else MenuChat
                original = await start(111, original_type, initial_state="original", context={"clicked": True})
                original_id = original.id
                data = self.sent_data()
                await self.db.commit()
                target = original_id if broken is BrokenMenuCard else 111
                with self.assertRaisesRegex(ValueError, "menu failed"):
                    await replace(target, broken)
                await self.db.commit()
                self.db.expire_all()
                self.assertFalse(original.result.superseded)
                persisted = await load(original_id)
                self.assertIsInstance(persisted, original_type)
                self.assertEqual(persisted.state, "original")
                self.assertTrue(persisted.context.clicked)
                self.assertEqual(persisted.menu_message_id, 5)
                self.assertEqual(persisted.render_id, original.render_id)
                with patch.object(original_type, "handle_callback") as handle:
                    handle.return_value = None
                    await FlowCallbackHandler().handle(self.scope, callback_update(data))
                    handle.assert_awaited_once()
                await self.db.commit()

    async def test_successful_replacement_rolls_back_with_outer_transaction(self):
        for start, replace, load, flow_type in (
            (self.flows.send_card, self.flows.replace_card, self.flows.load_card_by_id, MenuCard),
            (self.flows.start_chat_flow, self.flows.replace_chat_flow, self.flows.load_chat_flow_by_id, MenuChat),
        ):
            with self.subTest(flow_type=flow_type):
                original = await start(111, flow_type, initial_state="original")
                original_id = original.id
                await self.db.commit()
                # SELECT alone may leave SQLite without a physical transaction.
                await load(original_id)
                target = original_id if flow_type is MenuCard else 111
                await replace(target, flow_type, initial_state="replacement")
                await self.db.rollback()
                restored = await load(original_id)
                self.assertEqual(restored.state, "original")
                await self.db.commit()

    async def test_expired_acknowledgement_does_not_restore_deleted_card(self):
        card = await self.flows.send_card(111, MenuCard)
        await self.db.commit()
        self.tg.answer_callback.side_effect = BadRequest(
            "Query is too old and response timeout expired or query ID is invalid"
        )

        async def close(flow, action):
            await flow.destroy()

        async with self.db.begin():
            with patch.object(MenuCard, "handle_callback", close):
                await FlowCallbackHandler().handle(self.scope, callback_update(self.sent_data()))
        self.tg.delete_message.assert_awaited_once_with(111, 5)
        self.assertIsNone(await self.flows.load_card_by_id(card.id))

    async def test_timed_out_acknowledgement_does_not_restore_deleted_card(self):
        card = await self.flows.send_card(111, MenuCard)
        await self.db.commit()
        self.tg.answer_callback.side_effect = TimedOut()

        async def close(flow, action):
            await flow.destroy()

        async with self.db.begin():
            with patch.object(MenuCard, "handle_callback", close):
                await FlowCallbackHandler().handle(self.scope, callback_update(self.sent_data()))
        self.tg.delete_message.assert_awaited_once_with(111, 5)
        self.assertIsNone(await self.flows.load_card_by_id(card.id))

    async def dispatch_message(self):
        update = SimpleNamespace(message=SimpleNamespace(chat_id=111))
        await FlowMessageHandler().handle(self.scope, update)
        await self.db.commit()

    async def test_message_starting_new_chat_does_not_restore_parent(self):
        async def start_child(parent, message):
            await parent.scope.flows.start_chat_flow(
                parent.chat_id, MenuChat, initial_state="child", context={"clicked": True}
            )

        self.tg.send_message.side_effect = [5, 6]
        await self.flows.start_chat_flow(111, MenuChat)
        with patch.object(MenuChat, "handle_message", start_child):
            await self.dispatch_message()
        child = await self.flows.load_chat_flow(111)
        self.assertEqual(child.state, "child")
        self.assertTrue(child.context.clicked)
        self.assertEqual(child.menu_message_id, 6)
        self.tg.edit_message.assert_not_awaited()

    async def test_message_clearing_via_manager_stays_cleared(self):
        async def clear(parent, message):
            await parent.scope.flows.clear_chat_flow(parent.id)

        original = await self.flows.start_chat_flow(111, MenuChat)
        with patch.object(MenuChat, "handle_message", clear):
            await self.dispatch_message()
        self.assertIsNone(await self.flows.load_chat_flow(111))
        await self.flows.clear_chat_flow(original.id)
        self.tg.delete_message.assert_awaited_once()

    async def test_manager_update_wins_over_stale_message_handler(self):
        async def update(parent, message):
            await parent.scope.flows.update_chat_flow(
                parent.id, initial_state="updated", context={"clicked": True}
            )

        await self.flows.start_chat_flow(111, MenuChat)
        with patch.object(MenuChat, "handle_message", update):
            await self.dispatch_message()
        persisted = await self.flows.load_chat_flow(111)
        self.assertEqual(persisted.state, "updated")
        self.assertTrue(persisted.context.clicked)
        self.tg.edit_message.assert_awaited_once()

    async def test_callback_replacing_card_via_manager_keeps_replacement(self):
        async def replace(card, data):
            await card.scope.flows.replace_card(card.id, StatefulCard, initial_state="new")

        original = await self.flows.send_card(111, MenuCard)
        with patch.object(MenuCard, "handle_callback", replace):
            await FlowCallbackHandler().handle(self.scope, callback_update(self.sent_data()))
        await self.db.commit()
        persisted = await self.flows.load_card_by_message(111, 5)
        self.assertEqual(persisted.state, "new.rendered")
        self.assertTrue(persisted.context.clicked)
        self.tg.edit_message.assert_awaited_once()

    async def test_callback_destroying_card_via_manager_stays_destroyed(self):
        async def destroy(card, data):
            await card.scope.flows.destroy_card(card.id)

        original = await self.flows.send_card(111, MenuCard)
        with patch.object(MenuCard, "handle_callback", destroy):
            await FlowCallbackHandler().handle(self.scope, callback_update(self.sent_data()))
        await self.db.commit()
        self.assertIsNone(await self.flows.load_card_by_id(original.id))
        self.tg.edit_message.assert_not_awaited()

    async def test_menu_side_effects_survive_initial_send_and_in_place_edit(self):
        await self.flows.start_chat_flow(111, StatefulChat)
        card = await self.flows.send_card(111, StatefulCard)
        await self.db.commit()
        started = await self.flows.load_chat_flow(111)
        self.assertEqual(started.state, "start.rendered")
        sent = await self.flows.load_card_by_id(card.id)
        self.assertEqual(sent.state, "start.rendered")
        self.assertTrue(sent.context.clicked)
        await self.dispatch_message()
        edited = await self.flows.load_chat_flow(111)
        self.assertEqual(edited.state, "handled.rendered")
        self.assertTrue(edited.context.clicked)

    async def test_caught_card_creation_errors_leave_no_rows_at_commit(self):
        for card_type in (BrokenMenuCard, InvalidButtonCard, MenuCard):
            with self.subTest(card_type=card_type):
                self.tg.send_message.side_effect = ValueError("send failed")
                with self.assertRaises(ValueError):
                    await self.flows.send_card(111, card_type)
                await self.db.commit()
                records = await self.uow.flows.list_cards(
                    chat_id=111, flow_type=card_type.full_flow_type()
                )
                self.assertEqual(records, [])
        self.tg.send_message.assert_awaited_once()

    async def test_destroy_already_deleted_card_is_idempotent(self):
        card = await self.flows.send_card(111, MenuCard)
        self.tg.delete_message.side_effect = BadRequest("Message to delete not found")
        await card.destroy()
        await self.flows.destroy_card(card.id)
        await self.db.commit()
        self.assertTrue(card.result.cleared)
        self.assertIsNone(await self.flows.load_card_by_id(card.id))
        self.tg.delete_message.assert_awaited_once_with(111, 5)

    async def test_unrelated_delete_error_preserves_card(self):
        card = await self.flows.send_card(111, MenuCard)
        self.tg.delete_message.side_effect = BadRequest("Message can't be deleted")
        with self.assertRaises(BadRequest):
            await card.destroy()
        await self.db.commit()
        self.assertFalse(card.result.cleared)
        self.assertIsNotNone(await self.flows.load_card_by_id(card.id))

    async def test_replacement_button_dispatches_to_persisted_card(self):
        scope = SimpleNamespace(tg=self.tg, flows=self.flows)
        original = await self.flows.send_card(111, MenuCard)
        replacement = await self.flows.replace_card(original.id, MenuCard)
        await self.db.commit()
        payload = self.tg.edit_message.call_args.kwargs["content"]
        data = payload["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.assertIsInstance(replacement.id, int)
        self.assertEqual(data, self.edited_data())
        self.assertTrue(data.startswith(f"card|{replacement.id}~"))
        await FlowCallbackHandler().handle(scope, callback_update(data))
        await self.db.flush()
        self.db.expire_all()
        persisted = await self.flows.load_card_by_id(replacement.id)
        self.assertTrue(persisted.context.clicked)

    async def test_old_chat_callbacks_rejected_after_id_reuse_and_refresh(self):
        original = await self.flows.start_chat_flow(111, MenuChat)
        old_data = self.sent_data()
        replacement = await self.flows.replace_chat_flow(111, MenuChat)
        replacement_data = self.edited_data()
        self.assertEqual(original.id, replacement.id)  # SQLite reuses the deleted ID.
        self.assertNotEqual(old_data, replacement_data)
        await self.db.commit()
        await self.flows.update_chat_flow(replacement.id, initial_state="next")
        fresh_data = self.edited_data()
        await self.db.commit()
        self.assertNotEqual(replacement_data, fresh_data)
        self.db.expire_all()

        async def accept(flow, action):
            flow.result.skip_render = True

        with patch.object(MenuChat, "handle_callback", autospec=True, side_effect=accept) as handle:
            for data in (old_data, replacement_data, f"chat|{replacement.id}|ok"):
                await FlowCallbackHandler().handle(self.scope, callback_update(data))
            handle.assert_not_awaited()
            await FlowCallbackHandler().handle(self.scope, callback_update(fresh_data))
            handle.assert_awaited_once()

    async def test_old_card_callbacks_rejected_after_replace_and_refresh(self):
        original = await self.flows.send_card(111, MenuCard)
        old_data = self.sent_data()
        replacement = await self.flows.replace_card(original.id, MenuCard)
        replacement_data = self.edited_data()
        await self.flows.update_card(replacement.id, initial_state="next")
        fresh_data = self.edited_data()
        await self.db.commit()
        self.db.expire_all()
        self.assertNotEqual(old_data, replacement_data)
        self.assertNotEqual(replacement_data, fresh_data)
        with patch.object(MenuCard, "handle_callback", autospec=True) as handle:
            for data in (old_data, replacement_data, f"card|{replacement.id}|ok"):
                await FlowCallbackHandler().handle(self.scope, callback_update(data))
            handle.assert_not_awaited()
            await FlowCallbackHandler().handle(self.scope, callback_update(fresh_data))
            handle.assert_awaited_once()

    async def test_legacy_menu_works_until_refreshed(self):
        chat = await self.flows.start_chat_flow(111, MenuChat)
        record = await self.uow.flows.get_chat_flow_by_id(chat.id)
        record.context = {"clicked": False}
        await self.db.commit()
        legacy_data = f"chat|{chat.id}|ok"

        async def accept(flow, action):
            flow.result.skip_render = True

        with patch.object(MenuChat, "handle_callback", autospec=True, side_effect=accept) as handle:
            await FlowCallbackHandler().handle(self.scope, callback_update(legacy_data))
            handle.assert_awaited_once()
            await self.flows.update_chat_flow(chat.id)
            fresh_data = self.edited_data()
            await self.db.commit()
            self.db.expire_all()
            await FlowCallbackHandler().handle(self.scope, callback_update(legacy_data))
            self.assertEqual(handle.await_count, 1)
            await FlowCallbackHandler().handle(self.scope, callback_update(fresh_data))
            self.assertEqual(handle.await_count, 2)

    async def test_callback_render_rotates_identity_for_both_flow_kinds(self):
        async def accept(flow, action):
            pass

        for flow_type, start in ((MenuChat, self.flows.start_chat_flow), (MenuCard, self.flows.send_card)):
            with self.subTest(flow_type=flow_type):
                await start(111, flow_type)
                old_data = self.sent_data()
                with patch.object(flow_type, "handle_callback", autospec=True, side_effect=accept) as handle:
                    await FlowCallbackHandler().handle(self.scope, callback_update(old_data))
                    fresh_data = self.edited_data()
                    self.assertNotEqual(old_data, fresh_data)
                    await self.db.commit()
                    self.db.expire_all()
                    await FlowCallbackHandler().handle(self.scope, callback_update(old_data))
                    self.assertEqual(handle.await_count, 1)
                    await FlowCallbackHandler().handle(self.scope, callback_update(fresh_data))
                    self.assertEqual(handle.await_count, 2)

    async def test_card_without_menu_drops_inherited_message(self):
        original = await self.flows.send_card(111, MenuCard)
        replacement = await self.flows.replace_card(original.id, SilentCard)
        await self.db.commit()
        self.tg.delete_message.assert_awaited_once_with(111, 5)
        self.tg.edit_message.assert_not_awaited()
        self.assertIsNone(replacement.menu_message_id)
        self.assertIsNone(await self.flows.load_card_by_message(111, 5))

    async def test_chat_without_menu_clears_undeletable_keyboard(self):
        await self.flows.start_chat_flow(111, MenuChat)
        self.tg.delete_message.side_effect = BadRequest("Message can't be deleted")
        replacement = await self.flows.replace_chat_flow(111, SilentChat)
        await self.db.commit()
        self.tg.edit_message.assert_awaited_once_with(111, 5, MessageView(buttons=[]))
        self.assertIsNone(replacement.menu_message_id)
        persisted = await self.flows.load_chat_flow(111)
        self.assertIsNone(persisted.menu_message_id)

    async def test_already_deleted_menu_does_not_block_replacement(self):
        original = await self.flows.send_card(111, MenuCard)
        self.tg.delete_message.side_effect = BadRequest("Message to delete not found")
        self.tg.edit_message.side_effect = BadRequest("Message to edit not found")
        replacement = await self.flows.replace_card(original.id, SilentCard)
        await self.db.commit()
        self.assertIsNone(replacement.menu_message_id)
        self.tg.send_message.assert_awaited_once()
