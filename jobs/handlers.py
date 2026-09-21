from __future__ import annotations

import logging
from typing import Any, ClassVar, Generic, TYPE_CHECKING, TypeVar

from pydantic import BaseModel

from .registry import JobRegistry
from ..schedule import Schedule

if TYPE_CHECKING:
    from ..db.models import ScheduledJob

logger = logging.getLogger(__name__)

PayloadT = TypeVar("PayloadT", bound=BaseModel)


def _parse_payload(model_cls: type[PayloadT] | None, data: dict[str, Any] | PayloadT | None) -> PayloadT | dict[str, Any]:
    payload = data or {}
    if model_cls is None:
        if isinstance(payload, BaseModel):
            return payload.model_dump()
        if isinstance(payload, dict):
            return payload
        return {}
    if isinstance(payload, model_cls):
        return payload
    return model_cls.model_validate(payload)


class JobHandler(Generic[PayloadT]):
    job_type_prefix: str = ""
    job_type: ClassVar[str]
    payload_model: ClassVar[type[PayloadT] | None] = None

    def __init__(
        self,
        *,
        scope,
        job_id: int,
        schedule: str,
        timezone: str,
        payload: dict[str, Any] | PayloadT | None,
    ) -> None:
        self.scope = scope
        self.id = job_id
        self.schedule = schedule
        self.timezone = timezone
        self.payload = _parse_payload(self.payload_model, payload)

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)

        job_type_prefix = getattr(cls, "job_type_prefix", "")
        job_type = getattr(cls, "job_type", None)
        if not job_type:
            return

        if not isinstance(job_type, str):
            raise TypeError(f"{cls.__name__}.job_type must be a str")

        full_type = f"{job_type_prefix}.{job_type}" if job_type_prefix else job_type
        JobRegistry.register(full_type, cls)

    @classmethod
    def full_job_type(cls) -> str:
        prefix = getattr(cls, "job_type_prefix", "")
        if prefix:
            return f"{prefix}.{cls.job_type}"
        return cls.job_type

    def export_payload(self) -> dict[str, Any]:
        if isinstance(self.payload, BaseModel):
            return self.payload.model_dump()
        if isinstance(self.payload, dict):
            return self.payload
        return {}

    def set_schedule(self, schedule: Schedule | str) -> None:
        if isinstance(schedule, Schedule):
            self.schedule = Schedule.string_from_schedule(schedule)
            return
        self.schedule = schedule

    async def handle(self) -> None:
        raise NotImplementedError


class JobHandlerFactory:
    def build(self, scope, record: "ScheduledJob") -> JobHandler:
        handler_cls = JobRegistry.get(record.handler)
        if handler_cls is None:
            logger.error("Unknown job handler '%s'", record.handler)
            raise RuntimeError(f"Unknown job handler '{record.handler}'")
        logger.debug("Building job handler '%s' (job_id=%s)", record.handler, record.id)
        return handler_cls(
            scope=scope,
            job_id=record.id,
            schedule=record.schedule,
            timezone=record.timezone,
            payload=record.payload,
        )
