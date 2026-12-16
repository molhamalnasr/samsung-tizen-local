"""Switch platform for Samsung The Frame Art Mode."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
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
    """Set up Art Mode switch on Frame TVs or Ambient Mode switch on non-Frame TVs."""
    coordinator: SamsungTizenCoordinator = hass.data[DOMAIN][entry.entry_id]
    if coordinator.capabilities.frame_tv_support:
        async_add_entities([SamsungTizenArtModeSwitch(coordinator, entry)])
    else:
        async_add_entities([SamsungTizenAmbientModeSwitch(coordinator, entry)])


class SamsungTizenAmbientModeSwitch(CoordinatorEntity[SamsungTizenCoordinator], SwitchEntity):
    """Toggle Samsung Ambient Mode (KEY_AMBIENT / KEY_EXIT) with live Agent detection."""

    _attr_has_entity_name = True
    _attr_translation_key = "ambient_mode"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_ambient_mode"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.tv_name,
            manufacturer="Samsung",
            model=coordinator.tv_state.model_name or coordinator.profile.display_name,
        )

    @property
    def available(self) -> bool:
        return self.coordinator.tv_state.power == PowerState.ON

    @property
    def is_on(self) -> bool:
        return self.coordinator.tv_state.ambient_mode_on

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {}
        if self.coordinator.ambient_previous_app_name:
            attrs["previous_app"] = self.coordinator.ambient_previous_app_name
        if self.coordinator.ambient_previous_app_id:
            attrs["previous_app_id"] = self.coordinator.ambient_previous_app_id
        return attrs

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_enter_ambient_mode()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_exit_ambient_mode()


class SamsungTizenArtModeSwitch(CoordinatorEntity[SamsungTizenCoordinator], SwitchEntity):
    """Toggle Samsung The Frame Art Mode on or off over wss://:8002."""

    _attr_has_entity_name = True
    _attr_translation_key = "art_mode"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_art_mode"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.tv_name,
            manufacturer="Samsung",
            model=coordinator.tv_state.model_name or coordinator.profile.display_name,
        )

    @property
    def available(self) -> bool:
        return (
            self.coordinator.capabilities.frame_tv_support
            and self.coordinator.tv_state.power
            in (
                PowerState.ON,
                PowerState.STANDBY,
            )
        )

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.tv_state.art_mode_on

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {}
        if self.coordinator.tv_state.current_artwork_id:
            attrs["current_artwork_id"] = self.coordinator.tv_state.current_artwork_id
        return attrs

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_art_mode(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_art_mode(False)
