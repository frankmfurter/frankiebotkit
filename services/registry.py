from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class ServiceRegistry:
    def __init__(self) -> None:
        self._registry: dict[str, type] = {}

    def register(self, name: str, service_cls: type) -> None:
        existing = self._registry.get(name)
        if existing and existing is not service_cls:
            raise RuntimeError(f"Duplicate service '{name}': {existing} vs {service_cls}")
        self._registry[name] = service_cls
        logger.debug("Registered service '%s' -> %s", name, service_cls)

    def get(self, name: str) -> type | None:
        return self._registry.get(name)

    def items(self):
        return self._registry.items()


service_registry = ServiceRegistry()


def service(name: str):
    def decorator(service_cls: type):
        service_registry.register(name, service_cls)
        return service_cls

    return decorator
