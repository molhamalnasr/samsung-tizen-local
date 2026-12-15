"""Quick-access TV screen button entities for Samsung Tizen Local."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SamsungTizenCoordinator
from .models import PowerState

SCREEN_BUTTONS: tuple[tuple[str, str], ...] = (
    ("open_home", "KEY_HOME"),
    ("open_menu", "KEY_MENU"),
    ("open_sources", "KEY_SOURCE"),
    ("open_guide", "KEY_GUIDE"),
    ("open_channel_list", "KEY_CH_LIST"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up quick TV screen buttons."""
    coordinator: SamsungTizenCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [SamsungScreenButton(coordinator, entry, key, code) for key, code in SCREEN_BUTTONS]
    )


class SamsungScreenButton(CoordinatorEntity[SamsungTizenCoordinator], ButtonEntity):
    """Press a native TV menu/navigation key."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SamsungTizenCoordinator,
        entry: ConfigEntry,
        translation_key: str,
        key_code: str,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{translation_key}"
        self._attr_translation_key = translation_key
        self._key_code = key_code
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.tv_name,
            manufacturer="Samsung",
            model=coordinator.tv_state.model_name or coordinator.profile.display_name,
        )

    @property
    def available(self) -> bool:
        return self.coordinator.tv_state.power == PowerState.ON

    async def async_press(self) -> None:
        await self.coordinator.async_send_key(self._key_code)
