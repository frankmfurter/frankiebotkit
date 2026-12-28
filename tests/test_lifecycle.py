import asyncio
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from telegram import Bot

from frankiebotkit import AppHooks, Controller, build_ptb_app


TOKEN = "1234:test"


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_application_uses_gateway_bot(self):
        bot = Bot(TOKEN)
        controller = Controller(AppHooks(bot=bot), AsyncMock())
        app = build_ptb_app(TOKEN, controller)
        self.assertIs(app.bot, bot)
        self.assertIs(app.updater.bot, bot)

    async def test_custom_gateway_keeps_token_based_polling(self):
        gateway = Mock()
        hooks = AppHooks(telegram_gateway_factory=gateway)
        controller = Controller(hooks, AsyncMock())
        app = build_ptb_app(TOKEN, controller)
        self.assertEqual(app.bot.token, TOKEN)
        gateway.assert_not_called()

    async def test_default_gateway_rejects_mismatched_polling_token(self):
        controller = Controller(AppHooks(bot=Bot("9999:other")), AsyncMock())
        with self.assertRaises(ValueError) as raised:
            build_ptb_app(TOKEN, controller)
        self.assertNotIn(TOKEN, str(raised.exception))
        self.assertNotIn("9999:other", str(raised.exception))

    async def test_default_gateway_rejects_mismatched_duck_typed_bot_token(self):
        controller = Controller(AppHooks(bot=SimpleNamespace(token="9999:other")), AsyncMock())
        with self.assertRaises(ValueError) as raised:
            build_ptb_app(TOKEN, controller)
        self.assertNotIn(TOKEN, str(raised.exception))
        self.assertNotIn("9999:other", str(raised.exception))

    async def test_replacing_default_hooks_rebinds_gateway_to_new_bot(self):
        original = AppHooks(bot=Bot(TOKEN))
        new_bot = Bot("9999:other")
        hooks = replace(original, bot=new_bot)
        self.assertTrue(hooks.uses_default_telegram_gateway)
        self.assertIs(hooks.telegram_gateway_factory()._bot, new_bot)
        app = build_ptb_app(new_bot.token, Controller(hooks, AsyncMock()))
        self.assertIs(app.bot, hooks.telegram_gateway_factory()._bot)
        with self.assertRaises(ValueError):
            build_ptb_app(TOKEN, Controller(hooks, AsyncMock()))
        self.assertIs(original.telegram_gateway_factory()._bot, original.bot)

    async def test_replacing_custom_hooks_preserves_custom_factory(self):
        factory = Mock()
        hooks = replace(AppHooks(bot=Bot(TOKEN), telegram_gateway_factory=factory), bot=Bot("9999:other"))
        self.assertFalse(hooks.uses_default_telegram_gateway)
        self.assertIs(hooks.telegram_gateway_factory, factory)

    async def test_custom_gateway_allows_different_polling_token(self):
        gateway = Mock()
        controller = Controller(AppHooks(bot=Bot("9999:other"), telegram_gateway_factory=gateway), AsyncMock())
        app = build_ptb_app(TOKEN, controller)
        self.assertEqual(app.bot.token, TOKEN)
        gateway.assert_not_called()

    async def test_stops_once_before_bot_shutdown_and_supports_custom_runner(self):
        started = asyncio.Event()

        async def run_pending(*, limit):
            started.set()

        runner = Mock()
        runner.run_pending = AsyncMock(side_effect=run_pending)
        controller = Controller(AppHooks(bot=Bot(TOKEN)), AsyncMock(), job_runner=runner, job_run_limit=3)
        controller.stop_jobs = AsyncMock(wraps=controller.stop_jobs)
        app = build_ptb_app(TOKEN, controller)
        await app.post_init(app)
        await asyncio.wait_for(started.wait(), timeout=2)
        await app.post_stop(app)
        self.assertTrue(controller._jobs_task.done())
        await app.post_shutdown(app)
        controller.stop_jobs.assert_awaited_once()
        runner.run_pending.assert_awaited_once_with(limit=3)

    async def test_startup_failure_falls_back_to_post_shutdown(self):
        controller = AsyncMock()
        app = build_ptb_app(TOKEN, controller)
        await app.post_init(app)
        await app.post_shutdown(app)
        controller.start_jobs.assert_awaited_once()
        controller.stop_jobs.assert_awaited_once()

    async def test_stop_skips_remaining_jobs_in_batch(self):
        controller = Controller(AppHooks(bot=Bot(TOKEN)), AsyncMock())
        runner = controller._job_runner
        runner._load_due_job_ids = AsyncMock(return_value=[1, 2])
        started = asyncio.Event()
        release = asyncio.Event()

        async def run_job(job_id, now):
            started.set()
            await release.wait()
            return 1

        runner._run_job = AsyncMock(side_effect=run_job)
        await controller.start_jobs()
        await asyncio.wait_for(started.wait(), timeout=2)
        stopping = asyncio.create_task(controller.stop_jobs())
        await asyncio.wait_for(controller._jobs_stop.wait(), timeout=2)
        release.set()
        await asyncio.wait_for(stopping, timeout=2)
        runner._run_job.assert_awaited_once()
        self.assertEqual(runner._run_job.await_args.args[0], 1)

    async def test_cancelled_stop_does_not_cancel_running_job(self):
        started = asyncio.Event()
        release = asyncio.Event()
        completed = asyncio.Event()

        async def run_pending(*, limit):
            started.set()
            await release.wait()
            completed.set()

        runner = Mock()
        runner.run_pending = AsyncMock(side_effect=run_pending)
        controller = Controller(AppHooks(bot=Bot(TOKEN)), AsyncMock(), job_runner=runner)
        await controller.start_jobs()
        await asyncio.wait_for(started.wait(), timeout=2)
        original = controller._jobs_task
        stopping = asyncio.create_task(controller.stop_jobs())
        try:
            await asyncio.wait_for(controller._jobs_stop.wait(), timeout=2)
            stopping.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await stopping
            self.assertFalse(original.done())
        finally:
            release.set()
            await asyncio.wait_for(controller.stop_jobs(), timeout=2)
        self.assertTrue(completed.is_set())
        self.assertTrue(original.done())
        self.assertFalse(original.cancelled())
        runner.run_pending.assert_awaited_once()
