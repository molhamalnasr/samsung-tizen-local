"""Sensor entities for Samsung Tizen Local."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SamsungTizenCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: SamsungTizenCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        ForegroundAppSensor(coordinator, entry),
        ActiveInputSensor(coordinator, entry),
        TVProfileSensor(coordinator, entry),
    ]
    if coordinator.soundbar_client is not None and coordinator.soundbar_state is not None:
        entities.append(SoundbarCodecSensor(coordinator, entry))
    async_add_entities(entities)


class ForegroundAppSensor(CoordinatorEntity[SamsungTizenCoordinator], SensorEntity):
    """Instant foreground app reported by the On-TV Agent."""

    _attr_has_entity_name = True
    _attr_name = "Foreground app"
    _attr_icon = "mdi:application"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_foreground_app"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def native_value(self) -> str | None:
        fg = self.coordinator.tv_state.foreground_app
        return fg.name if fg is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        fg = self.coordinator.tv_state.foreground_app
        return {
            "agent_paired": self.coordinator.agent_client is not None,
            "app_id": fg.app_id if fg else None,
            "package_id": fg.package_id if fg else None,
            "running_apps": [app.app_id for app in self.coordinator.tv_state.running_apps],
        }


class ActiveInputSensor(CoordinatorEntity[SamsungTizenCoordinator], SensorEntity):
    """Current HDMI / TV input reported via IP Control."""

    _attr_has_entity_name = True
    _attr_name = "Active input"
    _attr_icon = "mdi:hdmi-port"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_active_input"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def native_value(self) -> str | None:
        return self.coordinator.tv_state.input_source


class TVProfileSensor(CoordinatorEntity[SamsungTizenCoordinator], SensorEntity):
    """Selected TV generation profile."""

    _attr_has_entity_name = True
    _attr_name = "TV profile"
    _attr_icon = "mdi:television-guide"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_tv_profile"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def native_value(self) -> str:
        return self.coordinator.profile.profile_id


class SoundbarCodecSensor(CoordinatorEntity[SamsungTizenCoordinator], SensorEntity):
    """Active audio codec reported by the linked Samsung Soundbar (:1516 getCodec)."""

    _attr_has_entity_name = True
    _attr_name = "Audio codec"
    _attr_icon = "mdi:surround-sound"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_soundbar_codec"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, f"{entry.entry_id}_soundbar")})

    @property
    def native_value(self) -> str | None:
        sb = self.coordinator.soundbar_state
        return sb.codec if sb is not None else None
