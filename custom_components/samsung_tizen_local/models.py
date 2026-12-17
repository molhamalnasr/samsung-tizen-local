"""Data models for Samsung Tizen Local."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class PowerState(StrEnum):
    """Normalized TV power state."""

    ON = "on"
    STANDBY = "standby"
    OFF = "off"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class AppInfo:
    """Represents an installed or running Tizen application."""

    app_id: str
    name: str
    package_id: str = ""
    visible: bool | None = None
    show: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppInfo:
        return cls(
            app_id=str(data.get("id") or data.get("app_id") or ""),
            name=str(data.get("name") or data.get("id") or ""),
            package_id=str(data.get("package_id") or ""),
            visible=data.get("visible") if isinstance(data.get("visible"), bool) else None,
            show=data.get("show") if isinstance(data.get("show"), bool) else True,
        )


@dataclass(slots=True)
class ExternalSpeaker:
    """External audio device exposed by IP Control externalSpeakerControl."""

    device_name: str
    device_id: str


@dataclass(frozen=True, slots=True)
class MobileBFFSource:
    """External HDMI / TV input reported by com.samsung.tv.mobilebff (get.extsources)."""

    source_id: str
    name: str
    current: bool = False
    powered: bool = False
    port_key: str | None = None


@dataclass(frozen=True, slots=True)
class MobileBFFSetting:
    """Quick Settings tile reported by com.samsung.tv.mobilebff (get.settings.data)."""

    key: str
    value: str | None
    label: str | None
    choices: tuple[str, ...] = ()
    dimmed: bool = False
    placeholder: bool = False


@dataclass(slots=True)
class DiscoveredSoundbar:
    """Local Samsung soundbar discovered via LAN/UPnP/Cast/REST probes."""

    host: str
    name: str
    model: str = ""
    model_number: str = ""
    mac: str = ""
    firmware: str = ""
    power_state: str = "unknown"
    udn: str = ""
    protocol: str = "unknown"
    open_ports: list[int] = field(default_factory=list)
    subwoofer_detected: bool | None = None


@dataclass(slots=True)
class TVCapabilities:
    """Discovered runtime capabilities across TV adapters."""

    ip_control_available: bool = False
    ip_control_direct_volume: bool | None = None
    ip_control_input_source: bool | None = None
    ip_control_speaker_select: bool | None = None
    ip_control_external_speaker: bool | None = None
    ip_control_sound_mode: bool | None = None
    ip_control_picture_mode: bool | None = None
    upnp_volume_available: bool | None = None
    ws_remote_available: bool = False
    frame_tv_support: bool = False
    mobilebff_available: bool | None = None
    agent_available: bool = False
    agent_capabilities: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TVState:
    """Unified state snapshot merged from all active adapters."""

    power: PowerState = PowerState.UNKNOWN
    volume: int | None = None
    muted: bool | None = None
    input_source: str | None = None
    speaker_select: str | None = None
    external_speakers: list[ExternalSpeaker] = field(default_factory=list)
    sound_mode: str | None = None
    sound_modes: list[str] = field(default_factory=list)
    picture_mode: str | None = None
    picture_modes: list[str] = field(default_factory=list)
    picture_size: str | None = None
    discovered_soundbars: list[DiscoveredSoundbar] = field(default_factory=list)
    foreground_app: AppInfo | None = None
    running_apps: list[AppInfo] = field(default_factory=list)
    installed_apps: list[AppInfo] = field(default_factory=list)
    playback_state: str | None = None
    playback_line: str | None = None
    playback_rate: int | None = None
    agent_version: str | None = None
    last_youtube_app_id: str | None = None
    art_mode_on: bool | None = None
    current_artwork_id: str | None = None
    ambient_mode_on: bool = False
    ambient_sleep_timer: str = "Off"
    ambient_sleep_ends_at: float | None = None
    mobilebff_sources: list[MobileBFFSource] = field(default_factory=list)
    mobilebff_settings: dict[str, MobileBFFSetting] = field(default_factory=dict)
    daemon_connected: bool = False
    ip_control_connected: bool = False
    model: str = ""
    model_name: str = ""
    friendly_name: str = ""
    mac: str = ""
    last_error: str | None = None


@dataclass(slots=True)
class SoundbarState:
    """Unified state snapshot for a linked local Samsung soundbar (:1516)."""

    host: str = ""
    name: str = "Samsung Soundbar"
    model: str = ""
    model_number: str = ""
    firmware: str = ""
    mac: str = ""
    connected: bool = False
    power: PowerState = PowerState.UNKNOWN
    volume: int | None = None
    muted: bool | None = None
    input_source: str | None = None
    input_sources: list[str] = field(default_factory=list)
    sound_mode: str | None = None
    sound_modes: list[str] = field(default_factory=list)
    codec: str | None = None
    last_error: str | None = None
