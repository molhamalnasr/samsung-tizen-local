"""Samsung Tizen Local Home Assistant integration."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .camera_proxy import async_setup_camera_proxy
from .const import (
    CONF_AGENT_APP_ID,
    CONF_AGENT_PORT,
    CONF_AGENT_TOKEN,
    CONF_IP_CONTROL_PORT,
    CONF_IP_CONTROL_TOKEN,
    CONF_KICKSTART_AGENT,
    CONF_MAC,
    CONF_POLL_STORE_APPS,
    CONF_PROFILE_ID,
    CONF_SOUNDBAR_HOST,
    CONF_SOUNDBAR_MODEL,
    CONF_SOUNDBAR_NAME,
    CONF_SOUNDBAR_PORT,
    CONF_SOUNDBAR_TOKEN,
    CONF_UPNP_PORT,
    CONF_WS_PORT,
    CONF_WS_TOKEN,
    DEFAULT_AGENT_APP_ID,
    DEFAULT_NAME,
    DEFAULT_SOUNDBAR_NAME,
    DEFAULT_SOUNDBAR_PORT,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import SamsungTizenCoordinator
from .frontend import async_setup_frontend
from .profiles import get_profile

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Samsung Tizen Local from a config entry."""
    data = entry.data
    options = entry.options
    profile = get_profile(data.get(CONF_PROFILE_ID))

    coordinator = SamsungTizenCoordinator(
        hass,
        config_entry=entry,
        host=data[CONF_HOST],
        name=data.get(CONF_NAME, DEFAULT_NAME),
        mac=data.get(CONF_MAC, ""),
        profile=profile,
        ip_control_port=data.get(CONF_IP_CONTROL_PORT, profile.ip_control_port),
        ip_control_token=data.get(CONF_IP_CONTROL_TOKEN),
        ws_port=data.get(CONF_WS_PORT, profile.ws_port),
        ws_token=data.get(CONF_WS_TOKEN),
        agent_port=options.get(CONF_AGENT_PORT, data.get(CONF_AGENT_PORT, profile.agent_port)),
        agent_token=options.get(CONF_AGENT_TOKEN, data.get(CONF_AGENT_TOKEN)),
        upnp_port=data.get(CONF_UPNP_PORT, profile.upnp_port),
        kickstart_agent=options.get(CONF_KICKSTART_AGENT, data.get(CONF_KICKSTART_AGENT, True)),
        poll_store_apps=options.get(CONF_POLL_STORE_APPS, data.get(CONF_POLL_STORE_APPS, True)),
        agent_app_id=data.get(CONF_AGENT_APP_ID, DEFAULT_AGENT_APP_ID),
        soundbar_host=options.get(CONF_SOUNDBAR_HOST, data.get(CONF_SOUNDBAR_HOST)),
        soundbar_port=options.get(
            CONF_SOUNDBAR_PORT, data.get(CONF_SOUNDBAR_PORT, DEFAULT_SOUNDBAR_PORT)
        ),
        soundbar_name=options.get(
            CONF_SOUNDBAR_NAME, data.get(CONF_SOUNDBAR_NAME, DEFAULT_SOUNDBAR_NAME)
        ),
        soundbar_model=options.get(CONF_SOUNDBAR_MODEL, data.get(CONF_SOUNDBAR_MODEL, "")),
        soundbar_token=options.get(CONF_SOUNDBAR_TOKEN, data.get(CONF_SOUNDBAR_TOKEN)),
    )

    await coordinator.async_start()
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    async_setup_camera_proxy(hass)
    await async_setup_frontend(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    _register_services(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator: SamsungTizenCoordinator | None = hass.data.get(DOMAIN, {}).pop(
        entry.entry_id, None
    )
    if coordinator is not None:
        await coordinator.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _resolve_target_coordinators(
    hass: HomeAssistant, call: ServiceCall
) -> list[SamsungTizenCoordinator]:
    """Resolve target coordinators from entity_id target, optional host, or all entries."""
    coordinators: dict[str, SamsungTizenCoordinator] = hass.data.get(DOMAIN, {})
    if not coordinators:
        return []

    raw_entity_ids = call.data.get(ATTR_ENTITY_ID)
    if raw_entity_ids:
        entity_ids = [raw_entity_ids] if isinstance(raw_entity_ids, str) else list(raw_entity_ids)
        registry = er.async_get(hass)
        matched: list[SamsungTizenCoordinator] = []
        seen: set[str] = set()
        for ent_id in entity_ids:
            ent = registry.async_get(ent_id)
            if ent and ent.config_entry_id and ent.config_entry_id in coordinators:
                if ent.config_entry_id not in seen:
                    seen.add(ent.config_entry_id)
                    matched.append(coordinators[ent.config_entry_id])
        if matched:
            return matched

    target_host: str | None = call.data.get("host")
    if target_host:
        return [coord for coord in coordinators.values() if coord.host == target_host]

    return list(coordinators.values())


def _register_services(hass: HomeAssistant) -> None:
    target_fields = {
        vol.Optional(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Optional("host"): cv.string,
    }

    if not hass.services.has_service(DOMAIN, "kill_app"):
        kill_schema = vol.Schema(
            {
                **target_fields,
                vol.Required("app_id"): cv.string,
            }
        )

        async def handle_kill_app(call: ServiceCall) -> None:
            app_id: str = call.data["app_id"]
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_kill_app(app_id)

        hass.services.async_register(DOMAIN, "kill_app", handle_kill_app, schema=kill_schema)

    if not hass.services.has_service(DOMAIN, "send_keys"):
        keys_schema = vol.Schema(
            {
                **target_fields,
                vol.Required("keys"): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional("repeats", default=1): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=50)
                ),
                vol.Optional("delay", default=0.3): vol.All(
                    vol.Coerce(float), vol.Range(min=0.0, max=5.0)
                ),
                vol.Optional("hold", default=0.0): vol.All(
                    vol.Coerce(float), vol.Range(min=0.0, max=30.0)
                ),
            }
        )

        async def handle_send_keys(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_send_keys(
                    call.data["keys"],
                    repeats=call.data["repeats"],
                    delay=call.data["delay"],
                    hold=call.data["hold"],
                )

        hass.services.async_register(DOMAIN, "send_keys", handle_send_keys, schema=keys_schema)

    if not hass.services.has_service(DOMAIN, "hold_key"):
        hold_schema = vol.Schema(
            {
                **target_fields,
                vol.Required("key"): cv.string,
                vol.Optional("duration", default=1.0): vol.All(
                    vol.Coerce(float), vol.Range(min=0.1, max=30.0)
                ),
            }
        )

        async def handle_hold_key(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_hold_key(
                    call.data["key"],
                    duration=call.data["duration"],
                )

        hass.services.async_register(DOMAIN, "hold_key", handle_hold_key, schema=hold_schema)

    if not hass.services.has_service(DOMAIN, "send_text"):
        text_schema = vol.Schema(
            {
                **target_fields,
                vol.Required("text"): cv.string,
                vol.Optional("done", default=True): cv.boolean,
            }
        )

        async def handle_send_text(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_send_text(
                    call.data["text"],
                    done=call.data["done"],
                )

        hass.services.async_register(DOMAIN, "send_text", handle_send_text, schema=text_schema)

    if not hass.services.has_service(DOMAIN, "pointer"):
        pointer_schema = vol.Schema(
            {
                **target_fields,
                vol.Optional("dx", default=0): vol.Coerce(int),
                vol.Optional("dy", default=0): vol.Coerce(int),
                vol.Optional("click"): vol.In(["left", "right"]),
                vol.Optional("scroll"): vol.In(["up", "down"]),
                vol.Optional("steps", default=1): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=20)
                ),
            }
        )

        async def handle_pointer(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_pointer(
                    dx=call.data["dx"],
                    dy=call.data["dy"],
                    click=call.data.get("click"),
                    scroll=call.data.get("scroll"),
                    steps=call.data["steps"],
                )

        hass.services.async_register(DOMAIN, "pointer", handle_pointer, schema=pointer_schema)

    if not hass.services.has_service(DOMAIN, "open_url"):
        url_schema = vol.Schema(
            {
                **target_fields,
                vol.Required("url"): cv.string,
                vol.Optional("app", default="auto"): vol.In(
                    ["auto", "tizentube", "youtube", "browser"]
                ),
            }
        )

        async def handle_open_url(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_open_url(
                    call.data["url"],
                    app=call.data["app"],
                )

        hass.services.async_register(DOMAIN, "open_url", handle_open_url, schema=url_schema)

    if not hass.services.has_service(DOMAIN, "show_message"):
        show_msg_schema = vol.Schema(
            {
                **target_fields,
                vol.Required("message"): cv.string,
                vol.Optional("title"): cv.string,
                vol.Optional("severity", default="info"): vol.In(
                    ["info", "success", "warning", "alert"]
                ),
                vol.Optional("duration", default=12.0): vol.All(
                    vol.Coerce(float), vol.Range(min=0.0, max=300.0)
                ),
                vol.Optional("image_url"): cv.string,
                vol.Optional("camera_entity_id"): cv.string,
                vol.Optional("message_id"): cv.string,
                vol.Optional("restore_source", default=True): cv.boolean,
            }
        )

        async def handle_show_message(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_show_message(
                    call.data["message"],
                    title=call.data.get("title"),
                    severity=call.data["severity"],
                    duration=call.data["duration"],
                    image_url=call.data.get("image_url"),
                    camera_entity_id=call.data.get("camera_entity_id"),
                    message_id=call.data.get("message_id"),
                    restore_source=call.data["restore_source"],
                )

        hass.services.async_register(
            DOMAIN, "show_message", handle_show_message, schema=show_msg_schema
        )

    if not hass.services.has_service(DOMAIN, "update_message"):
        update_msg_schema = vol.Schema(
            {
                **target_fields,
                vol.Optional("message"): cv.string,
                vol.Optional("title"): cv.string,
                vol.Optional("severity"): vol.In(["info", "success", "warning", "alert"]),
                vol.Optional("image_url"): cv.string,
                vol.Optional("camera_entity_id"): cv.string,
                vol.Optional("caption"): cv.string,
                vol.Optional("duration"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=600.0)),
                vol.Optional("message_id"): cv.string,
            }
        )

        async def handle_update_message(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_update_message(
                    message=call.data.get("message"),
                    title=call.data.get("title"),
                    severity=call.data.get("severity"),
                    image_url=call.data.get("image_url"),
                    camera_entity_id=call.data.get("camera_entity_id"),
                    caption=call.data.get("caption"),
                    duration=call.data.get("duration"),
                    message_id=call.data.get("message_id"),
                )

        hass.services.async_register(
            DOMAIN, "update_message", handle_update_message, schema=update_msg_schema
        )

    if not hass.services.has_service(DOMAIN, "play_camera"):
        play_cam_schema = vol.Schema(
            {
                **target_fields,
                vol.Optional("camera_entity_id"): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional("stream_url"): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional("snapshot_url"): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional("title"): cv.string,
                vol.Optional("caption"): cv.string,
                vol.Optional("duration", default=30.0): vol.All(
                    vol.Coerce(float), vol.Range(min=0.0, max=600.0)
                ),
                vol.Optional("refresh_interval", default=1.0): vol.All(
                    vol.Coerce(float), vol.Range(min=0.25, max=10.0)
                ),
                vol.Optional("restore_source", default=True): cv.boolean,
            }
        )

        async def handle_play_camera(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_play_camera(
                    camera_entity_ids=call.data.get("camera_entity_id"),
                    stream_url=call.data.get("stream_url"),
                    snapshot_url=call.data.get("snapshot_url"),
                    title=call.data.get("title"),
                    caption=call.data.get("caption"),
                    duration=call.data["duration"],
                    refresh_interval=call.data["refresh_interval"],
                    restore_source=call.data["restore_source"],
                )

        hass.services.async_register(
            DOMAIN, "play_camera", handle_play_camera, schema=play_cam_schema
        )

    if not hass.services.has_service(DOMAIN, "dismiss_display"):
        dismiss_schema = vol.Schema({**target_fields})

        async def handle_dismiss_display(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_dismiss_display()

        hass.services.async_register(
            DOMAIN, "dismiss_display", handle_dismiss_display, schema=dismiss_schema
        )

    if not hass.services.has_service(DOMAIN, "list_art"):
        list_art_schema = vol.Schema(
            {
                **target_fields,
                vol.Optional("category"): cv.string,
            }
        )

        async def handle_list_art(call: ServiceCall) -> dict[str, object]:
            coords = _resolve_target_coordinators(hass, call)
            results: dict[str, object] = {}
            for coord in coords:
                res = await coord.async_list_art(category=call.data.get("category"))
                if len(coords) == 1:
                    return res
                results[coord.host] = res
            return {"tvs": results}

        hass.services.async_register(
            DOMAIN,
            "list_art",
            handle_list_art,
            schema=list_art_schema,
            supports_response=SupportsResponse.OPTIONAL,
        )

    if not hass.services.has_service(DOMAIN, "select_art"):
        select_art_schema = vol.Schema(
            {
                **target_fields,
                vol.Required("content_id"): cv.string,
                vol.Optional("show", default=True): cv.boolean,
                vol.Optional("matte_id"): cv.string,
            }
        )

        async def handle_select_art(call: ServiceCall) -> None:
            for coord in _resolve_target_coordinators(hass, call):
                await coord.async_select_art(
                    call.data["content_id"],
                    show=call.data["show"],
                    matte_id=call.data.get("matte_id"),
                )

        hass.services.async_register(
            DOMAIN, "select_art", handle_select_art, schema=select_art_schema
        )

    if not hass.services.has_service(DOMAIN, "upload_art"):
        upload_art_schema = vol.Schema(
            {
                **target_fields,
                vol.Optional("image_url"): cv.string,
                vol.Optional("file_path"): cv.string,
                vol.Optional("matte_id", default="none"): cv.string,
                vol.Optional("portrait_matte_id", default="none"): cv.string,
                vol.Optional("show", default=True): cv.boolean,
            }
        )

        async def handle_upload_art(call: ServiceCall) -> dict[str, object]:
            coords = _resolve_target_coordinators(hass, call)
            results: dict[str, object] = {}
            for coord in coords:
                res = await coord.async_upload_art(
                    image_url=call.data.get("image_url"),
                    file_path=call.data.get("file_path"),
                    matte_id=call.data["matte_id"],
                    portrait_matte_id=call.data["portrait_matte_id"],
                    show=call.data["show"],
                )
                if len(coords) == 1:
                    return res
                results[coord.host] = res
            return {"tvs": results}

        hass.services.async_register(
            DOMAIN,
            "upload_art",
            handle_upload_art,
            schema=upload_art_schema,
            supports_response=SupportsResponse.OPTIONAL,
        )
