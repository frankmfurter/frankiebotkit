import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from frankiebotkit.controller.scope import ScopeFactory


def make_factory(*, construction_error=None):
    db = SimpleNamespace(close=AsyncMock())
    uow = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())

    def make_uow(_db):
        if construction_error is not None:
            raise construction_error
        return uow

    hooks = SimpleNamespace(
        uow_factory=make_uow,
        telegram_gateway_factory=lambda **kwargs: object(),
        services_factory=lambda **kwargs: object(),
        flow_ops_factory=lambda **kwargs: object(),
    )
    return ScopeFactory(AsyncMock(return_value=db), hooks), db, uow


class ScopeLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_success_commits_and_closes(self):
        factory, db, uow = make_factory()
        async with factory.transaction():
            pass
        uow.commit.assert_awaited_once()
        uow.rollback.assert_not_awaited()
        db.close.assert_awaited_once()

    async def test_handler_cancellation_rolls_back_and_closes(self):
        factory, db, uow = make_factory()
        entered = asyncio.Event()

        async def run():
            async with factory.transaction():
                entered.set()
                await asyncio.Future()

        task = asyncio.create_task(run())
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        uow.rollback.assert_awaited_once()
        db.close.assert_awaited_once()

    async def test_construction_failure_closes_session_and_preserves_error(self):
        original = RuntimeError("construction failed")
        factory, db, _ = make_factory(construction_error=original)
        with self.assertRaises(RuntimeError) as raised:
            async with factory.transaction():
                pass
        self.assertIs(raised.exception, original)
        db.close.assert_awaited_once()

    async def test_commit_failure_rolls_back_closes_and_preserves_error(self):
        factory, db, uow = make_factory()
        original = RuntimeError("commit failed")
        uow.commit.side_effect = original
        async def broken_rollback():
            raise RuntimeError("rollback failed")
        uow.rollback.side_effect = broken_rollback
        with self.assertLogs("frankiebotkit.controller.scope", level="ERROR"):
            with self.assertRaises(RuntimeError) as raised:
                async with factory.transaction():
                    pass
        self.assertIs(raised.exception, original)
        uow.rollback.assert_awaited_once()
        db.close.assert_awaited_once()

    async def test_body_failure_survives_failed_rollback_and_close(self):
        factory, db, uow = make_factory()
        original = ValueError("handler failed")
        uow.rollback.side_effect = RuntimeError("rollback failed")
        db.close.side_effect = RuntimeError("close failed")
        with self.assertLogs("frankiebotkit.controller.scope", level="ERROR"):
            with self.assertRaises(ValueError) as raised:
                async with factory.transaction():
                    raise original
        self.assertIs(raised.exception, original)
        uow.rollback.assert_awaited_once()
        db.close.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
