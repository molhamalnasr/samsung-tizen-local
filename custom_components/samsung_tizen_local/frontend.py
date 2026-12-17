"""Zero-config bundled Lovelace card registration and WebSocket API."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import async_response, websocket_command
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import AMBIENT_SETTINGS_APP_ID, DOMAIN
from .coordinator import SamsungTizenCoordinator, is_user_launchable_app
from .logos import (
    LOGO_URL_BASE,
    async_download_app_logos,
    async_get_app_logos,
    ensure_logo_folder,
    logo_folder_path,
)

URL_BASE = "/samsung_tizen_local_files"
CARD_FILE = "samsung-tizen-local-card.js"
_FRONTEND_DIR = Path(__file__).parent / "frontend"
_FRONTEND_REGISTERED_KEY = f"{DOMAIN}_frontend_registered"


def _card_version_hash() -> str:
    """Return a short content hash so browsers refresh the card after updates."""
    return hashlib.sha256((_FRONTEND_DIR / CARD_FILE).read_bytes()).hexdigest()[:12]


async def async_setup_frontend(hass: HomeAssistant) -> None:
    """Register the static card JS, inject it into HA frontend, and expose WS commands."""
    if hass.data.get(_FRONTEND_REGISTERED_KEY):
        return
    hass.data[_FRONTEND_REGISTERED_KEY] = True

    websocket_api.async_register_command(hass, websocket_card_data)
    websocket_api.async_register_command(hass, websocket_download_logos)
    websocket_api.async_register_command(hass, websocket_list_art)

    logo_dir = logo_folder_path(hass)
    await hass.async_add_executor_job(ensure_logo_folder, logo_dir)

    static_paths = [StaticPathConfig(LOGO_URL_BASE, str(logo_dir), cache_headers=False)]
    card_path = _FRONTEND_DIR / CARD_FILE
    has_card = await hass.async_add_executor_job(card_path.is_file)
    if has_card:
        static_paths.append(StaticPathConfig(URL_BASE, str(_FRONTEND_DIR), cache_headers=False))

    await hass.http.async_register_static_paths(static_paths)
    if has_card:
        version = await hass.async_add_executor_job(_card_version_hash)
        add_extra_js_url(hass, f"{URL_BASE}/{CARD_FILE}?v={version}")


@callback
def _resolve_coordinator(
    hass: HomeAssistant, entity_id: str
) -> tuple[str, SamsungTizenCoordinator] | None:
    ent = er.async_get(hass).async_get(entity_id)
    if ent is None or not ent.config_entry_id:
        return None
    coord: SamsungTizenCoordinator | None = hass.data.get(DOMAIN, {}).get(ent.config_entry_id)
    if coord is None:
        return None
    return ent.config_entry_id, coord


def _collect_user_apps(coord: SamsungTizenCoordinator) -> dict[str, str]:
    """Return deduplicated {app_id: name} for user-launchable TV apps."""
    apps: dict[str, str] = {}
    seen_names: set[str] = set()
    for app in sorted(coord.tv_state.installed_apps, key=lambda a: a.name.casefold()):
        if not is_user_launchable_app(app):
            continue
        folded = app.name.casefold()
        if folded in seen_names:
            continue
        seen_names.add(folded)
        apps[app.app_id] = app.name
    return apps


def _find_entity_id(hass: HomeAssistant, platform: str, unique_id: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)


async def _build_card_payload(
    hass: HomeAssistant, entry_id: str, coord: SamsungTizenCoordinator
) -> dict[str, Any]:
    apps_map = _collect_user_apps(coord)
    logos = await async_get_app_logos(hass, apps_map)
    tv = coord.tv_state
    sb = coord.soundbar_state
    sb_entity_id = (
        _find_entity_id(hass, "media_player", f"{entry_id}_soundbar_media_player")
        if sb is not None
        else None
    )
    audio_output_entity_id = _find_entity_id(hass, "select", f"{entry_id}_audio_output")
    picture_mode_entity_id = _find_entity_id(hass, "select", f"{entry_id}_picture_mode")
    sound_mode_entity_id = _find_entity_id(hass, "select", f"{entry_id}_sound_mode")
    art_mode_entity_id = (
        _find_entity_id(hass, "switch", f"{entry_id}_art_mode")
        if coord.capabilities.frame_tv_support
        else None
    )
    ambient_mode_entity_id = (
        _find_entity_id(hass, "switch", f"{entry_id}_ambient_mode")
        if not coord.capabilities.frame_tv_support
        else None
    )
    ambient_sleep_entity_id = _find_entity_id(hass, "select", f"{entry_id}_ambient_sleep_timer")

    return {
        "sources": coord.get_input_sources(),
        "apps": [
            {"id": app_id, "name": name, "logo": logos.get(app_id)}
            for app_id, name in sorted(apps_map.items(), key=lambda pair: pair[1].casefold())
        ],
        "logo_count": len(logos),
        "tv": {
            "name": coord.tv_name,
            "power": tv.power.value,
            "input_source": coord.get_display_input_source(),
            "mobilebff_available": coord.capabilities.mobilebff_available,
            "foreground_app_id": tv.foreground_app.app_id if tv.foreground_app else None,
            "foreground_native_app_id": coord.resolve_foreground_native_app_id(),
            "foreground_app_name": tv.foreground_app.name if tv.foreground_app else None,
            "daemon_connected": tv.daemon_connected,
            "ip_control_connected": tv.ip_control_connected,
            "speaker_select": tv.speaker_select,
            "sound_mode": tv.sound_mode,
            "picture_mode": tv.picture_mode,
            "audio_output_entity_id": audio_output_entity_id,
            "picture_mode_entity_id": picture_mode_entity_id,
            "sound_mode_entity_id": sound_mode_entity_id,
            "audio_output_options": coord.get_audio_output_options(),
            "sound_mode_options": coord.get_sound_mode_options(),
            "picture_mode_options": coord.get_picture_mode_options(),
            "audio_output_available": (
                coord.ip_control is not None
                and tv.ip_control_connected
                and coord.capabilities.ip_control_speaker_select is not False
            ),
            "sound_mode_available": (
                coord.ip_control is not None
                and tv.ip_control_connected
                and coord.capabilities.ip_control_sound_mode is not False
                and tv.speaker_select in (None, "Internal")
            ),
            "picture_mode_available": (
                coord.ip_control is not None
                and tv.ip_control_connected
                and coord.capabilities.ip_control_picture_mode is not False
            ),
            "q_symphony": tv.speaker_select == "TV + Soundbar",
            "frame_tv_support": coord.capabilities.frame_tv_support,
            "art_mode_on": tv.art_mode_on,
            "current_artwork_id": tv.current_artwork_id,
            "art_mode_entity_id": art_mode_entity_id,
            "ambient_mode_on": tv.ambient_mode_on,
            "ambient_mode_entity_id": ambient_mode_entity_id,
            "ambient_previous_app": coord.ambient_previous_app_name,
            "ambient_settings_app_id": AMBIENT_SETTINGS_APP_ID,
            "ambient_sleep_timer": tv.ambient_sleep_timer,
            "ambient_sleep_ends_at": tv.ambient_sleep_ends_at,
            "ambient_sleep_entity_id": ambient_sleep_entity_id,
            "ambient_sleep_options": coord.get_ambient_sleep_options(),
        },
        "soundbar": (
            {
                "entity_id": sb_entity_id,
                "name": sb.name,
                "connected": sb.connected,
                "power": sb.power.value,
                "volume": sb.volume,
                "muted": sb.muted,
                "input_source": sb.input_source,
                "input_sources": coord.get_soundbar_input_options(),
                "sound_mode": sb.sound_mode,
                "sound_modes": coord.get_soundbar_sound_mode_options(),
                "codec": sb.codec,
            }
            if sb is not None
            else None
        ),
    }


@websocket_command({vol.Required("type"): f"{DOMAIN}/card_data", vol.Required("entity_id"): str})
@async_response
async def websocket_card_data(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return TV apps, logos, settings options, and linked soundbar state for the Lovelace card."""
    resolved = _resolve_coordinator(hass, msg["entity_id"])
    if resolved is None:
        connection.send_error(msg["id"], "not_found", "Not a Samsung Tizen Local entity")
        return
    entry_id, coord = resolved
    payload = await _build_card_payload(hass, entry_id, coord)
    connection.send_result(msg["id"], payload)


