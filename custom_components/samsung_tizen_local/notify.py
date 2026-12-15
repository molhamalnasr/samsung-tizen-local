"""Notify entity platform for displaying full-screen messages on Samsung Tizen TVs."""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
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
    """Set up Samsung Tizen Local notify entity."""
    coordinator: SamsungTizenCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([SamsungTizenNotifyEntity(coordinator, entry)])


class SamsungTizenNotifyEntity(CoordinatorEntity[SamsungTizenCoordinator], NotifyEntity):
    """Send full-screen on-TV alerts via Home Assistant's native notify.send_message action."""

    _attr_has_entity_name = True
    _attr_translation_key = "tv_notify"
    _attr_supported_features = NotifyEntityFeature.TITLE

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_notify"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.tv_name,
            manufacturer="Samsung",
            model=coordinator.tv_state.model_name or coordinator.profile.display_name,
        )

    @property
    def available(self) -> bool:
        st = self.coordinator.tv_state
        return (
            self.coordinator.agent_client is not None
            and st.daemon_connected
            and st.power == PowerState.ON
        )

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Display a full-screen notification card on the TV via the On-TV Agent."""
        await self.coordinator.async_show_message(message=message, title=title)
