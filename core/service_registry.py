"""Named application services. Replaces ad-hoc wiring; the CLI, GUI and
plugins host all look services up here instead of constructing them."""
from __future__ import annotations

from typing import Any, Dict, Iterator, Type, TypeVar

T = TypeVar("T")


class ServiceRegistry:
    def __init__(self) -> None:
        self._services: Dict[str, Any] = {}

    def register(self, name: str, service: Any) -> Any:
        if name in self._services:
            raise ValueError(f"service already registered: {name}")
        self._services[name] = service
        return service

    def get(self, name: str, expected: Type[T] = object) -> T:  # type: ignore[assignment]
        try:
            service = self._services[name]
        except KeyError:
            raise KeyError(f"unknown service: {name} (registered: {sorted(self._services)})") from None
        if not isinstance(service, expected):
            raise TypeError(f"service {name} is {type(service).__name__}, not {expected.__name__}")
        return service

    def __contains__(self, name: object) -> bool:
        return name in self._services

    def __iter__(self) -> Iterator[str]:
        return iter(sorted(self._services))
