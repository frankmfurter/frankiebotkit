import asyncio
import datetime as dt
import unittest

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from frankiebotkit import AppHooks, ScopeFactory
from frankiebotkit.controller.scope import managed_scope
from frankiebotkit.db.models import Base, ScheduledJob
from frankiebotkit.jobs.runner import JobRunner, _JobAttempt


class SQLiteScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite://")
        self.addAsyncCleanup(self.engine.dispose)
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(self.engine)

        async def open_session():
            return self.sessions()

        self.first = ScopeFactory(open_session, AppHooks(bot=object()))
        self.second = ScopeFactory(open_session, AppHooks(bot=object()))
        self.now = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        async with self.sessions() as session:
            session.add_all([
                ScheduledJob(id=i, handler="test", schedule="test", payload={"value": "original"}, run_at=self.now)
                for i in (1, 2)
            ])
            await session.commit()

    async def test_reader_cannot_commit_another_scopes_rolled_back_write(self):
        started = asyncio.Event()
        release = asyncio.Event()
        reader_started = asyncio.Event()

        async def writer():
            with self.assertRaisesRegex(ValueError, "rollback"):
                async with managed_scope(self.first) as scope:
                    job = await scope.uow.jobs.get_job_by_id(1, for_update=True)
                    job.payload = {"value": "uncommitted"}
                    await scope.uow.flush()
                    started.set()
                    await release.wait()
                    raise ValueError("rollback")

        async def reader():
            reader_started.set()
            async with managed_scope(self.second) as scope:
                return (await scope.uow.jobs.get_job_by_id(1)).payload

        write_task = asyncio.create_task(writer())
        await asyncio.wait_for(started.wait(), 2)
        read_task = asyncio.create_task(reader())
        await asyncio.wait_for(reader_started.wait(), 2)
        await asyncio.sleep(0)
        self.assertFalse(read_task.done())
        release.set()
        await asyncio.wait_for(write_task, 2)
        self.assertEqual(await asyncio.wait_for(read_task, 2), {"value": "original"})
        async with self.sessions() as session:
            self.assertEqual((await session.get(ScheduledJob, 1)).payload, {"value": "original"})

    async def test_failure_waits_for_unrelated_claim_and_persists_retry(self):
        async with managed_scope(self.first) as scope:
            attempt = _JobAttempt.capture(await scope.uow.jobs.get_job_by_id(1))
        claimed = asyncio.Event()
        release = asyncio.Event()

        async def claim_other_job():
            async with managed_scope(self.first) as scope:
                await scope.uow.jobs.get_job_by_id(2, for_update=True)
                claimed.set()
                await release.wait()

        owner = asyncio.create_task(claim_other_job())
        await asyncio.wait_for(claimed.wait(), 2)
        runner = JobRunner(self.second, now_func=lambda: self.now)
        failure = asyncio.create_task(runner._record_failure(1, attempt, self.now, RuntimeError("failed")))
        await asyncio.sleep(0)
        self.assertFalse(failure.done())
        release.set()
        await asyncio.wait_for(asyncio.gather(owner, failure), 2)
        async with self.sessions() as session:
            job = await session.get(ScheduledJob, 1)
            self.assertEqual(job.failure_count, 1)
            self.assertEqual(job.last_error, "RuntimeError: failed")
            self.assertEqual(job.run_at, (self.now + dt.timedelta(minutes=1)).replace(tzinfo=None))

    async def test_poll_skips_busy_connection_and_nested_scope_fails_fast(self):
        async with managed_scope(self.first):
            self.assertEqual(await JobRunner(self.second).run_pending(now=self.now), 0)
            with self.assertRaisesRegex(RuntimeError, "Nested scopes"):
                async with managed_scope(self.second):
                    self.fail("nested scope opened")
        async with managed_scope(self.second):
            pass

    async def test_cancelled_waiter_and_owner_release_connection(self):
        entered = asyncio.Event()

        async def owner():
            async with managed_scope(self.first):
                entered.set()
                await asyncio.Event().wait()

        async def waiter():
            async with managed_scope(self.second):
                pass

        holding = asyncio.create_task(owner())
        await asyncio.wait_for(entered.wait(), 2)
        waiting = asyncio.create_task(waiter())
        await asyncio.sleep(0)
        waiting.cancel()
        holding.cancel()
        for task in (waiting, holding):
            with self.assertRaises(asyncio.CancelledError):
                await task
        await asyncio.wait_for(waiter(), 2)

    async def test_setup_failure_releases_connection(self):
        def fail_services(**kwargs):
            raise ValueError("setup failed")

        async def open_session():
            return self.sessions()

        broken = ScopeFactory(open_session, AppHooks(bot=object(), services_factory=fail_services))
        with self.assertRaisesRegex(ValueError, "setup failed"):
            async with managed_scope(broken):
                self.fail("scope opened")
        async with asyncio.timeout(2):
            async with managed_scope(self.second):
                pass

    async def test_injected_factory_with_original_open_signature(self):
        class Adapter:
            async def open(adapter):
                return await self.first.open()

            async def close_ok(adapter, scope):
                await self.first.close_ok(scope)

            async def close_err(adapter, scope, exc):
                await self.first.close_err(scope, exc)

        async with managed_scope(Adapter(), skip_locked=True) as scope:
            self.assertIsNotNone(await scope.uow.jobs.get_job_by_id(1))
