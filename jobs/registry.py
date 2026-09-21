from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .handlers import JobHandler

logger = logging.getLogger(__name__)

class JobRegistry:
    _by_type: dict[str, type["JobHandler[Any]"]] = {}

    @classmethod
    def register(cls, job_type: str, handler_cls: type[JobHandler]) -> None:
        existing = cls._by_type.get(job_type)
        if existing and existing is not handler_cls:
            raise RuntimeError(
                f"Duplicate job_type '{job_type}': {existing.__module__}.{existing.__name__} "
                f"vs {handler_cls.__module__}.{handler_cls.__name__}"
            )
        cls._by_type[job_type] = handler_cls
        logger.debug("Registered job handler '%s' -> %s", job_type, handler_cls)

    @classmethod
    def get(cls, job_type: str) -> type[JobHandler] | None:
        return cls._by_type.get(job_type)

