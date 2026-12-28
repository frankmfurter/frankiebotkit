from __future__ import annotations

import asyncio
import datetime as dt
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .handlers import JobHandlerFactory
from .schedule_validation import validate_schedule
from ..controller.scope import managed_scope
from ..db.sqlite_scopes import SharedConnectionBusy
from ..schedule import Schedule
from ..timezone import resolve_timezone

if TYPE_CHECKING:
    from ..db.models import ScheduledJob


logger = logging.getLogger(__name__)

MAX_JOB_FAILURES = 3
JOB_RETRY_DELAYS = (dt.timedelta(minutes=1), dt.timedelta(minutes=5))


def _ensure_utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def compute_next_run(
    job: "ScheduledJob", current: dt.datetime, *, after_execution: bool = False,
) -> dt.datetime | None:
    schedule = validate_schedule(job.schedule)
    local = _ensure_utc(current).astimezone(resolve_timezone(job.timezone))
    if after_execution:
        occurrence = schedule.next_after(local)
    elif job.run_at is None:
        occurrence = schedule.get_initial_datetime(local)
    else:
        occurrence = schedule.next_at_or_after(local)
    return occurrence.astimezone(dt.timezone.utc) if occurrence is not None else None


def _normalize_schedule(value: Schedule | str | None, fallback: str) -> str:
    if value is None:
        return fallback
    if isinstance(value, Schedule):
        return Schedule.string_from_schedule(value)
    return value


@dataclass(frozen=True)
class _JobAttempt:
    run_at: dt.datetime | None
    failure_count: int
    updated_at: dt.datetime | None

    @classmethod
    def capture(cls, job: "ScheduledJob") -> "_JobAttempt":
        return cls(job.run_at, job.failure_count, getattr(job, "updated_at", None))