@websocket_command(
    {vol.Required("type"): f"{DOMAIN}/download_logos", vol.Required("entity_id"): str}
)
@async_response
async def websocket_download_logos(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Download public app logos into `/config/samsung_tizen_local/apps/` and refresh data."""
    resolved = _resolve_coordinator(hass, msg["entity_id"])
    if resolved is None:
        connection.send_error(msg["id"], "not_found", "Not a Samsung Tizen Local entity")
        return
    entry_id, coord = resolved
    apps_map = _collect_user_apps(coord)
    summary = await async_download_app_logos(hass, apps_map, async_get_clientsession(hass))
    payload = await _build_card_payload(hass, entry_id, coord)
    payload["download_summary"] = summary
    connection.send_result(msg["id"], payload)


@websocket_command({vol.Required("type"): f"{DOMAIN}/list_art", vol.Required("entity_id"): str})
@async_response
async def websocket_list_art(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """List Samsung The Frame artworks for the Lovelace card gallery section."""
    resolved = _resolve_coordinator(hass, msg["entity_id"])
    if resolved is None:
        connection.send_error(msg["id"], "not_found", "Not a Samsung Tizen Local entity")
        return
    _entry_id, coord = resolved
    try:
        result = await coord.async_list_art()
    except HomeAssistantError as exc:
        connection.send_error(msg["id"], "art_mode_error", str(exc))
        return
    connection.send_result(msg["id"], result)
