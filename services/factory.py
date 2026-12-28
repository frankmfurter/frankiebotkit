from __future__ import annotations

import logging

from ..constructors import construct_registered
from .registry import service_registry

logger = logging.getLogger(__name__)


class Services:
    def __init__(self, uow) -> None:
        self._uow = uow
        for service_name, _ in service_registry.items():
            if hasattr(self, service_name):
                raise ValueError(f"Service name {service_name!r} conflicts with Services attributes")
        for service_name, service_cls in service_registry.items():
            instance = construct_registered(service_cls, (uow,), ())
            setattr(self, service_name, instance)