class JobRunner:
    def __init__(
        self,
        scope_factory,
        job_handler_factory=None,
        compute_next_run_func=None,
        now_func=None,
    ):
        self._scope_factory = scope_factory
        self._job_handler_factory = job_handler_factory or JobHandlerFactory()
        self._compute_next_run = compute_next_run_func or compute_next_run
        self._now = now_func or (lambda: dt.datetime.now(dt.timezone.utc))
        self._logger = logger

    async def run_pending(
        self,
        *,
        now: dt.datetime | None = None,
        limit: int | None = None,
        stop_event: asyncio.Event | None = None,
    ) -> int:
        if stop_event is not None and stop_event.is_set():
            return 0
        now_utc = _ensure_utc(now or self._now())
        job_ids = await self._load_due_job_ids(now_utc, limit=limit)
        if job_ids:
            self._logger.debug("Due jobs found: %s", len(job_ids))
        ran = 0
        for job_id in job_ids:
            if stop_event is not None and stop_event.is_set():
                break
            ran += await self._run_job(job_id, now_utc)
        if job_ids:
            self._logger.debug("Run pending jobs complete (ran=%s)", ran)
        return ran

    async def _load_due_job_ids(self, now_utc: dt.datetime, *, limit: int | None = None) -> list[int]:
        try:
            async with managed_scope(self._scope_factory, skip_locked=True) as scope:
                scope.uow.audit_source = "system_job"
                return await scope.uow.jobs.get_due_job_ids(now_utc, limit=limit)
        except SharedConnectionBusy:
            return []

    async def _run_job(self, job_id: int, now_utc: dt.datetime) -> int:
        scope_opened = False
        attempt = None
        try:
            async with managed_scope(self._scope_factory, skip_locked=True) as scope:
                scope_opened = True
                scope.uow.audit_source = "system_job"
                record = await scope.uow.jobs.get_job_by_id(
                    job_id,
                    for_update=True,
                    skip_locked=True,
                )
                if record is None:
                    self._logger.debug("Job %s not found, skipping", job_id)
                    return 0

                if record.failed_at is not None:
                    self._logger.debug("Job %s is dead-lettered, skipping", job_id)
                    return 0

                # Snapshot persisted state before computing a first run or invoking user code.
                attempt = _JobAttempt.capture(record)
                if record.run_at is None:
                    next_run = self._compute_next_run(record, now_utc)
                    if next_run is None:
                        self._logger.info("Job %s completed with no next run, deleting", job_id)
                        await scope.uow.jobs.delete_job_by_id(record.id)
                        return 0
                    record.run_at = next_run
                    if next_run > now_utc:
                        self._logger.debug("Job %s rescheduled for %s", job_id, next_run)
                        return 0
                else:
                    record_run_at = _ensure_utc(record.run_at)
                    if record_run_at > now_utc:
                        self._logger.debug("Job %s not due until %s", job_id, record_run_at)
                        return 0

                # A persisted explicit run_at bypasses initial occurrence
                # calculation. Validate before invoking any external effects.
                # Custom calculators may intentionally use their own formats.
                if self._compute_next_run is compute_next_run:
                    # Check occurrence calculation too. Some legacy strings
                    # parse successfully but contain impossible components.
                    compute_next_run(record, now_utc, after_execution=True)
                handler = self._job_handler_factory.build(scope, record)
                self._logger.info("Executing job %s (%s)", job_id, record.handler)
                await handler.handle()

                record.payload = handler.export_payload()
                record.schedule = _normalize_schedule(handler.schedule, record.schedule)
                record.timezone = handler.timezone or record.timezone
                record.failure_count = 0
                record.last_error = None
                record.failed_at = None

                executed_at = max(now_utc, _ensure_utc(self._now()))
                if self._compute_next_run is compute_next_run:
                    next_run = compute_next_run(record, executed_at, after_execution=True)
                else:
                    # Existing custom calculators take an inclusive lower bound.
                    next_run = self._compute_next_run(record, executed_at + dt.timedelta(microseconds=1))
                if next_run is None:
                    self._logger.info("Job %s completed with no next run, deleting", job_id)
                    await scope.uow.jobs.delete_job_by_id(record.id)
                else:
                    record.run_at = next_run
                    self._logger.debug("Job %s rescheduled for %s", job_id, next_run)

                return 1
        except SharedConnectionBusy:
            return 0
        except Exception as exc:
            if not scope_opened:
                raise
            self._logger.exception("Job %s failed", job_id)
            if attempt is not None:
                await self._record_failure(job_id, attempt, _ensure_utc(self._now()), exc)
            return 0

    async def _record_failure(
        self, job_id: int, attempt: _JobAttempt, now_utc: dt.datetime, exc: Exception
    ) -> None:
        """Only retry if the locked row still represents the failed attempt."""
        try:
            async with managed_scope(self._scope_factory) as scope:
                scope.uow.audit_source = "system_job"
                record = await scope.uow.jobs.get_job_by_id(job_id, for_update=True)
                if record is None or record.failed_at is not None or _JobAttempt.capture(record) != attempt:
                    self._logger.debug("Job %s changed after rollback, skipping stale failure", job_id)
                    return

                record.failure_count = int(record.failure_count or 0) + 1
                record.last_error = f"{type(exc).__name__}: {exc}"[:2000]
                if record.failure_count >= MAX_JOB_FAILURES:
                    record.failed_at = now_utc
                    record.run_at = None
                    self._logger.error(
                        "Job %s moved to dead letter after %s failures",
                        job_id,
                        record.failure_count,
                    )
                else:
                    delay = JOB_RETRY_DELAYS[min(record.failure_count - 1, len(JOB_RETRY_DELAYS) - 1)]
                    record.run_at = now_utc + delay
                    self._logger.warning(
                        "Job %s retry %s/%s scheduled for %s",
                        job_id,
                        record.failure_count,
                        MAX_JOB_FAILURES,
                        record.run_at,
                    )
        except Exception:
            self._logger.exception("Failed to persist retry state for job %s", job_id)
