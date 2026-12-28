import asyncio
import datetime as dt
import unittest
from unittest.mock import AsyncMock, Mock

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from frankiebotkit import AppHooks, Day, EveryHour, EveryMonth, JobHandler, Minute, Schedule, ScopeFactory, Year
from frankiebotkit.db.models import Base, ScheduledJob
from frankiebotkit.controller.scope import managed_scope
from frankiebotkit.jobs.runner import JobRunner
from frankiebotkit.schedule import schedule_from_datetime


class ReminderPayload(BaseModel):
    when: dt.datetime


class Reminder(JobHandler[ReminderPayload]):
    job_type = "tests.reminder"
    payload_model = ReminderPayload

    async def handle(self):
        self.payload.when += dt.timedelta(days=1)


class Counter(JobHandler):
    job_type = "tests.counter"

    async def handle(self):
        self.payload["stats"]["sent"] += 1


class JobRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite://")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        self.session = async_sessionmaker(engine)

        async def open_session():
            return self.session()

        self.factory = ScopeFactory(open_session, AppHooks(bot=object()))
        self.other_factory = ScopeFactory(open_session, AppHooks(bot=object()))
        self.now = dt.datetime(2026, 1, 31, tzinfo=dt.timezone.utc)
        self.schedule = Schedule(dt.datetime(2026, 1, 1), [EveryMonth(1), Day(31)]).to_string()
        self.handler = Mock(schedule=self.schedule, timezone="UTC", handle=AsyncMock())
        self.handler.export_payload.return_value = {"sent": True}
        self.handlers = Mock()
        self.handlers.build.return_value = self.handler
        self.runner = JobRunner(self.factory, self.handlers, now_func=lambda: self.now)

    async def add_job(self, run_at, *, handler="test", payload=None, timezone="UTC", job_id=1):
        async with self.session() as db:
            db.add(ScheduledJob(
                id=job_id, handler=handler, payload=payload or {}, schedule=self.schedule,
                timezone=timezone, run_at=run_at,
            ))
            await db.commit()

    async def test_enqueue_explicit_run_at_preserves_instant(self):
        self.now = dt.datetime(2026, 2, 1, 8, 59, tzinfo=dt.timezone.utc)
        self.schedule = Schedule.once(dt.datetime(2026, 2, 1, 9)).to_string()
        self.handler.schedule = self.schedule
        for job_id, run_at in enumerate((
            dt.datetime(2026, 2, 1, 12, tzinfo=dt.timezone(dt.timedelta(hours=3))),
            dt.datetime(2026, 2, 1, 9, tzinfo=dt.timezone.utc),
            dt.datetime(2026, 2, 1, 9),
        ), start=1):
            async with managed_scope(self.factory) as scope:
                scope.uow.jobs.add_job(ScheduledJob(
                    id=job_id, handler="test", payload={}, schedule=self.schedule,
                    timezone="UTC", run_at=run_at,
                ))
        async with self.session() as db:
            for job_id in (1, 2, 3):
                self.assertEqual((await db.get(ScheduledJob, job_id)).run_at, dt.datetime(2026, 2, 1, 9))
        self.assertEqual(await self.runner.run_pending(), 0)
        self.now += dt.timedelta(minutes=1)
        self.assertEqual(await self.runner.run_pending(), 3)
        self.assertEqual(self.handler.handle.await_count, 3)

    async def test_invalid_persisted_schedule_never_dispatches(self):
        self.schedule = "2026-01-01T00:00:00#month=13;day=1"
        await self.add_job(self.now)
        for count, minutes in enumerate((1, 5, None), start=1):
            with self.assertLogs("frankiebotkit.jobs.runner", level="ERROR"):
                self.assertEqual(await self.runner.run_pending(), 0)
            self.handlers.build.assert_not_called()
            self.handler.handle.assert_not_awaited()
            async with self.session() as db:
                job = await db.get(ScheduledJob, 1)
                self.assertEqual(job.failure_count, count)
                if minutes is None:
                    self.assertIsNotNone(job.failed_at)
                else:
                    self.now += dt.timedelta(minutes=minutes)
                    self.assertEqual(job.run_at, self.now.replace(tzinfo=None))
        self.assertEqual(await self.runner.run_pending(), 0)

    async def test_enqueue_rejects_invalid_schedule_even_with_explicit_run_at(self):
        async with managed_scope(self.factory) as scope:
            with self.assertRaises(ValueError):
                scope.uow.jobs.add_job(ScheduledJob(
                    id=1, handler="test", schedule="bad", timezone="UTC", run_at=self.now,
                ))
        async with self.session() as db:
            self.assertIsNone(await db.get(ScheduledJob, 1))

    async def test_custom_calculator_can_use_legacy_format(self):
        self.schedule = "custom format"
        self.handler.schedule = self.schedule
        await self.add_job(self.now)
        calculate = Mock(return_value=None)
        runner = JobRunner(self.factory, self.handlers, compute_next_run_func=calculate, now_func=lambda: self.now)
        self.assertEqual(await runner.run_pending(), 1)
        self.handler.handle.assert_awaited_once()
        calculate.assert_called_once()

    def test_set_schedule_validates_before_assignment(self):
        handler = Counter(scope=None, job_id=1, schedule=self.schedule, timezone="UTC", payload={})
        for invalid in ("bad", "v2:interval:0:2026-01-01T00:00:00", "2026-01-01T00:00:00#month=13;day=1", None):
            with self.assertRaises(ValueError):
                handler.set_schedule(invalid)
            self.assertEqual(handler.schedule, self.schedule)
        replacement = Schedule.once(self.now)
        handler.set_schedule(replacement)
        self.assertEqual(handler.schedule, replacement.to_string())
        handler.set_schedule(self.schedule)
        self.assertEqual(handler.schedule, self.schedule)

    async def test_clock_rollback_keeps_next_run_in_the_future(self):
        self.schedule = Schedule(dt.datetime(2026, 1, 1), [EveryHour(1), Minute(30)]).to_string()
        self.handler.schedule = self.schedule
        self.handler.timezone = "Europe/Berlin"
        self.now = dt.datetime(2026, 10, 25, 1, 10, tzinfo=dt.timezone.utc)
        await self.add_job(self.now, timezone=self.handler.timezone)
        self.assertEqual(await self.runner.run_pending(), 1)
        self.now += dt.timedelta(seconds=1)
        self.assertEqual(await self.runner.run_pending(), 0)
        async with self.session() as db:
            job = await db.get(ScheduledJob, 1)
            self.assertEqual(job.run_at, dt.datetime(2026, 10, 25, 1, 30))
        self.now = dt.datetime(2026, 10, 25, 1, 30, tzinfo=dt.timezone.utc)
        self.assertEqual(await self.runner.run_pending(), 1)
        self.assertEqual(await self.runner.run_pending(), 0)

    async def test_spring_gap_advances_without_replaying(self):
        self.schedule = Schedule(dt.datetime(2026, 1, 1), [EveryHour(1), Minute(30)]).to_string()
        self.handler.schedule = self.schedule
        self.handler.timezone = "Europe/Berlin"
        self.now = dt.datetime(2026, 3, 29, 0, 45, tzinfo=dt.timezone.utc)
        await self.add_job(None, timezone=self.handler.timezone)
        self.assertEqual(await self.runner.run_pending(), 0)
        self.now = dt.datetime(2026, 3, 29, 1, 30, tzinfo=dt.timezone.utc)
        self.assertEqual(await self.runner.run_pending(), 1)
        self.assertEqual(await self.runner.run_pending(), 0)
        self.handler.handle.assert_awaited_once()

    async def test_stop_finishes_current_job_and_leaves_the_rest_due(self):
        await self.add_job(self.now - dt.timedelta(minutes=1))
        await self.add_job(self.now, job_id=2)
        stop = asyncio.Event()
        self.handler.handle.side_effect = stop.set
        self.assertEqual(await self.runner.run_pending(stop_event=stop), 1)
        self.handler.handle.assert_awaited_once()
        self.assertEqual(await self.runner.run_pending(stop_event=stop), 0)
        self.assertEqual(await self.runner.run_pending(), 1)
        self.assertEqual(self.handler.handle.await_count, 2)

    async def test_typed_payload_round_trips_without_retry(self):
        await self.add_job(self.now, handler=Reminder.job_type, payload={"when": "2026-01-31T10:00:00"})
        runner = JobRunner(self.factory, now_func=lambda: self.now)
        self.assertEqual(await runner.run_pending(), 1)
        async with self.session() as db:
            job = await db.get(ScheduledJob, 1)
            self.assertEqual(job.payload, {"when": "2026-02-01T10:00:00"})
            self.assertEqual(job.failure_count, 0)

    async def test_nested_dict_mutation_persists(self):
        await self.add_job(self.now, handler=Counter.job_type, payload={"stats": {"sent": 0}})
        runner = JobRunner(self.factory, now_func=lambda: self.now)
        self.assertEqual(await runner.run_pending(), 1)
        async with self.session() as db:
            job = await db.get(ScheduledJob, 1)
            self.assertEqual(job.payload, {"stats": {"sent": 1}})

    async def test_overdue_one_time_job_runs_once_on_pickup(self):
        self.schedule = schedule_from_datetime(dt.datetime(2025, 12, 31, 23, 59)).to_string()
        self.handler.schedule = self.schedule
        await self.add_job(None)
        self.assertEqual(await self.runner.run_pending(), 1)
        self.assertEqual(await self.runner.run_pending(), 0)
        self.handler.handle.assert_awaited_once()
        async with self.session() as db:
            self.assertIsNone(await db.get(ScheduledJob, 1))

    async def test_overdue_first_pickup_failure_waits_for_retry(self):
        self.schedule = Schedule(dt.datetime(2026, 1, 1), [Day(2)]).to_string()
        self.handler.schedule = self.schedule
        self.handler.handle.side_effect = [RuntimeError("temporary"), None]
        await self.add_job(None)
        with self.assertLogs("frankiebotkit.jobs.runner", level="ERROR"):
            self.assertEqual(await self.runner.run_pending(), 0)
        self.handler.handle.assert_awaited_once()
        self.assertEqual(await self.runner.run_pending(), 0)
        self.now += dt.timedelta(minutes=1)
        self.assertEqual(await self.runner.run_pending(), 1)
        self.assertEqual(await self.runner.run_pending(), 0)
        self.assertEqual(self.handler.handle.await_count, 2)

    async def test_future_one_time_job_waits_until_due(self):
        self.schedule = schedule_from_datetime(dt.datetime(2026, 2, 1, 10)).to_string()
        self.handler.schedule = self.schedule
        await self.add_job(None)
        self.assertEqual(await self.runner.run_pending(), 0)
        self.handler.handle.assert_not_awaited()
        async with self.session() as db:
            job = await db.get(ScheduledJob, 1)
            self.assertEqual(job.run_at, dt.datetime(2026, 2, 1, 10))
        self.now = dt.datetime(2026, 2, 1, 10, 0, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(await self.runner.run_pending(), 1)
        self.assertEqual(await self.runner.run_pending(), 0)
        self.handler.handle.assert_awaited_once()

    async def test_expired_nested_recurrence_stays_finished(self):
        self.schedule = Schedule(dt.datetime(2025, 1, 1), [Year(2025), EveryMonth(1), Day(1)]).to_string()
        await self.add_job(None)
        self.assertEqual(await self.runner.run_pending(), 0)
        self.handler.handle.assert_not_awaited()
        async with self.session() as db:
            self.assertIsNone(await db.get(ScheduledJob, 1))

    async def test_stale_failure_after_other_worker_succeeds(self):
        await self.add_job(self.now)
        self.handler.handle.side_effect = [RuntimeError("first worker failed"), None]
        close_err = self.factory.close_err

        async def rollback_then_run_other_worker(scope, exc):
            await close_err(scope, exc)
            # Force the second worker to commit in the gap before retry persistence.
            other = JobRunner(self.other_factory, self.handlers, now_func=lambda: self.now)
            self.second_result = await other.run_pending(now=self.now)

        self.factory.close_err = rollback_then_run_other_worker
        with self.assertLogs("frankiebotkit.jobs.runner", level="ERROR"):
            self.assertEqual(await self.runner.run_pending(now=self.now), 0)
        self.assertEqual(self.second_result, 1)
        async with self.session() as db:
            job = await db.get(ScheduledJob, 1)
            self.assertEqual(job.run_at, dt.datetime(2026, 3, 31))
            self.assertEqual(job.payload, {"sent": True})
            self.assertEqual(job.failure_count, 0)
            self.assertIsNone(job.last_error)
            self.assertIsNone(job.failed_at)

    async def test_first_run_rollback_retries_then_dead_letters(self):
        await self.add_job(None)
        self.handler.handle.side_effect = RuntimeError("handler failed")
        for count, minutes in enumerate((1, 5, None), start=1):
            with self.assertLogs("frankiebotkit.jobs.runner", level="ERROR"):
                self.assertEqual(await self.runner.run_pending(now=self.now), 0)
            async with self.session() as db:
                job = await db.get(ScheduledJob, 1)
                self.assertEqual(job.failure_count, count)
                self.assertEqual(job.last_error, "RuntimeError: handler failed")
                if minutes is None:
                    self.assertIsNone(job.run_at)
                    self.assertEqual(job.failed_at, self.now.replace(tzinfo=None))
                else:
                    self.now += dt.timedelta(minutes=minutes)
                    self.assertEqual(job.run_at, self.now.replace(tzinfo=None))
                    self.assertIsNone(job.failed_at)
