"""Unified MediaPlayerEntity for Samsung Tizen Local."""

from __future__ import annotations

from typing import Any

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    ATTR_MEDIA_ANNOUNCE,
    ATTR_MEDIA_EXTRA,
    BrowseMedia,
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    async_process_play_media_url,
)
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
    entities: list[MediaPlayerEntity] = [SamsungTizenMediaPlayer(coordinator, entry)]
    if coordinator.soundbar_client is not None and coordinator.soundbar_state is not None:
        entities.append(SamsungSoundbarMediaPlayer(coordinator, entry))
    async_add_entities(entities)


class SamsungTizenMediaPlayer(CoordinatorEntity[SamsungTizenCoordinator], MediaPlayerEntity):
    """Unified TV media player combining IP Control, WS Remote, WoL, and On-TV Agent."""

    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_features = (
        MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_STEP
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.SELECT_SOURCE
        | MediaPlayerEntityFeature.PLAY_MEDIA
        | MediaPlayerEntityFeature.BROWSE_MEDIA
    )

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_media_player"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.tv_name,
            manufacturer="Samsung",
            model=coordinator.tv_state.model_name or coordinator.profile.display_name,
        )

    @property
    def state(self) -> MediaPlayerState:
        st = self.coordinator.tv_state
        if st.power == PowerState.ON:
            if st.playback_state == "playing":
                return MediaPlayerState.PLAYING
            if st.playback_state == "paused" and (
                st.foreground_app is not None or st.input_source is not None
            ):
                return MediaPlayerState.PAUSED
            return MediaPlayerState.ON
        if st.power in (PowerState.OFF, PowerState.STANDBY):
            return MediaPlayerState.OFF
        return MediaPlayerState.OFF

    @property
    def volume_level(self) -> float | None:
        vol = self.coordinator.tv_state.volume
        return None if vol is None else max(0.0, min(1.0, vol / 100.0))

    @property
    def is_volume_muted(self) -> bool | None:
        return self.coordinator.tv_state.muted

    @property
    def source(self) -> str | None:
        fg = self.coordinator.tv_state.foreground_app
        if fg is not None:
            return fg.name
        return self.coordinator.get_display_input_source()

    @property
    def source_list(self) -> list[str]:
        return self.coordinator.get_available_sources()

    @property
    def app_id(self) -> str | None:
        fg = self.coordinator.tv_state.foreground_app
        return fg.app_id if fg is not None else None

    @property
    def app_name(self) -> str | None:
        fg = self.coordinator.tv_state.foreground_app
        return fg.name if fg is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self.coordinator.tv_state
        attrs: dict[str, Any] = {
            "daemon_connected": st.daemon_connected,
            "ip_control_connected": st.ip_control_connected,
            "profile_id": self.coordinator.profile.profile_id,
            "running_app_count": len(st.running_apps),
        }
        if st.playback_line:
            attrs["playback_line"] = st.playback_line
        if st.playback_rate is not None and st.playback_line:
            attrs["playback_rate"] = st.playback_rate
        if st.agent_version:
            attrs["agent_version"] = st.agent_version
        if st.last_youtube_app_id:
            attrs["last_youtube_app"] = st.last_youtube_app_id
        native_app_id = self.coordinator.resolve_foreground_native_app_id()
        if native_app_id:
            attrs["native_app_id"] = native_app_id
        return attrs

    async def async_turn_on(self) -> None:
        await self.coordinator.async_power_on()

    async def async_turn_off(self) -> None:
        await self.coordinator.async_power_off()

    async def async_set_volume_level(self, volume: float) -> None:
        await self.coordinator.async_set_volume(round(volume * 100))

    async def async_volume_up(self) -> None:
        await self.coordinator.async_volume_up()

    async def async_volume_down(self) -> None:
        await self.coordinator.async_volume_down()

    async def async_mute_volume(self, mute: bool) -> None:
        await self.coordinator.async_set_mute(mute)

    async def async_select_source(self, source: str) -> None:
        await self.coordinator.async_select_source(source)

    async def async_media_play(self) -> None:
        """Toggle playback natively.

        HA Frontend's More-Info, Media Control, and Tile cards dispatch
        `media_play` (not `media_play_pause`) when a TV stays in state `ON`.
        """
        await self.coordinator.async_send_key("KEY_PLAY_BACK")

    async def async_media_pause(self) -> None:
        """Toggle/pause playback cleanly across YouTube, TizenTube, Prime Video, and IPTV apps.

        Samsung Tizen 5.0 streaming apps ignore KEY_PAUSE over :8002 and expect KEY_PLAY_BACK.
        """
        await self.coordinator.async_send_key("KEY_PLAY_BACK")

    async def async_media_play_pause(self) -> None:
        """Toggle playback natively (TV state stays ON without PLAYING/PAUSED feedback)."""
        await self.coordinator.async_send_key("KEY_PLAY_BACK")

    async def async_media_stop(self) -> None:
        await self.coordinator.async_send_key("KEY_STOP")

    async def async_media_next_track(self) -> None:
        await self.coordinator.async_send_key("KEY_FF")

    async def async_media_previous_track(self) -> None:
        await self.coordinator.async_send_key("KEY_REWIND")

    async def async_play_media(
        self,
        media_type: MediaType | str,
        media_id: str,
        **kwargs: Any,
    ) -> None:
        """Play a TV app, local media file, or Home Assistant TTS announcement."""
        if str(media_type).lower() == str(MediaType.APP):
            await self.coordinator.async_launch_app(media_id)
            return

        extra: dict[str, Any] = kwargs.get(ATTR_MEDIA_EXTRA) or {}
        metadata: dict[str, Any] = extra.get("metadata") or {}
        title = str(extra.get("title") or metadata.get("title") or "Home Assistant")
        autoplay = bool(extra.get("autoplay", True))
        announce = bool(kwargs.get(ATTR_MEDIA_ANNOUNCE, False))

        resolved_type = str(media_type)
        resolved_url = media_id
        if media_source.is_media_source_id(resolved_url):
            sourced = await media_source.async_resolve_media(
                self.hass, resolved_url, self.entity_id
            )
            resolved_type = sourced.mime_type or resolved_type
            resolved_url = sourced.url

        resolved_url = async_process_play_media_url(self.hass, resolved_url)
        await self.coordinator.async_play_media_url(
            resolved_url,
            mime_type=resolved_type,
            title=title,
            autoplay=autoplay,
            restore_source=announce,
        )

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Browse Home Assistant media sources (local media, TTS, etc.)."""
        return await media_source.async_browse_media(self.hass, media_content_id)


class SamsungSoundbarMediaPlayer(CoordinatorEntity[SamsungTizenCoordinator], MediaPlayerEntity):
    """Linked Samsung Q-Series Soundbar (:1516) media player entity."""

    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_features = (
        MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.SELECT_SOURCE
        | MediaPlayerEntityFeature.SELECT_SOUND_MODE
    )

    def __init__(self, coordinator: SamsungTizenCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        sb = coordinator.soundbar_state
        self._attr_unique_id = f"{entry.entry_id}_soundbar_media_player"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_soundbar")},
            name=sb.name if sb is not None else "Samsung Soundbar",
            manufacturer="Samsung",
            model=(sb.model_number if sb and sb.model_number else "Samsung Soundbar"),
        )

    @property
    def state(self) -> MediaPlayerState:
        sb = self.coordinator.soundbar_state
        if sb is not None and sb.power == PowerState.ON:
            return MediaPlayerState.ON
        return MediaPlayerState.OFF

    @property
    def available(self) -> bool:
        sb = self.coordinator.soundbar_state
        return sb is not None and sb.connected

    @property
    def volume_level(self) -> float | None:
        sb = self.coordinator.soundbar_state
        if sb is None or sb.volume is None:
            return None
        return max(0.0, min(1.0, sb.volume / 100.0))

    @property
    def is_volume_muted(self) -> bool | None:
        sb = self.coordinator.soundbar_state
        return sb.muted if sb is not None else None

    @property
    def source(self) -> str | None:
        sb = self.coordinator.soundbar_state
        return sb.input_source if sb is not None else None

    @property
    def source_list(self) -> list[str]:
        return self.coordinator.get_soundbar_input_options()

    @property
    def sound_mode(self) -> str | None:
        sb = self.coordinator.soundbar_state
        return sb.sound_mode if sb is not None else None

    @property
    def sound_mode_list(self) -> list[str]:
        return self.coordinator.get_soundbar_sound_mode_options()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sb = self.coordinator.soundbar_state
        if sb is None:
            return {}
        return {
            "codec": sb.codec,
            "ip_control_connected": sb.connected,
            "host": sb.host,
        }

    async def async_turn_on(self) -> None:
        await self.coordinator.async_soundbar_power_on()

    async def async_turn_off(self) -> None:
        await self.coordinator.async_soundbar_power_off()

    async def async_set_volume_level(self, volume: float) -> None:
        await self.coordinator.async_soundbar_set_volume(round(volume * 100))

    async def async_mute_volume(self, mute: bool) -> None:
        await self.coordinator.async_soundbar_set_mute(mute)

    async def async_select_source(self, source: str) -> None:
        await self.coordinator.async_soundbar_select_source(source)

    async def async_select_sound_mode(self, sound_mode: str) -> None:
        await self.coordinator.async_soundbar_set_sound_mode(sound_mode)
