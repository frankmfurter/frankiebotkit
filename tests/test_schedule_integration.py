import asyncio
import datetime as dt
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from frankiebotkit import (
    AppHooks, EveryDay, Hour, JobHandler, Minute, Schedule, ScopeFactory,
    parse_schedule, schedule_from_datetime,
)
from frankiebotkit.controller.scope import managed_scope
from frankiebotkit.db.models import Base, ScheduledJob
from frankiebotkit.jobs.runner import JobRunner, compute_next_run


UTC = dt.timezone.utc


class NextRunTests(unittest.TestCase):
    def test_one_time_preserves_instant_despite_job_timezone(self):
        noon = dt.datetime(2026, 1, 5, 12, tzinfo=dt.timezone(dt.timedelta(hours=3)))
        job = ScheduledJob(schedule=schedule_from_datetime(noon).to_string(), timezone="UTC")
        self.assertEqual(
            compute_next_run(job, dt.datetime(2026, 1, 5, 8, tzinfo=UTC)),
            dt.datetime(2026, 1, 5, 9, tzinfo=UTC),
        )

    def test_interval_measures_elapsed_time_across_both_clock_changes(self):
        berlin = ZoneInfo("Europe/Berlin")
        for month, day in ((3, 29), (10, 25)):
            with self.subTest(month=month):
                start = dt.datetime(2026, month, day, 1, 45, tzinfo=berlin)
                step = dt.timedelta(minutes=90)
                schedule = Schedule.interval(step, start=start)
                first = start.astimezone(UTC)
                job = ScheduledJob(schedule=schedule.to_string(), timezone=berlin.key, run_at=first)
                # Polling a minute late must not move the original anchor.
                self.assertEqual(compute_next_run(job, first + dt.timedelta(minutes=1)), first + step)

    def test_calendar_keeps_local_hour_across_spring_gap(self):
        schedule = Schedule(dt.datetime(2026, 3, 1), [EveryDay(1), Hour(9), Minute(0)])
        before = dt.datetime(2026, 3, 28, 8, tzinfo=UTC)
        job = ScheduledJob(schedule=schedule.to_string(), timezone="Europe/Berlin", run_at=before)
        self.assertEqual(
            compute_next_run(job, before + dt.timedelta(seconds=1)),
            dt.datetime(2026, 3, 29, 7, tzinfo=UTC),
        )

    def test_daily_transition_uses_one_occurrence_per_local_day(self):
        schedule = Schedule(dt.datetime(2026, 1, 1), [EveryDay(1), Hour(2), Minute(30)])
        job = ScheduledJob(
            schedule=schedule.to_string(), timezone="Europe/Berlin",
            run_at=dt.datetime(2026, 10, 25, 0, 30, tzinfo=UTC),
        )
        self.assertEqual(
            compute_next_run(job, dt.datetime(2026, 10, 25, 1, 15, tzinfo=UTC), after_execution=True),
            dt.datetime(2026, 10, 26, 1, 30, tzinfo=UTC),
        )
        job.run_at = dt.datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
        self.assertEqual(
            compute_next_run(job, dt.datetime(2026, 3, 29, 1, 15, tzinfo=UTC)),
            job.run_at,
        )
        self.assertEqual(
            compute_next_run(job, job.run_at, after_execution=True),
            dt.datetime(2026, 3, 30, 0, 30, tzinfo=UTC),
        )

    def test_legacy_recurring_schedule_skips_missed_first_run(self):
        job = ScheduledJob(
            schedule="2025-01-01T00:00:00#every_day=1;hour=10;minute=0",
            timezone="UTC",
        )
        self.assertEqual(
            compute_next_run(job, dt.datetime(2026, 1, 5, 10, 5, tzinfo=UTC)),
            dt.datetime(2026, 1, 6, 10, tzinfo=UTC),
        )


class PickupReminder(JobHandler):
    job_type = "tests.pickup_reminder"

    async def handle(self):
        pass


class SchedulePickupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await self.setup_database(create_async_engine("sqlite+aiosqlite://"))

    async def setup_database(self, engine):
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(engine)

        async def open_session():
            return self.sessions()

        self.factory = ScopeFactory(open_session, AppHooks(bot=object()))
        self.request = dt.datetime(2026, 1, 5, 9, 55, tzinfo=UTC)
        self.poll = dt.datetime(2026, 1, 5, 10, 5, tzinfo=UTC)
        self.runner = JobRunner(self.factory, now_func=lambda: self.poll)

    async def test_parsed_and_legacy_one_time_jobs_fire_once_after_late_first_poll(self):
        parsed = parse_schedule("в 10:00", now=self.request.replace(tzinfo=None))
        legacy = "2026-01-05T09:55:00#year=2026;month=1;day=5;hour=10;minute=0;second=0"
        async with self.sessions() as db:
            for job_id, encoded in enumerate((parsed.to_string(), legacy), start=1):
                db.add(ScheduledJob(
                    id=job_id, handler=PickupReminder.job_type, schedule=encoded, timezone="UTC",
                ))
            await db.commit()

        with patch.object(PickupReminder, "handle", new_callable=AsyncMock) as handle:
            self.assertEqual(await self.runner.run_pending(), 2)
            self.assertEqual(await self.runner.run_pending(now=self.poll + dt.timedelta(days=1)), 0)
            self.assertEqual(handle.await_count, 2)
        async with self.sessions() as db:
            for job_id in (1, 2):
                self.assertIsNone(await db.get(ScheduledJob, job_id))

    async def test_enqueued_calendar_persists_first_run_before_late_poll(self):
        schedule = parse_schedule("каждый день в 10:00", now=self.request)
        job = ScheduledJob(
            id=1, handler=PickupReminder.job_type, schedule=schedule.to_string(), timezone="UTC",
        )
        async with managed_scope(self.factory) as scope:
            scope.uow.jobs.add_job(job, now=self.request)

        async with self.sessions() as db:
            stored = await db.get(ScheduledJob, 1)
            self.assertEqual(stored.run_at, dt.datetime(2026, 1, 5, 10))
        with patch.object(PickupReminder, "handle", new_callable=AsyncMock) as handle:
            self.assertEqual(await self.runner.run_pending(), 1)
            self.assertEqual(await self.runner.run_pending(), 0)
            handle.assert_awaited_once()
        async with self.sessions() as db:
            stored = await db.get(ScheduledJob, 1)
            self.assertEqual(stored.run_at, dt.datetime(2026, 1, 6, 10))

    async def test_late_interval_executes_once_and_keeps_anchor(self):
        parsed = parse_schedule("каждые 90 минут", now=self.request)
        job = ScheduledJob(
            id=1, handler=PickupReminder.job_type, schedule=parsed.to_string(), timezone="UTC",
        )
        async with managed_scope(self.factory) as scope:
            scope.uow.jobs.add_job(job, now=self.request)
        # 11:25 and 12:55 were missed. The next anchored run is at 14:25.
        self.poll = self.request + dt.timedelta(hours=4)
        with patch.object(PickupReminder, "handle", new_callable=AsyncMock) as handle:
            self.assertEqual(await self.runner.run_pending(), 1)
            self.assertEqual(await self.runner.run_pending(), 0)
            handle.assert_awaited_once()
        async with self.sessions() as db:
            stored = await db.get(ScheduledJob, 1)
            self.assertEqual(stored.run_at, dt.datetime(2026, 1, 5, 14, 25))

    async def test_sqlite_file_skips_contended_job(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        # Force two physical connections, with a fail-fast writer timeout.
        await self.setup_database(create_async_engine(
            f"sqlite+aiosqlite:///{directory.name}/jobs.db", connect_args={"timeout": 0}
        ))
        await self.check_concurrent_runners()

    async def test_sqlite_shared_memory_skips_contended_job(self):
        await self.check_concurrent_runners()

    async def check_concurrent_runners(self):
        rule = Schedule.interval(dt.timedelta(hours=1), start=self.request)
        async with self.sessions() as db:
            db.add(ScheduledJob(id=1, handler=PickupReminder.job_type,
                                schedule=rule.to_string(), timezone="UTC", run_at=self.request))
            await db.commit()

        entered = asyncio.Event()
        release = asyncio.Event()
        invocations = []

        async def hold_first(handler):
            invocations.append(handler.id)
            if len(invocations) == 1:
                entered.set()
                await release.wait()

        other = JobRunner(self.factory, now_func=lambda: self.poll)
        with patch.object(PickupReminder, "handle", hold_first):
            first = asyncio.create_task(self.runner.run_pending())
            try:
                await asyncio.wait_for(entered.wait(), 3)
                self.assertEqual(await asyncio.wait_for(other.run_pending(), 2), 0)
                # The second poll may already have read the ID before the lock.
                self.assertEqual(await asyncio.wait_for(other._run_job(1, self.poll), 2), 0)
            finally:
                release.set()
                completed = await asyncio.wait_for(first, 3)
            self.assertEqual(completed, 1)
            self.assertEqual(await other.run_pending(), 0)
        self.assertEqual(invocations, [1])
        async with self.sessions() as db:
            job = await db.get(ScheduledJob, 1)
            self.assertEqual(job.run_at, dt.datetime(2026, 1, 5, 10, 55))
            self.assertEqual(job.failure_count, 0)
