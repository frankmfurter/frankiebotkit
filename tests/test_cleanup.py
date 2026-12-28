import asyncio
import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from frankiebotkit import AppHooks, Controller, ScopeFactory
from frankiebotkit.controller.scope import managed_scope
from frankiebotkit.db.models import ScheduledJob
from frankiebotkit.jobs.runner import JobRunner
from frankiebotkit.schedule import Schedule


class ScopeCleanupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = AsyncMock()
        self.uow = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock(), jobs=AsyncMock())
        hooks = AppHooks(bot=object(), uow_factory=lambda db: self.uow)
        self.factory = ScopeFactory(AsyncMock(return_value=self.db), hooks)

    async def test_cancelled_update_rolls_back_and_closes(self):
        started = asyncio.Event()

        async def handle(scope, update):
            started.set()
            await asyncio.Event().wait()

        router = AsyncMock()
        router.route.return_value = SimpleNamespace(handle=handle)
        controller = Controller(scope_factory=self.factory, router=router)
        task = asyncio.create_task(controller.handle_update(SimpleNamespace()))
        await asyncio.wait_for(started.wait(), timeout=2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.uow.commit.assert_not_awaited()
        self.uow.rollback.assert_awaited_once()
        self.db.close.assert_awaited_once()

    async def test_cancelled_job_rolls_back_without_retry(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.uow.jobs.get_due_job_ids.return_value = [1]
        self.uow.jobs.get_job_by_id.return_value = ScheduledJob(
            id=1, handler="test", run_at=now, schedule=Schedule.once(now).to_string(),
        )
        factory = Mock()
        factory.build.return_value.handle = AsyncMock(side_effect=asyncio.CancelledError)
        with self.assertRaises(asyncio.CancelledError):
            await JobRunner(self.factory, factory).run_pending(now=now)
        self.uow.jobs.get_job_by_id.assert_awaited_once()
        self.uow.commit.assert_awaited_once()  # Due-job lookup only.
        self.uow.rollback.assert_awaited_once()
        self.assertEqual(self.db.close.await_count, 2)

    async def test_rollback_error_does_not_mask_cancellation(self):
        self.uow.rollback.side_effect = RuntimeError("rollback failed")
        with self.assertLogs("frankiebotkit.controller.scope", level="ERROR"):
            with self.assertRaises(asyncio.CancelledError):
                async with managed_scope(self.factory):
                    raise asyncio.CancelledError
        self.db.close.assert_awaited_once()

    async def test_commit_error_rolls_back_and_closes(self):
        self.uow.commit.side_effect = RuntimeError("commit failed")
        with self.assertRaisesRegex(RuntimeError, "commit failed"):
            async with managed_scope(self.factory):
                pass
        self.uow.rollback.assert_awaited_once()
        self.db.close.assert_awaited_once()

    async def test_scope_setup_failure_closes_session(self):
        hooks = AppHooks(bot=object(), services_factory=Mock(side_effect=ValueError("setup failed")))
        factory = ScopeFactory(AsyncMock(return_value=self.db), hooks)
        with self.assertRaisesRegex(ValueError, "setup failed"):
            await factory.open()
        self.db.close.assert_awaited_once()
