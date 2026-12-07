"""Pluggable transport provider interfaces for modular Samsung TV adapters."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from ..models import AppInfo, PowerState


class PowerProvider(Protocol):
    async def async_power_on(self) -> None: ...
    async def async_power_off(self) -> None: ...


class VolumeProvider(Protocol):
    async def async_get_volume(self) -> int: ...
    async def async_set_volume(self, volume: int) -> int: ...
    async def async_get_mute(self) -> bool: ...
    async def async_set_mute(self, mute: bool) -> bool: ...


class SourceProvider(Protocol):
    async def async_set_input_source(self, source: str) -> str: ...


class KeyProvider(Protocol):
    async def async_send_key(self, key: str) -> None: ...


class AppStateProvider(Protocol):
    async def async_start(self) -> None: ...
    async def async_stop(self) -> None: ...
    async def async_get_state(self) -> dict[str, Any]: ...
    async def async_list_apps(self) -> list[AppInfo]: ...
    async def async_launch_app(self, app_id: str) -> None: ...
    async def async_kill_app(self, app_id: str) -> None: ...


EventCallback = Callable[[dict[str, Any]], Awaitable[None] | None]

__all__ = [
    "AppInfo",
    "AppStateProvider",
    "EventCallback",
    "KeyProvider",
    "PowerProvider",
    "PowerState",
    "SourceProvider",
    "VolumeProvider",
]
