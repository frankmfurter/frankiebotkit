import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm.exc import StaleDataError

from frankiebotkit import CardFlow, ChatFlow
from frankiebotkit.db.models import Base, CardFlowState, ChatFlowState
from frankiebotkit.db.uow import UnitOfWork
from frankiebotkit.flows.manager import FlowManager


class ApprovalContext(BaseModel):
    approved: bool = False


class ApprovalChat(ChatFlow):
    flow_type = "concurrency.chat"
    context_model = ApprovalContext

    def __init__(self, *, scope, flow_id, chat_id, state, context, menu_message_id):
        super().__init__(scope=scope, flow_id=flow_id, chat_id=chat_id, state=state,
                         context=context, menu_message_id=menu_message_id)

    async def get_menu(self):
        return None


class ApprovalCard(CardFlow):
    flow_type = "concurrency.card"
    context_model = ApprovalContext

    async def get_menu(self):
        return None


class FlowConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{Path(directory.name) / 'flows.db'}")
        self.addAsyncCleanup(self.engine.dispose)
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.a = await self.enterAsyncContext(AsyncSession(self.engine, expire_on_commit=False))
        self.b = await self.enterAsyncContext(AsyncSession(self.engine, expire_on_commit=False))
        self.ma = FlowManager(UnitOfWork(self.a), AsyncMock())
        self.mb = FlowManager(UnitOfWork(self.b), AsyncMock())

    async def setup_flow(self, kind):
        if kind == "chat":
            flow = await self.ma.start_chat_flow(11, ApprovalChat)
        else:
            flow = await self.ma.send_card(11, ApprovalCard)
        await self.a.commit()
        return flow

    @staticmethod
    async def load(manager, kind, flow_id):
        if kind == "chat":
            return await manager.load_chat_flow_by_id(flow_id)
        return await manager.load_card_by_id(flow_id)

    @staticmethod
    async def save(manager, kind, flow):
        if kind == "chat":
            await manager.save_chat_flow(flow)
        else:
            await manager.save_card_flow(flow)

    @staticmethod
    async def remove(manager, kind, flow_id):
        if kind == "chat":
            await manager._uow.flows.delete_chat_flow_by_id(flow_id)
        else:
            await manager._uow.flows.delete_card_by_id(flow_id)

    async def test_stale_snapshot_cannot_change_reused_or_removed_id(self):
        for kind in ("chat", "card"):
            with self.subTest(kind=kind):
                original = await self.setup_flow(kind)
                stale = await self.load(self.ma, kind, original.id)
                await self.remove(self.mb, kind, original.id)
                await self.b.commit()
                with self.assertRaises(StaleDataError):
                    await self.save(self.ma, kind, stale)
                await self.a.rollback()
                if kind == "chat":
                    replacement = await self.mb.start_chat_flow(22, ApprovalChat, initial_state="replacement")
                else:
                    replacement = await self.mb.send_card(22, ApprovalCard, initial_state="replacement")
                await self.b.commit()
                # SQLite may reuse the deleted ID. Force the same ID if another row exists.
                self.assertEqual(replacement.id, original.id)
                with self.assertRaises(StaleDataError):
                    await self.save(self.ma, kind, stale)
                await self.a.rollback()
                current = await self.load(self.mb, kind, replacement.id)
                self.assertEqual((current.chat_id, current.state), (22, "replacement"))

    async def test_approval_is_preserved_and_same_instance_can_save_twice(self):
        for kind in ("chat", "card"):
            with self.subTest(kind=kind):
                original = await self.setup_flow(kind)
                stale = await self.load(self.ma, kind, original.id)
                current = await self.load(self.mb, kind, original.id)
                current.context.approved = True
                await self.save(self.mb, kind, current)
                await self.b.commit()
                stale.state = "old"
                with self.assertRaises(StaleDataError):
                    await self.save(self.ma, kind, stale)
                await self.a.rollback()
                fresh = await self.load(self.ma, kind, original.id)
                self.assertTrue(fresh.context.approved)
                fresh.state = "first"
                await self.save(self.ma, kind, fresh)
                revision = fresh.revision
                fresh.state = "second"
                await self.save(self.ma, kind, fresh)
                self.assertNotEqual(fresh.revision, revision)
                await self.a.commit()
                await self.b.rollback()
                self.b.expire_all()
                persisted = await self.load(self.mb, kind, original.id)
                self.assertEqual((persisted.state, persisted.context.approved), ("second", True))

    async def test_update_between_revision_check_and_flush_is_rejected(self):
        for kind in ("chat", "card"):
            with self.subTest(kind=kind):
                original = await self.setup_flow(kind)
                stale = await self.load(self.ma, kind, original.id)
                # Keep the ORM instance alive so the first revision check sees its old value.
                model = ChatFlowState if kind == "chat" else CardFlowState
                cached = await self.a.get(model, original.id)
                flush = self.a.flush

                async def competing_flush(*args, **kwargs):
                    current = await self.load(self.mb, kind, original.id)
                    current.context.approved = True
                    await self.save(self.mb, kind, current)
                    await self.b.commit()
                    return await flush(*args, **kwargs)

                stale.state = "outdated"
                with patch.object(self.a, "flush", side_effect=competing_flush):
                    with self.assertRaises(StaleDataError):
                        await self.save(self.ma, kind, stale)
                await self.a.rollback()
                self.assertIsNotNone(cached)
                await self.b.rollback()
                self.b.expire_all()
                current = await self.load(self.mb, kind, original.id)
                self.assertTrue(current.context.approved)
                self.assertNotEqual(current.state, "outdated")

    async def test_rollback_restores_database_revision(self):
        for kind in ("chat", "card"):
            with self.subTest(kind=kind):
                original = await self.setup_flow(kind)
                original.state = "uncommitted"
                await self.save(self.ma, kind, original)
                await self.a.rollback()
                with self.assertRaises(StaleDataError):
                    await self.save(self.ma, kind, original)
                fresh = await self.load(self.ma, kind, original.id)
                self.assertEqual(fresh.state, "start")
