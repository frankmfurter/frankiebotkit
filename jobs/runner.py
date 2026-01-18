
from __future__ import annotations

import datetime as dt
import logging
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from jobs.handlers import JobHandlerFactory
from schedule import Schedule

if TYPE_CHECKING:
    from db.models import ScheduledJob


logger = logging.getLogger(__name__)


def _ensure_utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _resolve_timezone(name: str | None) -> dt.tzinfo:
    if not name:
        return dt.timezone.utc
    try:
        return ZoneInfo(name)
    except Exception:
        logger.warning("Unknown timezone '%s', defaulting to UTC", name)
        return dt.timezone.utc


def compute_next_run(job: "ScheduledJob", current: dt.datetime) -> dt.datetime | None:
    schedule = Schedule.schedule_from_string(job.schedule)
    tz = _resolve_timezone(job.timezone)

    if schedule.origin_datetime.tzinfo is not None:
        schedule.origin_datetime = schedule.origin_datetime.astimezone(tz).replace(tzinfo=None)

    current_utc = _ensure_utc(current)
    current_local = current_utc.astimezone(tz).replace(tzinfo=None)
    next_local = schedule.get_next_datetime(current_local)
    if next_local is None:
        return None
    return next_local.replace(tzinfo=tz).astimezone(dt.timezone.utc)


def _normalize_schedule(value: Schedule | str | None, fallback: str) -> str:
    if value is None:
        return fallback
    if isinstance(value, Schedule):
        return Schedule.string_from_schedule(value)
    return value


class JobRunner:
    def __init__(self, scope_factory, job_handler_factory=None, compute_next_run_func=None):
        self._scope_factory = scope_factory
        self._job_handler_factory = job_handler_factory or JobHandlerFactory()
        self._compute_next_run = compute_next_run_func or compute_next_run
        self._logger = logger

    async def run_pending(self, *, now: dt.datetime | None = None, limit: int | None = None) -> int:
        now_utc = _ensure_utc(now or dt.datetime.now(dt.timezone.utc))
        job_ids = await self._load_due_job_ids(now_utc, limit=limit)
        ran = 0
        for job_id in job_ids:
            ran += await self._run_job(job_id, now_utc)
        return ran

    async def _load_due_job_ids(self, now_utc: dt.datetime, *, limit: int | None = None) -> list[int]:
        scope = await self._scope_factory.open()
        try:
            job_ids = await scope.uow.jobs.get_due_job_ids(now_utc, limit=limit)
            await self._scope_factory.close_ok(scope)
            return job_ids
        except Exception as exc:
            await self._scope_factory.close_err(scope, exc)
            raise

    async def _run_job(self, job_id: int, now_utc: dt.datetime) -> int:
        scope = await self._scope_factory.open()
        try:
            record = await scope.uow.jobs.get_job_by_id(job_id)
            if record is None:
                await self._scope_factory.close_ok(scope)
                return 0

            if record.run_at is None:
                next_run = self._compute_next_run(record, now_utc)
                if next_run is None:
                    await scope.uow.jobs.delete_job_by_id(record.id)
                    await self._scope_factory.close_ok(scope)
                    return 0
                record.run_at = next_run
                if next_run > now_utc:
                    await self._scope_factory.close_ok(scope)
                    return 0
            else:
                record_run_at = _ensure_utc(record.run_at)
                if record_run_at > now_utc:
                    await self._scope_factory.close_ok(scope)
                    return 0

            handler = self._job_handler_factory.build(scope, record)
            await handler.handle()

            record.payload = handler.export_payload()
            record.schedule = _normalize_schedule(handler.schedule, record.schedule)
            record.timezone = handler.timezone or record.timezone

            executed_at = dt.datetime.now(dt.timezone.utc)
            next_after = _ensure_utc(executed_at) + dt.timedelta(microseconds=1)
            next_run = self._compute_next_run(record, next_after)
            if next_run is None:
                await scope.uow.jobs.delete_job_by_id(record.id)
            else:
                record.run_at = next_run

            await self._scope_factory.close_ok(scope)
            return 1
        except Exception as exc:
            self._logger.exception("Job %s failed", job_id)
            await self._scope_factory.close_err(scope, exc)
            return 0
