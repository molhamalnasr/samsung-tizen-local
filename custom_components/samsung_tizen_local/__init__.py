"""Samsung Tizen Local Home Assistant integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_AGENT_APP_ID,
    CONF_AGENT_PORT,
    CONF_AGENT_TOKEN,
    CONF_IP_CONTROL_PORT,
    CONF_IP_CONTROL_TOKEN,
    CONF_KICKSTART_AGENT,
    CONF_MAC,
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
from .profiles import get_profile

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Samsung Tizen Local from a config entry."""
    data = entry.data
    options = entry.options
    profile = get_profile(data.get(CONF_PROFILE_ID))

    coordinator = SamsungTizenCoordinator(
        hass,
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


def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, "kill_app"):
        return

    schema = vol.Schema(
        {
            vol.Required("app_id"): cv.string,
            vol.Optional("host"): cv.string,
        }
    )

    async def handle_kill_app(call: ServiceCall) -> None:
        app_id: str = call.data["app_id"]
        target_host: str | None = call.data.get("host")
        coordinators: dict[str, Any] = hass.data.get(DOMAIN, {})
        for coord in coordinators.values():
            if target_host is None or coord.host == target_host:
                await coord.async_kill_app(app_id)

    hass.services.async_register(DOMAIN, "kill_app", handle_kill_app, schema=schema)
