"""Select entities for Samsung Tizen TV settings and audio routing."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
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
    """Set up Samsung Tizen Local select entities when IP Control is enabled."""
    coordinator: SamsungTizenCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SelectEntity] = [TVAmbientSleepTimerSelect(coordinator, entry)]
    if coordinator.ip_control is not None:
        entities.extend(
            [
                TVAudioOutputSelect(coordinator, entry),
                TVSoundModeSelect(coordinator, entry),
                TVPictureModeSelect(coordinator, entry),
            ]
        )
    if coordinator.soundbar_client is not None and coordinator.soundbar_state is not None:
        entities.extend(
            [
                SoundbarSoundModeSelect(coordinator, entry),
                SoundbarInputSourceSelect(coordinator, entry),
            ]
        )
    if entities:
        async_add_entities(entities)


class _BaseTVSelect(CoordinatorEntity[SamsungTizenCoordinator], SelectEntity):
    """Shared base for IP Control-backed TV setting select entities."""

    _attr_has_entity_name = True
    _capability_attr: str = ""

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def available(self) -> bool:
        st = self.coordinator.tv_state
        cap_supported = (
            getattr(self.coordinator.capabilities, self._capability_attr, None) is not False
            if self._capability_attr
            else True
        )
        return st.power == PowerState.ON and st.ip_control_connected and cap_supported


class TVAudioOutputSelect(_BaseTVSelect):
    """Selectable TV audio output (Internal speaker, Optical, or external devices)."""

    _attr_name = "Audio output"
    _attr_icon = "mdi:speaker-multiple"
    _capability_attr = "ip_control_speaker_select"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_audio_output"

    @property
    def options(self) -> list[str]:
        return self.coordinator.get_audio_output_options()

    @property
    def current_option(self) -> str | None:
        return self.coordinator.tv_state.speaker_select

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_audio_output(option)


class TVSoundModeSelect(_BaseTVSelect):
    """Selectable TV sound equalizer preset."""

    _attr_name = "Sound mode"
    _attr_icon = "mdi:equalizer"
    _capability_attr = "ip_control_sound_mode"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_sound_mode"

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.tv_state.speaker_select in (None, "Internal")

    @property
    def options(self) -> list[str]:
        return self.coordinator.get_sound_mode_options()

    @property
    def current_option(self) -> str | None:
        return self.coordinator.tv_state.sound_mode

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_sound_mode(option)


class TVPictureModeSelect(_BaseTVSelect):
    """Selectable TV picture preset."""

    _attr_name = "Picture mode"
    _attr_icon = "mdi:television-shimmer"
    _capability_attr = "ip_control_picture_mode"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_picture_mode"

    @property
    def options(self) -> list[str]:
        return self.coordinator.get_picture_mode_options()

    @property
    def current_option(self) -> str | None:
        return self.coordinator.tv_state.picture_mode

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_picture_mode(option)


class TVAmbientSleepTimerSelect(CoordinatorEntity[SamsungTizenCoordinator], SelectEntity):
    """100% local sleep timer (Off / 1–4 hours) for Ambient Mode or normal TV watching."""

    _attr_has_entity_name = True
    _attr_translation_key = "ambient_sleep_timer"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_ambient_sleep_timer"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def available(self) -> bool:
        return self.coordinator.tv_state.power == PowerState.ON

    @property
    def options(self) -> list[str]:
        return self.coordinator.get_ambient_sleep_options()

    @property
    def current_option(self) -> str:
        return self.coordinator.tv_state.ambient_sleep_timer

    @property
    def extra_state_attributes(self) -> dict[str, float]:
        if self.coordinator.tv_state.ambient_sleep_ends_at is not None:
            return {"ends_at": self.coordinator.tv_state.ambient_sleep_ends_at}
        return {}

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_ambient_sleep_timer(option)


class _BaseSoundbarSelect(CoordinatorEntity[SamsungTizenCoordinator], SelectEntity):
    """Shared base for linked Samsung Soundbar (:1516) select entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, f"{entry.entry_id}_soundbar")})

    @property
    def available(self) -> bool:
        sb = self.coordinator.soundbar_state
        return sb is not None and sb.connected and sb.power == PowerState.ON


class SoundbarSoundModeSelect(_BaseSoundbarSelect):
    """Selectable sound mode preset on the linked Samsung Soundbar."""

    _attr_name = "Sound mode"
    _attr_icon = "mdi:equalizer"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_soundbar_sound_mode"

    @property
    def options(self) -> list[str]:
        return self.coordinator.get_soundbar_sound_mode_options()

    @property
    def current_option(self) -> str | None:
        sb = self.coordinator.soundbar_state
        return sb.sound_mode if sb is not None else None

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_soundbar_set_sound_mode(option)


class SoundbarInputSourceSelect(_BaseSoundbarSelect):
    """Selectable audio input source on the linked Samsung Soundbar."""

    _attr_name = "Input source"
    _attr_icon = "mdi:audio-input-stereo-minijack"

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_soundbar_input_source"

    @property
    def options(self) -> list[str]:
        return self.coordinator.get_soundbar_input_options()

    @property
    def current_option(self) -> str | None:
        sb = self.coordinator.soundbar_state
        return sb.input_source if sb is not None else None

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_soundbar_select_source(option)
