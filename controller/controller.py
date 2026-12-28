from __future__ import annotations

import asyncio
import logging
from typing import Any, TYPE_CHECKING

from .scope import ScopeFactory, managed_scope
from .router import Router
from ..jobs.runner import JobRunner

if TYPE_CHECKING:
    from ..hooks import AppHooks
    from telegram import Update


logger = logging.getLogger(__name__)


def _extract_user(update: "Update") -> Any | None:
    user = getattr(update, "effective_user", None)
    if user is not None:
        return user
    for attr in (
        "message",
        "callback_query",
        "inline_query",
        "edited_message",
        "channel_post",
        "edited_channel_post",
    ):
        obj = getattr(update, attr, None)
        candidate = getattr(obj, "from_user", None) if obj is not None else None
        if candidate is not None:
            return candidate
    return None


def _extract_chat_id(update: "Update") -> int | None:
    chat = getattr(update, "effective_chat", None)
    if chat is not None:
        return getattr(chat, "id", None)
    message = getattr(update, "message", None)
    if message is not None:
        return getattr(message, "chat_id", None)
    return None


class Controller:
    def __init__(
        self,
        hooks: "AppHooks | None" = None,
        db_session_factory: Any | None = None,
        *,
        scope_factory: ScopeFactory | None = None,
        router: Router | None = None,
        job_runner: JobRunner | None = None,
        job_poll_interval: float = 1.0,
        job_run_limit: int | None = None,
    ):
        if scope_factory is None:
            if hooks is None or db_session_factory is None:
                raise ValueError("Controller requires scope_factory or (hooks and db_session_factory)")
            scope_factory = ScopeFactory(db_session_factory, hooks)
        if router is None:
            if hooks is None:
                raise ValueError("Controller requires router or hooks")
            router = Router(hooks)
        self.bot = getattr(hooks, "bot", None)
        self.uses_default_telegram_gateway = getattr(hooks, "uses_default_telegram_gateway", False)
        self._scope_factory = scope_factory
        self._router = router
        self._job_runner = job_runner or JobRunner(self._scope_factory)
        self._job_poll_interval = max(job_poll_interval, 0.1)
        self._job_run_limit = job_run_limit
        self._jobs_task: asyncio.Task | None = None
        self._jobs_stop: asyncio.Event | None = None
        logger.debug(
            "Controller initialized (job_poll_interval=%s, job_run_limit=%s)",
            self._job_poll_interval,
            self._job_run_limit,
        )

    async def start_jobs(self) -> None:
        if self._jobs_task and not self._jobs_task.done():
            logger.debug("Job runner already running")
            return
        logger.info("Starting job runner")
        self._jobs_stop = asyncio.Event()
        self._jobs_task = asyncio.create_task(self._run_job_loop(), name="job-runner")

    async def stop_jobs(self) -> None:
        if self._jobs_task is None or self._jobs_stop is None:
            logger.debug("Job runner not running")
            return
        logger.info("Stopping job runner")
        self._jobs_stop.set()
        await asyncio.shield(self._jobs_task)

    async def _run_job_loop(self) -> None:
        assert self._jobs_stop is not None
        logger.info("Job runner loop started")
        while not self._jobs_stop.is_set():
            try:
                # Custom runners may only support the original limit keyword.
                if type(self._job_runner) is JobRunner:
                    await self._job_runner.run_pending(limit=self._job_run_limit, stop_event=self._jobs_stop)
                else:
                    await self._job_runner.run_pending(limit=self._job_run_limit)
            except Exception:
                logger.exception("Job runner loop failed")
            try:
                await asyncio.wait_for(self._jobs_stop.wait(), timeout=self._job_poll_interval)
            except asyncio.TimeoutError:
                continue
        logger.info("Job runner loop stopped")

    async def handle_update(self, update: "Update", context: Any | None = None) -> None:
        update_id = getattr(update, "update_id", None)
        chat_id = _extract_chat_id(update)
        logger.info("Handling update %s (chat_id=%s)", update_id, chat_id)
        try:
            async with managed_scope(self._scope_factory) as scope:
                scope.uow.audit_source = "telegram_bot"
                user = _extract_user(update)
                if user is not None and hasattr(scope.uow, "users"):
                    await scope.uow.users.upsert_from_telegram(user)
                    user_id = getattr(user, "id", None)
                    if isinstance(user_id, int):
                        scope.uow.audit_actor_user_id = user_id

                handler = await self._router.route(scope, update)
                await handler.handle(scope, update)
            logger.debug("Update %s handled successfully", update_id)
        except Exception:
            logger.exception("Failed to handle update %s (chat_id=%s)", update_id, chat_id)
            raise
