"""Config flow for Samsung Tizen Local."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .adapters.ip_control import IPControlError, SamsungIPControlClient
from .adapters.rest_info import SamsungRestInfoClient
from .adapters.soundbar_discovery import async_discover_soundbars, async_probe_soundbar_host
from .adapters.soundbar_ip_control import SamsungSoundbarIPControlClient
from .adapters.tizen_agent import (
    TizenAgentAuthError,
    TizenAgentClient,
    TizenAgentError,
    TizenAgentPairError,
    async_pair_with_code,
)
from .adapters.ws_remote import SamsungWSRemoteClient, WSRemoteError
from .const import (
    CONF_AGENT_PAIR_CODE,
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
    CONF_UNLINK_AGENT,
    CONF_WS_PORT,
    CONF_WS_TOKEN,
    DEFAULT_AGENT_PORT,
    DEFAULT_NAME,
    DEFAULT_SOUNDBAR_NAME,
    DEFAULT_SOUNDBAR_PORT,
    DEFAULT_WS_PORT,
    DOMAIN,
)
from .profiles import detect_profile


class SamsungTizenLocalConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle multi-step local pairing and agent setup."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._reauth_entry: config_entries.ConfigEntry | None = None

    async def async_step_ssdp(self, discovery_info: Any) -> FlowResult:
        """Handle automatic SSDP discovery of a Samsung Tizen TV on the LAN."""
        location = getattr(discovery_info, "ssdp_location", "") or ""
        host = urlparse(location).hostname or ""
        if not host:
            return self.async_abort(reason="cannot_connect")

        session = async_get_clientsession(self.hass)
        rest = SamsungRestInfoClient(host, session=session)
        info = await rest.async_get_device_info()
        if info is None:
            return self.async_abort(reason="cannot_connect")

        device = info.get("device") if isinstance(info.get("device"), dict) else {}
        profile = detect_profile(info)
        unique_id = str(device.get("duid") or device.get("id") or host)
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})

        tv_name = str(device.get("name") or DEFAULT_NAME)
        self._data = {
            CONF_HOST: host,
            CONF_NAME: tv_name,
            CONF_MAC: str(device.get("wifiMac") or ""),
            CONF_PROFILE_ID: profile.profile_id,
            CONF_IP_CONTROL_PORT: profile.ip_control_port,
            CONF_WS_PORT: profile.ws_port,
            CONF_AGENT_PORT: profile.agent_port,
            CONF_KICKSTART_AGENT: True,
        }
        self.context["title_placeholders"] = {"name": tv_name}
        return await self.async_step_ssdp_confirm()

    async def async_step_ssdp_confirm(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Confirm adding an SSDP-discovered Samsung Tizen TV."""
        if user_input is not None:
            return await self.async_step_pair_ip_control()
        return self.async_show_form(
            step_id="ssdp_confirm",
            description_placeholders={
                "name": self._data.get(CONF_NAME, DEFAULT_NAME),
                "host": self._data.get(CONF_HOST, ""),
            },
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult:
        """Start reauthentication when TV pairing tokens are revoked."""
        entry_id = self.context.get("entry_id")
        if entry_id:
            self._reauth_entry = self.hass.config_entries.async_get_entry(entry_id)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Re-pair IP Control and/or WebSocket Remote tokens on an existing TV entry."""
        entry = self._reauth_entry or self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        host = str(entry.data.get(CONF_HOST, ""))
        if user_input is not None:
            new_data = dict(entry.data)
            if user_input.get("re_pair_ip_control", True):
                port = int(entry.data.get(CONF_IP_CONTROL_PORT) or 1515)
                ip_client = SamsungIPControlClient(host, port=port)
                try:
                    new_data[CONF_IP_CONTROL_TOKEN] = await ip_client.async_pair()
                except IPControlError:
                    errors["base"] = "ip_control_pair_failed"
            if not errors and user_input.get("re_pair_ws", True):
                ws_port = int(entry.data.get(CONF_WS_PORT) or DEFAULT_WS_PORT)
                ws = SamsungWSRemoteClient(
                    host,
                    port=ws_port,
                    session=async_get_clientsession(self.hass),
                )
                try:
                    ws_token = await ws.async_pair()
                    if ws_token:
                        new_data[CONF_WS_TOKEN] = ws_token
                except WSRemoteError:
                    errors["base"] = "ws_pair_failed"
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    data=new_data,
                    reason="reauth_successful",
                )

        schema = vol.Schema(
            {
                vol.Optional("re_pair_ip_control", default=True): bool,
                vol.Optional("re_pair_ws", default=True): bool,
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"host": host},
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            session = async_get_clientsession(self.hass)
            rest = SamsungRestInfoClient(host, session=session)
            info = await rest.async_get_device_info()
            if info is None:
                errors["base"] = "cannot_connect"
            else:
                device = info.get("device") if isinstance(info.get("device"), dict) else {}
                profile = detect_profile(info)
                unique_id = str(device.get("duid") or device.get("id") or host)
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                self._data = {
                    CONF_HOST: host,
                    CONF_NAME: user_input.get(CONF_NAME) or str(device.get("name") or DEFAULT_NAME),
                    CONF_MAC: user_input.get(CONF_MAC) or str(device.get("wifiMac") or ""),
                    CONF_PROFILE_ID: profile.profile_id,
                    CONF_IP_CONTROL_PORT: profile.ip_control_port,
                    CONF_WS_PORT: profile.ws_port,
                    CONF_AGENT_PORT: profile.agent_port,
                    CONF_KICKSTART_AGENT: True,
                }
                return await self.async_step_pair_ip_control()

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Optional(CONF_NAME): str,
                vol.Optional(CONF_MAC): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_pair_ip_control(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("skip_ip_control"):
                return await self.async_step_pair_ws()
            port = int(user_input.get(CONF_IP_CONTROL_PORT) or self._data[CONF_IP_CONTROL_PORT])
            client = SamsungIPControlClient(self._data[CONF_HOST], port=port)
            try:
                token = await client.async_pair()
                self._data[CONF_IP_CONTROL_PORT] = port
                self._data[CONF_IP_CONTROL_TOKEN] = token
                return await self.async_step_pair_ws()
            except IPControlError:
                errors["base"] = "ip_control_pair_failed"

        schema = vol.Schema(
            {
                vol.Optional(CONF_IP_CONTROL_PORT, default=self._data[CONF_IP_CONTROL_PORT]): int,
                vol.Optional("skip_ip_control", default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="pair_ip_control",
            data_schema=schema,
            errors=errors,
            description_placeholders={"host": self._data[CONF_HOST]},
        )

    async def async_step_pair_ws(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get("skip_ws"):
                return await self.async_step_agent()
            session = async_get_clientsession(self.hass)
            ws = SamsungWSRemoteClient(
                self._data[CONF_HOST],
                port=self._data.get(CONF_WS_PORT, DEFAULT_WS_PORT),
                session=session,
            )
            try:
                token = await ws.async_pair()
                if token:
                    self._data[CONF_WS_TOKEN] = token
                return await self.async_step_agent()
            except WSRemoteError:
                errors["base"] = "ws_pair_failed"

        schema = vol.Schema({vol.Optional("skip_ws", default=False): bool})
        return self.async_show_form(step_id="pair_ws", data_schema=schema, errors=errors)

    async def _async_suggest_soundbar_host(self) -> str:
        session = async_get_clientsession(self.hass)
        with contextlib.suppress(Exception):
            found = await async_discover_soundbars(ssdp_timeout=1.5, session=session)
            if found:
                return found[0].host
        return ""

    async def _async_probe_and_pair_soundbar(
        self,
        soundbar_host: str,
        soundbar_port: int,
        errors: dict[str, str],
    ) -> dict[str, Any]:
        session = async_get_clientsession(self.hass)
        discovered = await async_probe_soundbar_host(soundbar_host, session=session)
        sb_client = SamsungSoundbarIPControlClient(soundbar_host, port=soundbar_port)
        try:
            token = await sb_client.async_pair()
        except IPControlError:
            errors["base"] = "soundbar_unreachable"
            return {}
        return {
            CONF_SOUNDBAR_HOST: soundbar_host,
            CONF_SOUNDBAR_PORT: soundbar_port,
            CONF_SOUNDBAR_TOKEN: token,
            CONF_SOUNDBAR_NAME: (discovered.name if discovered else DEFAULT_SOUNDBAR_NAME),
            CONF_SOUNDBAR_MODEL: (discovered.model_number if discovered else ""),
        }

    async def _async_resolve_agent_token(
        self,
        *,
        host: str,
        port: int,
        pair_code: str,
        token: str,
        errors: dict[str, str],
    ) -> str:
        """Exchange a 6-digit TV Pair Mode code or validate a direct Bearer token."""
        session = async_get_clientsession(self.hass)
        resolved_token = token
        if pair_code:
            try:
                pair_res = await async_pair_with_code(host, pair_code, port=port, session=session)
                resolved_token = str(pair_res.get("token") or "").strip()
            except TizenAgentPairError as exc:
                errors["base"] = exc.reason
                return ""
            except TizenAgentError:
                errors["base"] = "agent_unreachable"
                return ""

        if resolved_token:
            agent = TizenAgentClient(host, port=port, token=resolved_token, session=session)
            try:
                await agent.async_get_health()
            except TizenAgentAuthError:
                errors["base"] = "invalid_agent_token"
                return ""
            except TizenAgentError:
                errors["base"] = "agent_unreachable"
                return ""
        return resolved_token

    async def async_step_agent(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            pair_code = (user_input.get(CONF_AGENT_PAIR_CODE) or "").strip()
            token = (user_input.get(CONF_AGENT_TOKEN) or "").strip()
            port = int(user_input.get(CONF_AGENT_PORT) or DEFAULT_AGENT_PORT)
            sb_host = (user_input.get(CONF_SOUNDBAR_HOST) or "").strip()
            sb_port = int(user_input.get(CONF_SOUNDBAR_PORT) or DEFAULT_SOUNDBAR_PORT)

            sb_data: dict[str, Any] = {}
            if sb_host:
                sb_data = await self._async_probe_and_pair_soundbar(sb_host, sb_port, errors)

            resolved_token = ""
            if not errors:
                resolved_token = await self._async_resolve_agent_token(
                    host=self._data[CONF_HOST],
                    port=port,
                    pair_code=pair_code,
                    token=token,
                    errors=errors,
                )

            if not errors:
                if resolved_token:
                    self._data[CONF_AGENT_PORT] = port
                    self._data[CONF_AGENT_TOKEN] = resolved_token
                    self._data[CONF_KICKSTART_AGENT] = bool(
                        user_input.get(CONF_KICKSTART_AGENT, True)
                    )
                if sb_data:
                    self._data.update(sb_data)
                return self.async_create_entry(title=self._data[CONF_NAME], data=self._data)

        suggested_sb = (
            await self._async_suggest_soundbar_host()
            if user_input is None
            else (user_input.get(CONF_SOUNDBAR_HOST) or "").strip()
        )
        sb_host_key = (
            vol.Optional(CONF_SOUNDBAR_HOST, description={"suggested_value": suggested_sb})
            if suggested_sb
            else vol.Optional(CONF_SOUNDBAR_HOST)
        )
        schema = vol.Schema(
            {
                vol.Optional(CONF_AGENT_PORT, default=DEFAULT_AGENT_PORT): int,
                vol.Optional(CONF_AGENT_PAIR_CODE): str,
                vol.Optional(CONF_AGENT_TOKEN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_KICKSTART_AGENT, default=True): bool,
                sb_host_key: str,
                vol.Optional(CONF_SOUNDBAR_PORT, default=DEFAULT_SOUNDBAR_PORT): int,
            }
        )
        return self.async_show_form(step_id="agent", data_schema=schema, errors=errors)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Allow updating host, agent port/token/pair code, kick-start, or linked soundbar."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        existing_agent_token = str(entry.data.get(CONF_AGENT_TOKEN, "") or "").strip()
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = int(user_input.get(CONF_AGENT_PORT) or DEFAULT_AGENT_PORT)
            pair_code = (user_input.get(CONF_AGENT_PAIR_CODE) or "").strip()
            token = (user_input.get(CONF_AGENT_TOKEN) or "").strip()
            unlink_agent = bool(user_input.get(CONF_UNLINK_AGENT, False))
            kickstart = bool(user_input.get(CONF_KICKSTART_AGENT, True))
            poll_store_apps = bool(
                user_input.get(
                    CONF_POLL_STORE_APPS,
                    entry.data.get(CONF_POLL_STORE_APPS, True),
                )
            )
            re_pair_ws = bool(user_input.get("re_pair_ws", False))
            sb_host = (user_input.get(CONF_SOUNDBAR_HOST) or "").strip()
            sb_port = int(user_input.get(CONF_SOUNDBAR_PORT) or DEFAULT_SOUNDBAR_PORT)

            existing_sb_host = str(entry.data.get(CONF_SOUNDBAR_HOST, "") or "").strip()
            existing_sb_port = int(entry.data.get(CONF_SOUNDBAR_PORT) or DEFAULT_SOUNDBAR_PORT)
            existing_sb_token = str(entry.data.get(CONF_SOUNDBAR_TOKEN, "") or "").strip()
            sb_unchanged = bool(
                sb_host
                and sb_host == existing_sb_host
                and sb_port == existing_sb_port
                and existing_sb_token
            )

            # Validate/pair a new or changed soundbar BEFORE consuming a one-time TV pair code.
            # If the soundbar host/port is unchanged and already has a token, preserve it so a
            # temporarily offline soundbar never blocks re-pairing the TV agent.
            sb_updates: dict[str, Any] = {}
            if sb_host and not sb_unchanged:
                sb_updates = await self._async_probe_and_pair_soundbar(sb_host, sb_port, errors)

            new_ws_token = ""
            if not errors and re_pair_ws:
                ws_port = int(entry.data.get(CONF_WS_PORT) or DEFAULT_WS_PORT)
                ws = SamsungWSRemoteClient(
                    host,
                    port=ws_port,
                    session=async_get_clientsession(self.hass),
                )
                try:
                    ws_token = await ws.async_pair()
                    if ws_token:
                        new_ws_token = ws_token
                except WSRemoteError:
                    errors["base"] = "ws_pair_failed"

            resolved_token = ""
            if not errors and not unlink_agent and (pair_code or token):
                resolved_token = await self._async_resolve_agent_token(
                    host=host,
                    port=port,
                    pair_code=pair_code,
                    token=token,
                    errors=errors,
                )

            if not errors:
                if unlink_agent and existing_agent_token:
                    existing_agent_host = str(entry.data.get(CONF_HOST) or host).strip()
                    existing_agent_port = int(entry.data.get(CONF_AGENT_PORT) or port)
                    agent = TizenAgentClient(
                        existing_agent_host,
                        port=existing_agent_port,
                        token=existing_agent_token,
                        session=async_get_clientsession(self.hass),
                    )
                    with contextlib.suppress(TizenAgentError):
                        await agent.async_unpair(timeout=2.5)
                new_data = dict(entry.data)
                new_data[CONF_HOST] = host
                new_data[CONF_AGENT_PORT] = port
                new_data[CONF_KICKSTART_AGENT] = kickstart
                new_data[CONF_POLL_STORE_APPS] = poll_store_apps
                if new_ws_token:
                    new_data[CONF_WS_TOKEN] = new_ws_token
                if unlink_agent:
                    new_data.pop(CONF_AGENT_TOKEN, None)
                elif resolved_token:
                    new_data[CONF_AGENT_TOKEN] = resolved_token
                elif existing_agent_token:
                    new_data[CONF_AGENT_TOKEN] = existing_agent_token
                if sb_host:
                    if sb_updates:
                        new_data.update(sb_updates)
                else:
                    for key in (
                        CONF_SOUNDBAR_HOST,
                        CONF_SOUNDBAR_PORT,
                        CONF_SOUNDBAR_NAME,
                        CONF_SOUNDBAR_MODEL,
                        CONF_SOUNDBAR_TOKEN,
                    ):
                        new_data.pop(key, None)
                return self.async_update_reload_and_abort(entry, data=new_data)

        existing_sb = str(entry.data.get(CONF_SOUNDBAR_HOST, "") or "").strip()
        suggested_sb = (
            (existing_sb or await self._async_suggest_soundbar_host())
            if user_input is None
            else (user_input.get(CONF_SOUNDBAR_HOST) or "").strip()
        )
        sb_host_key = (
            vol.Optional(CONF_SOUNDBAR_HOST, description={"suggested_value": suggested_sb})
            if suggested_sb
            else vol.Optional(CONF_SOUNDBAR_HOST)
        )
        schema_fields: dict[Any, Any] = {
            vol.Required(CONF_HOST, default=entry.data.get(CONF_HOST, "")): str,
            vol.Optional(
                CONF_AGENT_PORT,
                default=entry.data.get(CONF_AGENT_PORT, DEFAULT_AGENT_PORT),
            ): int,
            vol.Optional(CONF_AGENT_PAIR_CODE): str,
            vol.Optional(CONF_AGENT_TOKEN): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
        }
        if existing_agent_token:
            schema_fields[vol.Optional(CONF_UNLINK_AGENT, default=False)] = bool
        schema_fields.update(
            {
                vol.Optional(
                    CONF_KICKSTART_AGENT,
                    default=entry.data.get(CONF_KICKSTART_AGENT, True),
                ): bool,
                vol.Optional(
                    CONF_POLL_STORE_APPS,
                    default=entry.data.get(CONF_POLL_STORE_APPS, True),
                ): bool,
                vol.Optional("re_pair_ws", default=False): bool,
                sb_host_key: str,
                vol.Optional(
                    CONF_SOUNDBAR_PORT,
                    default=entry.data.get(CONF_SOUNDBAR_PORT, DEFAULT_SOUNDBAR_PORT),
                ): int,
            }
        )
        agent_status = (
            "Paired (leave pairing code and token empty to keep the current token)."
            if existing_agent_token
            else (
                "Not paired — open Samsung Tizen Local Agent on your TV and use 60s Pair Mode "
                "for instant foreground app telemetry, filtered app list, and kill_app."
            )
        )
        schema = vol.Schema(schema_fields)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            errors=errors,
            description_placeholders={"agent_status": agent_status},
        )
