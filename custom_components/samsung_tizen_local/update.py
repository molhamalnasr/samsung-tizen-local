"""Update entity tracking the installed On-TV Agent version vs integration version."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.update import UpdateEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SamsungTizenCoordinator

_MANIFEST_PATH = Path(__file__).parent / "manifest.json"
_RELEASE_URL = "https://github.com/molhamalnasr/samsung-tizen-local/releases/latest"


def _read_integration_version() -> str | None:
    try:
        data = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
        ver = data.get("version")
        return str(ver) if ver else None
    except (OSError, ValueError):
        return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Register the On-TV Agent update entity when the agent is configured."""
    coordinator: SamsungTizenCoordinator = hass.data[DOMAIN][entry.entry_id]
    if coordinator.agent_client is None:
        return
    latest_version = await hass.async_add_executor_job(_read_integration_version)
    async_add_entities([OnTvAgentUpdateEntity(coordinator, entry, latest_version)])


class OnTvAgentUpdateEntity(CoordinatorEntity[SamsungTizenCoordinator], UpdateEntity):
    """Reports whether a newer On-TV Agent .wgt is available for Apps2Samsung TV-Store."""

    _attr_has_entity_name = True
    _attr_translation_key = "on_tv_agent"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_release_url = _RELEASE_URL

    def __init__(
        self,
        coordinator: SamsungTizenCoordinator,
        entry: ConfigEntry,
        latest_version: str | None,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_on_tv_agent_update"
        self._attr_latest_version = latest_version
        self._attr_release_summary = (
            "Update Samsung Tizen Local Agent from Apps2Samsung TV-Store on your TV "
            "or download the latest .wgt from GitHub Releases."
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.tv_name,
            manufacturer="Samsung",
            model=coordinator.tv_state.model_name or coordinator.profile.display_name,
        )

    @property
    def available(self) -> bool:
        return bool(self.coordinator.tv_state.agent_version and self.latest_version)

    @property
    def installed_version(self) -> str | None:
        return self.coordinator.tv_state.agent_version
