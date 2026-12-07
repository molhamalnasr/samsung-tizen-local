"""RemoteEntity for Samsung Tizen Local."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.components.remote import RemoteEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SamsungTizenCoordinator
from .models import PowerState


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: SamsungTizenCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([SamsungTizenRemote(coordinator, entry)])


class SamsungTizenRemote(CoordinatorEntity[SamsungTizenCoordinator], RemoteEntity):
    """Remote entity supporting Samsung KEY_* commands and app activities."""

    _attr_has_entity_name = True
    _attr_name = "Remote"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_remote"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def is_on(self) -> bool:
        return self.coordinator.tv_state.power == PowerState.ON

    @property
    def current_activity(self) -> str | None:
        fg = self.coordinator.tv_state.foreground_app
        if fg is not None:
            return fg.name
        return self.coordinator.tv_state.input_source

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_power_on()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_power_off()

    async def async_send_command(self, command: Iterable[str], **kwargs: Any) -> None:
        for cmd in command:
            if cmd.startswith("app:"):
                await self.coordinator.async_launch_app(cmd[4:])
            else:
                await self.coordinator.async_send_key(cmd)
