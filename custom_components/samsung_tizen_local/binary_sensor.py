"""Diagnostic BinarySensor entities for Samsung Tizen Local."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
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
    entities: list[BinarySensorEntity] = [
        DaemonConnectedBinarySensor(coordinator, entry),
        IpControlConnectedBinarySensor(coordinator, entry),
    ]
    if coordinator.soundbar_client is not None and coordinator.soundbar_state is not None:
        entities.append(SoundbarConnectedBinarySensor(coordinator, entry))
    async_add_entities(entities)


class DaemonConnectedBinarySensor(CoordinatorEntity[SamsungTizenCoordinator], BinarySensorEntity):
    """Reports whether the On-TV Tizen Agent WebSocket (:8765) is connected."""

    _attr_has_entity_name = True
    _attr_name = "On-TV agent connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_daemon_connected"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def is_on(self) -> bool:
        return self.coordinator.tv_state.daemon_connected

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self.coordinator.agent_client is None:
            return {
                "pairing_status": "unpaired",
                "hint": (
                    "Pair the On-TV Agent via Reconfigure (60s TV Pair Mode) to enable "
                    "instant foreground app telemetry and kill_app."
                ),
            }
        return {"pairing_status": "paired"}


class IpControlConnectedBinarySensor(
    CoordinatorEntity[SamsungTizenCoordinator], BinarySensorEntity
):
    """Reports whether Consumer IP Control (:1515 / :1516) is connected."""

    _attr_has_entity_name = True
    _attr_name = "IP Control connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_ip_control_connected"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def is_on(self) -> bool:
        return self.coordinator.tv_state.ip_control_connected


class SoundbarConnectedBinarySensor(CoordinatorEntity[SamsungTizenCoordinator], BinarySensorEntity):
    """Reports whether the linked Samsung Soundbar IP Control (:1516) is connected."""

    _attr_has_entity_name = True
    _attr_name = "IP Control connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_soundbar_connected"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, f"{entry.entry_id}_soundbar")})

    @property
    def is_on(self) -> bool:
        sb = self.coordinator.soundbar_state
        return sb is not None and sb.connected
