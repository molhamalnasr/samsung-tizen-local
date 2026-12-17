"""Diagnostics download for Samsung Tizen Local with full secret redaction."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import (
    CONF_AGENT_PAIR_CODE,
    CONF_AGENT_TOKEN,
    CONF_IP_CONTROL_TOKEN,
    CONF_MAC,
    CONF_SOUNDBAR_HOST,
    CONF_SOUNDBAR_TOKEN,
    CONF_WS_TOKEN,
    DOMAIN,
)
from .coordinator import SamsungTizenCoordinator

TO_REDACT = {
    CONF_HOST,
    CONF_MAC,
    CONF_IP_CONTROL_TOKEN,
    CONF_WS_TOKEN,
    CONF_AGENT_TOKEN,
    CONF_AGENT_PAIR_CODE,
    CONF_SOUNDBAR_HOST,
    CONF_SOUNDBAR_TOKEN,
    "token",
    "mac",
    "host",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return redacted config entry, TV/soundbar state, capabilities, and contact log."""
    coordinator: SamsungTizenCoordinator | None = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return async_redact_data({"entry": dict(entry.data), "loaded": False}, TO_REDACT)

    tv_state = coordinator.tv_state
    sb_state = coordinator.soundbar_state
    payload: dict[str, Any] = {
        "entry": {
            "title": entry.title,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "profile": {
            "profile_id": coordinator.profile.profile_id,
            "display_name": coordinator.profile.display_name,
        },
        "tv": {
            "power": tv_state.power.value,
            "model": tv_state.model,
            "model_name": tv_state.model_name,
            "volume": tv_state.volume,
            "muted": tv_state.muted,
            "input_source": tv_state.input_source,
            "speaker_select": tv_state.speaker_select,
            "sound_mode": tv_state.sound_mode,
            "picture_mode": tv_state.picture_mode,
            "playback_state": tv_state.playback_state,
            "playback_line": tv_state.playback_line,
            "playback_rate": tv_state.playback_rate,
            "agent_version": tv_state.agent_version,
            "daemon_connected": tv_state.daemon_connected,
            "ip_control_connected": tv_state.ip_control_connected,
            "foreground_app": asdict(tv_state.foreground_app) if tv_state.foreground_app else None,
            "running_app_count": len(tv_state.running_apps),
            "installed_app_count": len(tv_state.installed_apps),
            "last_youtube_app_id": tv_state.last_youtube_app_id,
            "art_mode_on": tv_state.art_mode_on,
            "current_artwork_id": tv_state.current_artwork_id,
            "ambient_mode_on": tv_state.ambient_mode_on,
            "ambient_sleep_timer": tv_state.ambient_sleep_timer,
            "mobilebff_sources": [asdict(src) for src in tv_state.mobilebff_sources],
            "mobilebff_settings": {
                key: asdict(setting) for key, setting in tv_state.mobilebff_settings.items()
            },
            "last_error": tv_state.last_error,
        },
        "capabilities": asdict(coordinator.capabilities),
        "soundbar": (
            {
                "connected": sb_state.connected,
                "power": sb_state.power.value,
                "model": sb_state.model,
                "model_number": sb_state.model_number,
                "firmware": sb_state.firmware,
                "volume": sb_state.volume,
                "muted": sb_state.muted,
                "input_source": sb_state.input_source,
                "sound_mode": sb_state.sound_mode,
                "codec": sb_state.codec,
                "last_error": sb_state.last_error,
            }
            if sb_state is not None
            else None
        ),
        "contact_log_started": coordinator.log_started,
        "contact_log": list(coordinator.contact_log),
    }
    return async_redact_data(payload, TO_REDACT)
