from __future__ import annotations

import logging

from .registry import service_registry

logger = logging.getLogger(__name__)


class Services:
    def __init__(self, uow) -> None:
        self._uow = uow
        for service_name, service_cls in service_registry.items():
            try:
                instance = service_cls(uow)
            except TypeError:
                instance = service_cls()
            setattr(self, service_name, instance)
