"""Unified DataUpdateCoordinator and capability router for Samsung Tizen Local."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections import deque
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .adapters.art_mode import (
    MAX_ART_UPLOAD_BYTES,
    ArtModeError,
    SamsungFrameArtClient,
    detect_image_type,
)
from .adapters.ip_control import (
    IPControlAuthError,
    IPControlError,
    IPControlModeLockedError,
    IPControlTransportError,
    IPControlUnsupportedError,
    SamsungIPControlClient,
    resolve_speaker_select_option,
)
from .adapters.mobilebff import (
    MobileBFFAuthError,
    MobileBFFError,
    MobileBFFUnsupportedError,
    SamsungMobileBFFClient,
)
from .adapters.rest_info import SamsungRestInfoClient
from .adapters.soundbar_ip_control import SamsungSoundbarIPControlClient
from .adapters.tizen_agent import TizenAgentClient, TizenAgentError
from .adapters.upnp_avtransport import UpnpAVTransportClient, UpnpAVTransportError
from .adapters.upnp_volume import UpnpVolumeClient, UpnpVolumeError
from .adapters.wol import async_send_wol
from .adapters.ws_remote import SamsungWSRemoteClient, WSRemoteAuthError, WSRemoteError
from .adapters.youtube_lounge import (
    YouTubeLoungeError,
    async_play_youtube_official,
    parse_youtube_url,
)
from .camera_proxy import (
    PROXY_SNAPSHOT_PATH,
    PROXY_STREAM_PATH,
    async_resolve_tv_media_url,
    get_camera_proxy_store,
    resolve_local_base_url,
)
from .const import (
    AMBIENT_MODE_APP_IDS,
    AMBIENT_SETTINGS_APP_ID,
    AMBIENT_SLEEP_OPTIONS,
    AMBIENT_SLEEP_SECONDS,
    CONF_WS_TOKEN,
    DEFAULT_AGENT_APP_ID,
    DEFAULT_HDMI_SOURCES,
    DEFAULT_POLL_INTERVAL_SECONDS,
    DEFAULT_SOUNDBAR_NAME,
    DEFAULT_SOUNDBAR_PORT,
    DEFAULT_TIZENTUBE_APP_ID,
    DOMAIN,
    EXTERNAL_SPEAKER_POLL_INTERVAL_SECONDS,
    HDMI_KEY_FALLBACK,
    MOBILEBFF_POLL_INTERVAL_SECONDS,
    OFFICIAL_YOUTUBE_APP_IDS,
    SOUNDBAR_INPUT_SOURCES,
    SOUNDBAR_Q_SYMPHONY_SOUND_MODES,
    SOUNDBAR_SOUND_MODES,
)
from .models import AppInfo, ExternalSpeaker, PowerState, SoundbarState, TVCapabilities, TVState
from .profiles import TVProfile

_LOGGER = logging.getLogger(__name__)

# App id -> Store appId, for apps the agent can't open on TVs that return no Store list.
KNOWN_STORE_APP_IDS: dict[str, str] = {
    "DqEoaplKlw.bbchybrid": "3201601007670",  # BBC iPlayer
    "3201601007670": "3201601007670",
}

_NUMERIC_STORE_APP_RE = re.compile(r"^\d{8,}$")
_PKG_USER_APP_RE = re.compile(r"^[A-Za-z0-9]{10}\.")

BUILTIN_USER_APP_IDS = frozenset(
    {
        "com.samsung.tv.cobalt-yt",
        "com.samsung.tv.coba.internet",
        "com.samsung.tv.gallery",
        "com.samsung.tv.iot-dashboard",
        "com.samsung.tv.store",
        "com.samsung.tv.UniversalBrowse",
        "com.samsung.tv.coba.livetv",
        "org.tizen.browser",
    }
)

_EXCLUDED_PKG_APP_IDS = frozenset(
    {
        "w2VwCK465D.OTApp",
        "qtMHjALHus.TVDeviceManager",
        "sOCceB3uAn.emanual",
    }
)

_BACKGROUND_SUFFIXES = (
    "service",
    "daemon",
    "agent",
    "bridge",
    "monitor",
    "helper",
    "downloader",
    "upgrader",
    "sdbservice",
    "cwservice",
    "tilesservice",
    "standaloneservice",
    "installerservice",
)


def is_tizentube_app(app_id: str | None) -> bool:
    """Return True if `app_id` belongs to a TizenTube installation."""
    if not app_id:
        return False
    return "tizentube" in app_id.lower()


def is_official_youtube_app(app_id: str | None) -> bool:
    """Return True if `app_id` belongs to the official Samsung YouTube app."""
    if not app_id:
        return False
    return app_id in OFFICIAL_YOUTUBE_APP_IDS


def is_user_launchable_app(app: AppInfo) -> bool:
    """Return True if an installed Tizen app belongs in HA's user source_list."""
    if not app.app_id or not app.name or app.show is False:
        return False
    if app.app_id in _EXCLUDED_PKG_APP_IDS:
        return False

    suffix = app.app_id.rsplit(".", 1)[-1].lower()
    if any(suffix.endswith(bad) for bad in _BACKGROUND_SUFFIXES):
        return False

    name_lower = app.name.strip().lower()
    if name_lower.endswith((" service", " daemon")) or name_lower in ("e-manual", "emanual"):
        return False

    if app.app_id in BUILTIN_USER_APP_IDS:
        return True
    if _NUMERIC_STORE_APP_RE.fullmatch(app.app_id):
        return True
    if _PKG_USER_APP_RE.match(app.app_id):
        return True
    return False


class SamsungTizenCoordinator(DataUpdateCoordinator[TVState]):
    """Coordinates push telemetry from the On-TV Agent with native local adapters."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        host: str,
        name: str,
        mac: str,
        profile: TVProfile,
        ip_control_port: int | None = None,
        ip_control_token: str | None = None,
        ws_port: int | None = None,
        ws_token: str | None = None,
        agent_port: int | None = None,
        agent_token: str | None = None,
        upnp_port: int | None = None,
        kickstart_agent: bool = True,
        poll_store_apps: bool = True,
        agent_app_id: str = DEFAULT_AGENT_APP_ID,
        poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS,
        config_entry: Any | None = None,
        rest_client: SamsungRestInfoClient | None = None,
        ip_control: SamsungIPControlClient | None = None,
        ws_remote: SamsungWSRemoteClient | None = None,
        art_mode: SamsungFrameArtClient | None = None,
        mobilebff: SamsungMobileBFFClient | None = None,
        upnp_volume: UpnpVolumeClient | None = None,
        upnp_avtransport: UpnpAVTransportClient | None = None,
        agent_client: TizenAgentClient | None = None,
        soundbar_host: str | None = None,
        soundbar_port: int = DEFAULT_SOUNDBAR_PORT,
        soundbar_name: str | None = None,
        soundbar_model: str = "",
        soundbar_token: str | None = None,
        soundbar_client: SamsungSoundbarIPControlClient | None = None,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{host}",
            update_interval=timedelta(seconds=poll_interval_seconds),
        )
        session = async_get_clientsession(hass)
        self.host = host
        self.tv_name = name
        self.mac = mac
        self.profile = profile
        self.kickstart_agent = kickstart_agent
        self.poll_store_apps = poll_store_apps
        self.agent_app_id = agent_app_id
        self._ws_store_apps_auth_blocked = False
        self._last_kickstart_ts = 0.0
        self._last_apps_refresh_ts = 0.0
        self._apps_refresh_in_flight = False
        self._apps_refresh_queued = False
        self._last_mobilebff_ts = 0.0
        self._mobilebff_entity_listeners: list[Callable[[], None]] = []
        self._last_external_speakers_ts = 0.0
        self._last_selected_external_speaker: str | None = None
        self._restore_task: asyncio.Task[Any] | None = None
        self._display_restore_task: asyncio.Task[Any] | None = None
        self._ambient_sleep_task: asyncio.Task[Any] | None = None
        self._ambient_restore_task: asyncio.Task[Any] | None = None
        self._ambient_prev_app_id: str | None = None
        self._ambient_prev_app_name: str | None = None
        self._ambient_entered_ts: float = 0.0
        self._last_user_app: tuple[str, str, float] | None = None
        self._inferred_fg_app_id: str | None = None
        # Native Tizen app id -> Samsung Store numeric appId, for apps listed by both
        # the On-TV Agent and the :8002 Store list under the same name (e.g. BBC iPlayer).
        self._store_app_ids: dict[str, str] = {}
        self._pending_launch_app_id: str | None = None
        self._pending_launch_ts: float = 0.0
        self._running_apps_initialized: bool = False
        self._display_active: bool = False
        self._display_restore_enabled: bool = False
        self._display_prev_app_id: str | None = None
        self._display_prev_input: str | None = None
        self._session = session
        self.config_entry = config_entry
        self._reauth_triggered = False
        self.contact_log: deque[dict[str, Any]] = deque(maxlen=50)
        self.log_started: str = datetime.now(UTC).isoformat()

        self.capabilities = TVCapabilities(
            ip_control_available=bool(ip_control or ip_control_token),
            ws_remote_available=True,
            agent_available=bool(agent_client or agent_token),
        )
        self.tv_state = TVState(
            friendly_name=name,
            mac=mac,
        )

        self.rest_client = rest_client or SamsungRestInfoClient(
            host, port=profile.rest_port, session=session
        )
        self.ip_control: SamsungIPControlClient | None = ip_control or (
            SamsungIPControlClient(
                host,
                port=ip_control_port or profile.ip_control_port,
                token=ip_control_token,
                tls_legacy_fallback=profile.tls_legacy_fallback,
            )
            if ip_control_token
            else None
        )
        self.ws_remote = ws_remote or SamsungWSRemoteClient(
            host,
            port=ws_port or profile.ws_port,
            token=ws_token,
            name="HomeAssistantLocal",
            session=session,
            on_token=self._handle_ws_token,
        )
        self.art_mode = art_mode or SamsungFrameArtClient(
            host,
            port=ws_port or profile.ws_port,
            token=ws_token,
            name="HomeAssistantLocal",
            session=session,
            on_token=self._handle_ws_token,
        )
        self.mobilebff = mobilebff or SamsungMobileBFFClient(
            host,
            port=ws_port or profile.ws_port,
            token=ws_token,
            name="HomeAssistantLocal",
            session=session,
            on_token=self._handle_ws_token,
        )
        self.upnp_volume = upnp_volume or UpnpVolumeClient(
            host, port=upnp_port or profile.upnp_port, session=session
        )
        self.upnp_avtransport = upnp_avtransport or UpnpAVTransportClient(
            host, port=upnp_port or profile.upnp_port, session=session
        )
        self.agent_client: TizenAgentClient | None = agent_client or (
            TizenAgentClient(
                host,
                port=agent_port or profile.agent_port,
                token=agent_token,
                on_event=self._handle_agent_event,
                on_connection_change=self._handle_agent_connection,
                session=session,
            )
            if agent_token
            else None
        )

        sb_host = (soundbar_host or "").strip() or (
            soundbar_client.host if soundbar_client is not None else ""
        )
        self.soundbar_client: SamsungSoundbarIPControlClient | None = soundbar_client or (
            SamsungSoundbarIPControlClient(
                sb_host,
                port=soundbar_port,
                token=soundbar_token,
                tls_legacy_fallback=True,
            )
            if sb_host
            else None
        )
        self.soundbar_state: SoundbarState | None = (
            SoundbarState(
                host=sb_host,
                name=soundbar_name or DEFAULT_SOUNDBAR_NAME,
                model_number=soundbar_model,
            )
            if self.soundbar_client is not None
            else None
        )

    async def async_start(self) -> None:
        """Start background push listeners."""
        if self.agent_client is not None:
            await self.agent_client.async_start()

    async def async_stop(self) -> None:
        """Stop background push listeners cleanly."""
        if self._restore_task is not None and not self._restore_task.done():
            self._restore_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._restore_task
        self._restore_task = None
        self._cancel_display_restore_task()
        self._cancel_ambient_sleep_timer()
        self._cancel_ambient_restore_task()
        self._revoke_display_tokens()
        if self.agent_client is not None:
            await self.agent_client.async_stop()

    def _handle_ws_token(self, token: str) -> None:
        """Sync a captured/rotated :8002 token across WS adapters and persist it to HA."""
        cleaned = token.strip() if isinstance(token, str) else ""
        if not cleaned:
            return
        self.ws_remote.set_token(cleaned)
        if hasattr(self, "art_mode"):
            self.art_mode.set_token(cleaned)
        if hasattr(self, "mobilebff"):
            self.mobilebff.set_token(cleaned)
        self._ws_store_apps_auth_blocked = False
        if (
            self.config_entry is not None
            and self.config_entry.data.get(CONF_WS_TOKEN) != cleaned
            and hasattr(self.hass, "config_entries")
            and hasattr(self.hass.config_entries, "async_update_entry")
        ):
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, CONF_WS_TOKEN: cleaned},
            )

    def _record_contact(self, event: str, detail: str = "") -> None:
        self.contact_log.append(
            {
                "ts": datetime.now(UTC).isoformat(),
                "event": event,
                "detail": detail,
            }
        )

    def _handle_agent_connection(self, connected: bool) -> None:
        self.tv_state.daemon_connected = connected
        self.capabilities.agent_available = connected or self.agent_client is not None
        self._record_contact("agent_ws", "connected" if connected else "disconnected")
        if not connected:
            self.tv_state.playback_state = None
            self.tv_state.playback_rate = None
        self.async_set_updated_data(self.tv_state)
        if connected and self.agent_client is not None:
            if self.ip_control is not None:
                self.ip_control.clear_unreachable_backoff()
            self.hass.async_create_task(self.async_refresh_apps())
            self.hass.async_create_task(self.async_request_refresh())

    def _apply_playback_payload(self, playback_raw: Any) -> None:
        if not isinstance(playback_raw, dict):
            return
        raw_state = str(playback_raw.get("state") or "").lower()
        self.tv_state.playback_state = (
            raw_state if raw_state in ("playing", "paused", "none") else None
        )
        raw_line = str(playback_raw.get("line") or "").strip()
        if raw_line:
            self.tv_state.playback_line = raw_line
        rate = playback_raw.get("rate")
        if isinstance(rate, int | float):
            self.tv_state.playback_rate = int(rate)

    def _handle_agent_event(self, payload: dict[str, Any]) -> None:
        ev_type = payload.get("type")
        prev_power = self.tv_state.power
        if ev_type == "state_snapshot":
            self._apply_power_str(payload.get("power"))
            self._apply_apps_payload(
                payload.get("foreground_app"),
                payload.get("running_apps"),
                is_snapshot=True,
            )
            self._apply_playback_payload(payload.get("playback"))
            if isinstance(payload.get("version"), str) and payload["version"].strip():
                self.tv_state.agent_version = payload["version"].strip()
            tv_info = payload.get("tv_info")
            if isinstance(tv_info, dict):
                self.tv_state.model = str(tv_info.get("model") or self.tv_state.model)
                self.tv_state.model_name = str(
                    tv_info.get("model_name") or self.tv_state.model_name
                )
        elif ev_type == "power_changed":
            self._apply_power_str(payload.get("power"))
            self._record_contact("power_changed", self.tv_state.power.value)
            if self.tv_state.power != PowerState.ON:
                self.tv_state.foreground_app = None
                self.tv_state.running_apps = []
                self.tv_state.ambient_mode_on = False
                self._inferred_fg_app_id = None
                self._pending_launch_app_id = None
                self._running_apps_initialized = False
                self._clear_ambient_prev_app(clear_recent=True)
                self._cancel_ambient_sleep_timer()
                self._cancel_ambient_restore_task()
                self.tv_state.playback_state = None
                self.tv_state.playback_rate = None
        elif ev_type == "app_changed":
            self._apply_apps_payload(
                payload.get("foreground_app"),
                payload.get("running_apps"),
            )
        elif ev_type == "playback_changed":
            self._apply_playback_payload(payload.get("playback"))
        elif ev_type == "display_closed":
            self._on_display_closed(str(payload.get("reason") or "closed"))
            return
        else:
            return
        self.async_set_updated_data(self.tv_state)
        if prev_power != PowerState.ON and self.tv_state.power == PowerState.ON:
            if self.ip_control is not None:
                self.ip_control.clear_unreachable_backoff()
            self.hass.async_create_task(self.async_request_refresh())

    def _apply_power_str(self, raw_power: Any) -> None:
        if not raw_power:
            return
        val = str(raw_power).lower()
        if val == "on":
            self.tv_state.power = PowerState.ON
        elif val == "standby":
            self.tv_state.power = PowerState.STANDBY
        elif val in ("off", "unreachable"):
            self.tv_state.power = PowerState.OFF

    def _is_inferable_sideload_app(self, app: AppInfo) -> bool:
        """Return True for 3rd-party/sideloaded apps that may lack :8001 visibility telemetry."""
        return (
            app.app_id != self.agent_app_id
            and app.app_id not in BUILTIN_USER_APP_IDS
            and app.app_id not in AMBIENT_MODE_APP_IDS
            and is_user_launchable_app(app)
        )

    def _lookup_app_info(self, app_id: str, fallback: AppInfo | None = None) -> AppInfo:
        for installed in self.tv_state.installed_apps:
            if installed.app_id == app_id:
                return AppInfo(
                    app_id=installed.app_id,
                    name=installed.name or (fallback.name if fallback else app_id),
                    package_id=installed.package_id or (fallback.package_id if fallback else ""),
                    visible=True,
                )
        if fallback is not None:
            return AppInfo(
                app_id=fallback.app_id,
                name=fallback.name or fallback.app_id,
                package_id=fallback.package_id,
                visible=True,
            )
        return AppInfo(app_id=app_id, name=app_id, visible=True)

    def _clear_inferred_foreground(self, *, notify: bool = False) -> None:
        inferred = self._inferred_fg_app_id
        self._inferred_fg_app_id = None
        self._pending_launch_app_id = None
        if (
            inferred
            and self.tv_state.foreground_app is not None
            and self.tv_state.foreground_app.app_id == inferred
        ):
            self.tv_state.foreground_app = None
            if notify:
                self.async_set_updated_data(self.tv_state)

    def _apply_apps_payload(
        self, fg_raw: Any, running_raw: Any, *, is_snapshot: bool = False
    ) -> None:
        prev_running_ids = {app.app_id for app in self.tv_state.running_apps if app.app_id}
        had_baseline = self._running_apps_initialized and not is_snapshot
        if isinstance(running_raw, list):
            self.tv_state.running_apps = [
                AppInfo.from_dict(item) for item in running_raw if isinstance(item, dict)
            ]
            self._running_apps_initialized = True
        fg = AppInfo.from_dict(fg_raw) if isinstance(fg_raw, dict) and fg_raw.get("id") else None
        ambient_app = next(
            (app for app in self.tv_state.running_apps if app.app_id in AMBIENT_MODE_APP_IDS),
            None,
        )
        was_ambient = self.tv_state.ambient_mode_on
        if fg is None and ambient_app is not None and self.tv_state.power == PowerState.ON:
            if not was_ambient and self._ambient_prev_app_id is None:
                self._capture_ambient_prev_app(allow_recent_fallback=True)
            self._inferred_fg_app_id = None
            self._pending_launch_app_id = None
            self.tv_state.ambient_mode_on = True
            self.tv_state.foreground_app = AppInfo(
                app_id=ambient_app.app_id,
                name="Ambient Mode",
                package_id=ambient_app.package_id or ambient_app.app_id,
                visible=True,
            )
        elif (
            fg is None
            and was_ambient
            and self.tv_state.power == PowerState.ON
            and (time.monotonic() - self._ambient_entered_ts) < 6.0
        ):
            # Ignore brief fg=None gap while Tizen hides the previous app before
            # com.samsung.tv.ambientsetting appears in running_apps (~1-4s on QLED).
            self.tv_state.ambient_mode_on = True
        else:
            self.tv_state.ambient_mode_on = False
            if fg is not None:
                self._inferred_fg_app_id = None
                self.tv_state.foreground_app = fg
                resolved_id = self._resolve_launchable_app_id(fg)
                if self._pending_launch_app_id and (
                    self._pending_launch_app_id in (fg.app_id, resolved_id)
                    or (time.monotonic() - self._pending_launch_ts) >= 6.0
                ):
                    self._pending_launch_app_id = None
                if fg.app_id not in AMBIENT_MODE_APP_IDS and fg.app_id != self.agent_app_id:
                    self._last_user_app = (resolved_id, fg.name, time.monotonic())
                self._clear_ambient_prev_app()
            else:
                if was_ambient:
                    self._clear_ambient_prev_app()
                inferred_app: AppInfo | None = None
                if self.tv_state.power == PowerState.ON:
                    # 1. Promote an app explicitly launched from HA if Tizen does not report
                    #    visible=True for it (e.g. sideloaded native/TizenBrew apps).
                    if (
                        self._pending_launch_app_id
                        and (time.monotonic() - self._pending_launch_ts) <= 10.0
                    ):
                        pending_running = next(
                            (
                                running
                                for running in self.tv_state.running_apps
                                if running.app_id == self._pending_launch_app_id
                            ),
                            None,
                        )
                        if pending_running is not None:
                            self._inferred_fg_app_id = pending_running.app_id
                            self._pending_launch_app_id = None
                    elif self._pending_launch_app_id:
                        self._pending_launch_app_id = None
                    # 2. Detect newly spawned 3rd-party/sideloaded apps that lack visible=True.
                    #    Always check even when an older inferred app is still in running_apps so
                    #    switching from App A -> App B immediately updates foreground to App B.
                    if had_baseline:
                        for running in reversed(self.tv_state.running_apps):
                            if (
                                running.app_id not in prev_running_ids
                                and self._is_inferable_sideload_app(running)
                            ):
                                self._inferred_fg_app_id = running.app_id
                                break
                    # 3. Keep active inferred app while it stays in running_apps.
                    if self._inferred_fg_app_id:
                        matched = next(
                            (
                                running
                                for running in self.tv_state.running_apps
                                if running.app_id == self._inferred_fg_app_id
                            ),
                            None,
                        )
                        if matched is not None:
                            inferred_app = self._lookup_app_info(matched.app_id, matched)
                        else:
                            self._inferred_fg_app_id = None
                else:
                    self._inferred_fg_app_id = None
                    self._pending_launch_app_id = None
                self.tv_state.foreground_app = inferred_app
                if inferred_app is not None:
                    self._last_user_app = (
                        inferred_app.app_id,
                        inferred_app.name,
                        time.monotonic(),
                    )
        if fg is not None and (is_tizentube_app(fg.app_id) or is_official_youtube_app(fg.app_id)):
            self.tv_state.last_youtube_app_id = fg.app_id

        # Trigger an immediate debounced installed-app refresh when a Store opens/closes
        # or when an unknown app appears in foreground_app / running_apps.
        if had_baseline and self.tv_state.power == PowerState.ON:
            curr_running_ids = {app.app_id for app in self.tv_state.running_apps if app.app_id}
            store_ids = {"com.samsung.tv.store", "A2STVStore.Store"}
            store_toggled = bool((curr_running_ids & store_ids) != (prev_running_ids & store_ids))
            unknown_fg = fg is not None and not self._is_known_installed_app(fg)
            unknown_running = any(
                app.app_id not in prev_running_ids
                and self._is_inferable_sideload_app(app)
                and not self._is_known_installed_app(app)
                for app in self.tv_state.running_apps
            )
            if store_toggled or unknown_fg or unknown_running:
                self._schedule_apps_refresh(min_interval=10.0)

    def _is_known_installed_app(self, app: AppInfo) -> bool:
        """Return True if `app` already matches a user-launchable entry in installed_apps."""
        if app.app_id in AMBIENT_MODE_APP_IDS or app.app_id == self.agent_app_id:
            return True
        name_lower = app.name.strip().casefold() if app.name else ""
        base_name = self._base_app_name(app.name) if app.name else ""
        for installed in self.tv_state.installed_apps:
            if not is_user_launchable_app(installed):
                continue
            if installed.app_id == app.app_id:
                return True
            if name_lower and installed.name and installed.name.strip().casefold() == name_lower:
                return True
            if base_name and installed.name and self._base_app_name(installed.name) == base_name:
                return True
        return False

    def _merge_store_apps(
        self, apps: list[AppInfo], store_apps: list[dict[str, Any]]
    ) -> list[AppInfo]:
        """Merge Samsung Smart Hub Store apps (e.g. Netflix, Apple TV, Rakuten TV) without dupes."""
        merged = list(apps)
        known_ids: set[str] = set()
        known_names: set[str] = set()
        known_bases: set[str] = set()
        # Rebuilt on every merge so uninstalled or hidden apps don't leave stale mappings.
        store_map: dict[str, str] = {}
        native_ids_by_name: dict[str, list[str]] = {}
        for existing in apps:
            if not is_user_launchable_app(existing):
                continue
            known_ids.add(existing.app_id)
            if existing.name:
                existing_name = existing.name.strip().casefold()
                known_names.add(existing_name)
                # Built-in apps (YouTube, Internet, ...) launch reliably via the agent.
                if existing.app_id not in BUILTIN_USER_APP_IDS:
                    native_ids_by_name.setdefault(existing_name, []).append(existing.app_id)
                base = self._base_app_name(existing.name)
                if base:
                    known_bases.add(base)

        for item in store_apps:
            sid = str(item.get("appId") or item.get("id") or "").strip()
            sname = str(item.get("name") or "").strip()
            if not sid or not sname or sid in AMBIENT_MODE_APP_IDS:
                continue
            candidate = AppInfo(app_id=sid, name=sname, show=True)
            if not is_user_launchable_app(candidate):
                continue
            name_lower = sname.casefold()
            base = self._base_app_name(sname)
            # DEEP_LINK only works for numeric Store apps, not app_type 4 (native) entries.
            if _NUMERIC_STORE_APP_RE.fullmatch(sid) and str(item.get("app_type")) != "4":
                for native_id in native_ids_by_name.get(name_lower, []):
                    if native_id != sid:
                        store_map[native_id] = sid
            if sid in known_ids or name_lower in known_names or (base and base in known_bases):
                continue
            merged.append(candidate)
            known_ids.add(sid)
            known_names.add(name_lower)
            if base:
                known_bases.add(base)
        self._store_app_ids = store_map
        return merged

    def _schedule_apps_refresh(self, *, min_interval: float = 15.0) -> None:
        """Schedule a single-flight debounced refresh of installed & Smart Hub Store apps."""
        if self._apps_refresh_in_flight:
            return
        if (time.monotonic() - self._last_apps_refresh_ts) < min_interval:
            return
        self.hass.async_create_task(self.async_refresh_apps())

    async def async_refresh_apps(self) -> None:
        """Fetch installed apps, Smart Hub store apps, capabilities, and agent version."""
        if self._apps_refresh_in_flight:
            self._apps_refresh_queued = True
            return
        self._apps_refresh_in_flight = True
        self._apps_refresh_queued = False
        self._last_apps_refresh_ts = time.monotonic()
        try:
            apps: list[AppInfo] = list(self.tv_state.installed_apps)
            agent_ok = self.agent_client is not None and self.agent_client.connected
            if agent_ok and self.agent_client is not None:
                try:
                    apps = await self.agent_client.async_list_apps()
                    caps = await self.agent_client.async_call("probe_capabilities")
                    self.capabilities.agent_capabilities = caps
                    if not self.tv_state.agent_version:
                        with contextlib.suppress(TizenAgentError):
                            health = await self.agent_client.async_get_health()
                            ver = health.get("version")
                            if isinstance(ver, str) and ver.strip():
                                self.tv_state.agent_version = ver.strip()
                except TizenAgentError as exc:
                    _LOGGER.debug("Could not refresh installed apps from agent: %s", exc)

            store_apps: list[dict[str, Any]] = []
            if (
                self.poll_store_apps
                and self.ws_remote.token
                and not self._ws_store_apps_auth_blocked
            ):
                try:
                    store_apps = await self.ws_remote.async_get_installed_apps()
                except WSRemoteAuthError as exc:
                    self._ws_store_apps_auth_blocked = True
                    self._record_contact("ws_store_apps_auth_error", "token rejected or timed out")
                    _LOGGER.warning(
                        "Pausing background :8002 Smart Hub app sync on %s after authorization "
                        "rejection/timeout to avoid repeated TV permission prompts (%s). Re-pair "
                        "WebSocket Remote or disable Smart Hub app sync in Reconfigure.",
                        self.host,
                        exc,
                    )
                except WSRemoteError as exc:
                    _LOGGER.debug(
                        "Could not refresh Smart Hub store apps on %s: %s", self.host, exc
                    )

            if store_apps:
                apps = self._merge_store_apps(apps, store_apps)
                if agent_ok and self.agent_client is not None:
                    with contextlib.suppress(TizenAgentError):
                        await self.agent_client.async_set_store_apps(store_apps)

            if apps or agent_ok:
                self.tv_state.installed_apps = apps
                self.async_set_updated_data(self.tv_state)
        finally:
            self._apps_refresh_in_flight = False
            if self._apps_refresh_queued:
                self._apps_refresh_queued = False
                self.hass.async_create_task(self.async_refresh_apps())

    async def _async_update_data(self) -> TVState:
        """Periodic light reconciliation with :8001, IP Control, UPnP, and linked soundbar."""
        rest_info = await self.rest_client.async_get_device_info()
        if rest_info is None:
            self.tv_state.power = PowerState.OFF
            self.tv_state.foreground_app = None
            self.tv_state.running_apps = []
            self.tv_state.ambient_mode_on = False
            self._inferred_fg_app_id = None
            self._pending_launch_app_id = None
            self._running_apps_initialized = False
            self._clear_ambient_prev_app(clear_recent=True)
            self._cancel_ambient_sleep_timer()
            self._cancel_ambient_restore_task()
            self.tv_state.playback_state = None
            self.tv_state.playback_rate = None
            self.tv_state.ip_control_connected = False
            if self.capabilities.frame_tv_support:
                self.tv_state.art_mode_on = False
            if self.agent_client is not None:
                self.agent_client.set_tv_awake(False)
            await self._poll_soundbar()
            return self.tv_state

        device = rest_info.get("device") if isinstance(rest_info.get("device"), dict) else {}
        if device.get("model"):
            self.tv_state.model = str(device["model"])
        if device.get("modelName"):
            self.tv_state.model_name = str(device["modelName"])
        if device.get("wifiMac") and not self.mac:
            self.mac = str(device["wifiMac"])
            self.tv_state.mac = self.mac
        raw_frame = device.get("FrameTVSupport")
        if isinstance(raw_frame, bool):
            self.capabilities.frame_tv_support = raw_frame
        elif isinstance(raw_frame, str) and raw_frame.strip():
            self.capabilities.frame_tv_support = raw_frame.strip().lower() == "true"

        raw_power = str(device.get("PowerState") or "on").lower()
        self.tv_state.power = PowerState.STANDBY if raw_power == "standby" else PowerState.ON
        if self.agent_client is not None:
            self.agent_client.set_tv_awake(self.tv_state.power == PowerState.ON)

        if self.tv_state.power != PowerState.ON:
            self.tv_state.foreground_app = None
            self.tv_state.running_apps = []
            self.tv_state.ambient_mode_on = False
            self._inferred_fg_app_id = None
            self._pending_launch_app_id = None
            self._running_apps_initialized = False
            self._clear_ambient_prev_app(clear_recent=True)
            self._cancel_ambient_sleep_timer()
            self._cancel_ambient_restore_task()
            self.tv_state.playback_state = None
            self.tv_state.playback_rate = None
            await self._poll_art_mode()
            await self._poll_soundbar()
            return self.tv_state

        if self.agent_client is not None and not self.agent_client.connected:
            self.agent_client.trigger_reconnect()
            if self.kickstart_agent and (time.monotonic() - self._last_kickstart_ts) >= 60.0:
                self._last_kickstart_ts = time.monotonic()
                await self.rest_client.async_kickstart_app(self.agent_app_id)

        # Periodically sync installed + Samsung Store apps so newly installed/removed apps
        # appear automatically in HA, the Lovelace card, Hidden Apps, and Agent visibility checks.
        self._schedule_apps_refresh(min_interval=60.0)

        await self._poll_ip_control_and_upnp()
        await self._poll_art_mode()
        await self._poll_mobilebff()
        await self._poll_soundbar()
        return self.tv_state

    def _is_external_audio_active(self) -> bool:
        return self.tv_state.speaker_select not in (None, "Internal", "AudioOut/Optical")

    def _can_delegate_volume_to_soundbar(self) -> bool:
        return (
            self.soundbar_client is not None
            and self.soundbar_state is not None
            and self.soundbar_state.connected
            and self.soundbar_state.power == PowerState.ON
        )

    def register_mobilebff_entities_callback(self, callback: Callable[[], None]) -> None:
        """Register a one-shot callback invoked if com.samsung.tv.mobilebff is detected later."""
        if self.capabilities.mobilebff_available is True:
            callback()
            return
        self._mobilebff_entity_listeners.append(callback)

    async def _poll_mobilebff(self) -> None:
        """Probe/poll optional com.samsung.tv.mobilebff for custom HDMI names & Quick Settings."""
        if self.capabilities.mobilebff_available is False:
            return
        now = time.monotonic()
        if (
            self._last_mobilebff_ts > 0.0
            and (now - self._last_mobilebff_ts) < MOBILEBFF_POLL_INTERVAL_SECONDS
        ):
            return
        if self.ws_remote.token and self.mobilebff.token != self.ws_remote.token:
            self.mobilebff.set_token(self.ws_remote.token)
        if not self.mobilebff.token:
            return
        self._last_mobilebff_ts = now
        try:
            sources, settings = await self.mobilebff.async_probe_and_read()
        except MobileBFFUnsupportedError:
            if self.capabilities.mobilebff_available is None:
                self.capabilities.mobilebff_available = False
                self._record_contact("mobilebff", "unsupported")
            return
        except MobileBFFAuthError:
            self._record_contact("mobilebff_auth_error", "token rejected")
            return
        except MobileBFFError as exc:
            _LOGGER.debug("MobileBFF poll skipped on %s: %s", self.host, exc)
            return

        if not sources and not settings:
            if self.capabilities.mobilebff_available is None:
                self.capabilities.mobilebff_available = False
                self._record_contact("mobilebff", "empty_response")
            return

        newly_detected = self.capabilities.mobilebff_available is not True
        self.capabilities.mobilebff_available = True
        if sources:
            self.tv_state.mobilebff_sources = sources
            if self.tv_state.input_source is None:
                active_src = next((src for src in sources if src.current), None)
                if active_src is not None:
                    self.tv_state.input_source = active_src.port_key or active_src.name
        if settings:
            self.tv_state.mobilebff_settings = settings
        if newly_detected:
            self._record_contact(
                "mobilebff", f"available ({len(sources)} sources, {len(settings)} settings)"
            )
            listeners = list(self._mobilebff_entity_listeners)
            self._mobilebff_entity_listeners.clear()
            for cb in listeners:
                with contextlib.suppress(Exception):
                    cb()

    async def _poll_art_mode(self) -> None:
        """Query Samsung The Frame Art Mode status when FrameTVSupport is enabled."""
        if not self.capabilities.frame_tv_support:
            return
        if self.ws_remote.token and self.art_mode.token != self.ws_remote.token:
            self.art_mode.set_token(self.ws_remote.token)
        try:
            art_on, current_id = await self.art_mode.async_get_status_and_current(timeout=5.0)
            self.tv_state.art_mode_on = art_on
            if current_id:
                self.tv_state.current_artwork_id = current_id
        except ArtModeError as exc:
            _LOGGER.debug("Frame Art Mode poll skipped: %s", exc)

    def _require_frame_tv(self) -> None:
        if not self.capabilities.frame_tv_support:
            raise HomeAssistantError(
                f"{self.tv_name} ({self.host}) does not report Samsung The Frame Art Mode support "
                "(FrameTVSupport is not enabled on :8001/api/v2/)."
            )
        if self.ws_remote.token and self.art_mode.token != self.ws_remote.token:
            self.art_mode.set_token(self.ws_remote.token)

    async def async_set_art_mode(self, on: bool) -> None:
        """Turn Samsung The Frame Art Mode on or off."""
        self._require_frame_tv()
        try:
            await self.art_mode.async_set_art_mode(on)
        except ArtModeError as exc:
            raise HomeAssistantError(
                f"Could not toggle Art Mode on {self.tv_name}: {exc}"
            ) from None
        self.tv_state.art_mode_on = on
        self.async_set_updated_data(self.tv_state)

    async def async_list_art(self, *, category: str | None = None) -> dict[str, Any]:
        """List stored artworks on The Frame plus current Art Mode status."""
        self._require_frame_tv()
        try:
            artworks = await self.art_mode.async_list_art(category=category)
            with contextlib.suppress(ArtModeError):
                art_on, current_id = await self.art_mode.async_get_status_and_current(timeout=5.0)
                self.tv_state.art_mode_on = art_on
                if current_id:
                    self.tv_state.current_artwork_id = current_id
        except ArtModeError as exc:
            raise HomeAssistantError(f"Could not list artworks on {self.tv_name}: {exc}") from None
        self.async_set_updated_data(self.tv_state)
        return {
            "art_mode": self.tv_state.art_mode_on,
            "current_artwork_id": self.tv_state.current_artwork_id,
            "artworks": artworks,
        }

    async def async_select_art(
        self,
        content_id: str,
        *,
        show: bool = True,
        matte_id: str | None = None,
    ) -> None:
        """Select a stored artwork on The Frame (optionally changing its matte border)."""
        self._require_frame_tv()
        try:
            await self.art_mode.async_select_art(content_id, show=show, matte_id=matte_id)
        except ArtModeError as exc:
            raise HomeAssistantError(
                f"Could not select artwork '{content_id}' on {self.tv_name}: {exc}"
            ) from None
        self.tv_state.current_artwork_id = content_id
        if show:
            self.tv_state.art_mode_on = True
        self.async_set_updated_data(self.tv_state)

    async def _async_load_artwork_bytes(
        self,
        *,
        image_url: str | None = None,
        file_path: str | None = None,
    ) -> tuple[bytes, str]:
        if file_path:
            path_str = file_path.strip()
            is_allowed = getattr(self.hass.config, "is_allowed_path", None)
            if callable(is_allowed) and not is_allowed(path_str):
                raise HomeAssistantError(
                    f"Path '{path_str}' is not in Home Assistant's allowlist_external_dirs."
                )
            path = Path(path_str)

            def _read_file() -> bytes:
                if not path.is_file():
                    raise FileNotFoundError(path_str)
                if path.stat().st_size > MAX_ART_UPLOAD_BYTES:
                    raise ValueError("too_large")
                return path.read_bytes()

            try:
                data = await self.hass.async_add_executor_job(_read_file)
            except FileNotFoundError:
                raise HomeAssistantError(f"Artwork file not found: {path_str}") from None
            except ValueError:
                raise HomeAssistantError("Artwork file exceeds the 25 MB upload limit.") from None
            except OSError as exc:
                raise HomeAssistantError(f"Could not read artwork file: {exc}") from None
        elif image_url:
            resolved = await async_resolve_tv_media_url(self.hass, image_url)
            if not resolved:
                raise HomeAssistantError("Provide a valid image_url or file_path.")
            session = self._session or async_get_clientsession(self.hass)
            try:
                async with session.get(resolved, timeout=aiohttp.ClientTimeout(total=30.0)) as resp:
                    if resp.status != 200:
                        raise HomeAssistantError(f"Artwork image URL returned HTTP {resp.status}.")
                    body = bytearray()
                    async for chunk in resp.content.iter_chunked(256 * 1024):
                        body.extend(chunk)
                        if len(body) > MAX_ART_UPLOAD_BYTES:
                            raise HomeAssistantError(
                                "Artwork image exceeds the 25 MB upload limit."
                            )
                    data = bytes(body)
            except HomeAssistantError:
                raise
            except (aiohttp.ClientError, TimeoutError, OSError) as exc:
                raise HomeAssistantError(f"Could not download artwork image: {exc}") from None
        else:
            raise HomeAssistantError("Provide either image_url or file_path to upload artwork.")

        kind = detect_image_type(data)
        if kind is None:
            raise HomeAssistantError("Only JPEG and PNG artwork images are supported.")
        return data, kind

    async def async_upload_art(
        self,
        *,
        image_url: str | None = None,
        file_path: str | None = None,
        matte_id: str = "none",
        portrait_matte_id: str = "none",
        show: bool = True,
    ) -> dict[str, Any]:
        """Upload a JPEG or PNG image to My Photos on The Frame and optionally display it."""
        self._require_frame_tv()
        image_bytes, file_type = await self._async_load_artwork_bytes(
            image_url=image_url, file_path=file_path
        )
        try:
            content_id = await self.art_mode.async_upload_art(
                image_bytes,
                file_type=file_type,
                matte_id=matte_id,
                portrait_matte_id=portrait_matte_id,
                show=show,
            )
        except ArtModeError as exc:
            raise HomeAssistantError(f"Could not upload artwork to {self.tv_name}: {exc}") from None
        if content_id:
            self.tv_state.current_artwork_id = content_id
        if show:
            self.tv_state.art_mode_on = True
        self.async_set_updated_data(self.tv_state)
        return {"content_id": content_id}

    # -- Ambient Mode & Local Sleep Timer ------------------------------------

    @property
    def ambient_previous_app_id(self) -> str | None:
        return self._ambient_prev_app_id

    @property
    def ambient_previous_app_name(self) -> str | None:
        return self._ambient_prev_app_name

    @staticmethod
    def _base_app_name(name: str) -> str:
        """Strip marketing subtitles like 'Plex - Free Movies & TV' -> 'plex'."""
        for sep in (" - ", " — ", " – ", ": "):
            if sep in name:
                name = name.split(sep, 1)[0]
        return name.strip().casefold()

    def resolve_foreground_native_app_id(self) -> str | None:
        """Return the native Tizen app_id for the current foreground app (e.g. kIciSQlYEM.plex)."""
        fg = self.tv_state.foreground_app
        if fg is None:
            return None
        if fg.app_id in AMBIENT_MODE_APP_IDS:
            return fg.app_id
        return self._resolve_launchable_app_id(fg)

    def _resolve_launchable_app_id(self, app: AppInfo) -> str:
        """Prefer the native installed Tizen app_id over a numeric store_id when launching.

        Never match solely by package_id because multiple Samsung apps can share a single
        package (e.g. YouTube, YouTube Kids, and YouTube TV all share com.samsung.tv.cobalt).
        """
        for installed in self.tv_state.installed_apps:
            if installed.app_id == app.app_id:
                return installed.app_id
        # On-TV Agent preserves the native Tizen app_id on the visible running_apps entry
        # even when foreground_app.app_id is rewritten to a numeric Samsung Store ID.
        fg = self.tv_state.foreground_app
        if fg is None or fg.app_id == app.app_id:
            visible_running = next(
                (
                    running
                    for running in self.tv_state.running_apps
                    if running.visible is True
                    and running.app_id
                    and running.app_id not in AMBIENT_MODE_APP_IDS
                ),
                None,
            )
            if visible_running is not None:
                return visible_running.app_id
        if app.name:
            name_lower = app.name.casefold()
            name_matches = [
                installed
                for installed in self.tv_state.installed_apps
                if installed.name and installed.name.casefold() == name_lower
            ]
            if len(name_matches) == 1:
                return name_matches[0].app_id
            if len(name_matches) > 1 and app.package_id:
                for installed in name_matches:
                    if installed.package_id == app.package_id:
                        return installed.app_id
            if name_matches:
                return name_matches[0].app_id
            base = self._base_app_name(app.name)
            if base:
                base_matches = [
                    installed
                    for installed in self.tv_state.installed_apps
                    if installed.name and self._base_app_name(installed.name) == base
                ]
                if len(base_matches) == 1:
                    return base_matches[0].app_id
        return app.app_id

    def _clear_ambient_prev_app(self, *, clear_recent: bool = False) -> None:
        self._ambient_prev_app_id = None
        self._ambient_prev_app_name = None
        if clear_recent:
            self._last_user_app = None

    def _cancel_ambient_restore_task(self) -> None:
        if self._ambient_restore_task is not None and not self._ambient_restore_task.done():
            self._ambient_restore_task.cancel()
        self._ambient_restore_task = None

    def _capture_ambient_prev_app(self, *, allow_recent_fallback: bool = False) -> None:
        """Remember the active foreground app before entering Ambient Mode."""
        fg = self.tv_state.foreground_app
        if (
            fg is not None
            and fg.app_id
            and fg.app_id not in AMBIENT_MODE_APP_IDS
            and fg.app_id != self.agent_app_id
        ):
            self._ambient_prev_app_id = self._resolve_launchable_app_id(fg)
            self._ambient_prev_app_name = fg.name
            return
        if allow_recent_fallback and self._last_user_app is not None:
            app_id, app_name, ts = self._last_user_app
            if (time.monotonic() - ts) <= 10.0:
                self._ambient_prev_app_id = app_id
                self._ambient_prev_app_name = app_name
                return
        self._clear_ambient_prev_app()

    def _cancel_ambient_sleep_timer(self) -> None:
        if self._ambient_sleep_task is not None and not self._ambient_sleep_task.done():
            self._ambient_sleep_task.cancel()
        self._ambient_sleep_task = None
        self.tv_state.ambient_sleep_timer = "Off"
        self.tv_state.ambient_sleep_ends_at = None

    async def async_enter_ambient_mode(self) -> None:
        """Enter Samsung Ambient Mode via KEY_AMBIENT over :8002."""
        self._cancel_ambient_restore_task()
        if not self.tv_state.ambient_mode_on:
            self._capture_ambient_prev_app()
        self._ambient_entered_ts = time.monotonic()
        await self.async_send_key("KEY_AMBIENT")
        self.tv_state.ambient_mode_on = True
        self.async_set_updated_data(self.tv_state)

    async def _async_restore_post_ambient_app(self, prev_app_id: str) -> None:
        """Wait for Ambient Mode to finish tearing down on the TV, then relaunch prev_app_id."""
        try:
            if self.agent_client is not None and self.agent_client.connected:
                deadline = time.monotonic() + 4.0
                while time.monotonic() < deadline:
                    still_ambient = any(
                        app.app_id in AMBIENT_MODE_APP_IDS for app in self.tv_state.running_apps
                    )
                    if not still_ambient:
                        break
                    await asyncio.sleep(0.15)
                await asyncio.sleep(0.5)
            else:
                await asyncio.sleep(1.8)
            if self.tv_state.power != PowerState.ON or self.tv_state.ambient_mode_on:
                return
            await self.async_launch_app(prev_app_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("Post-ambient app restore (%s) skipped: %s", prev_app_id, exc)
        finally:
            self._ambient_restore_task = None

    async def async_exit_ambient_mode(self) -> None:
        """Return from Samsung Ambient Mode back to the previous app or TV mode."""
        self._cancel_ambient_restore_task()
        prev_app_id = self._ambient_prev_app_id
        self._clear_ambient_prev_app()
        self._ambient_entered_ts = 0.0
        await self.async_send_key("KEY_EXIT")
        self.tv_state.ambient_mode_on = False
        if (
            self.tv_state.foreground_app is not None
            and self.tv_state.foreground_app.app_id in AMBIENT_MODE_APP_IDS
        ):
            self.tv_state.foreground_app = None
        self.async_set_updated_data(self.tv_state)
        if prev_app_id:
            self._ambient_restore_task = self.hass.async_create_task(
                self._async_restore_post_ambient_app(prev_app_id)
            )

    async def async_open_ambient_settings(self) -> None:
        """Open the TV's Ambient Settings screen via On-TV Agent (fallback KEY_AMBIENT)."""
        if self.agent_client is not None and self.agent_client.connected:
            try:
                await self.agent_client.async_launch_app(AMBIENT_SETTINGS_APP_ID)
                return
            except TizenAgentError as exc:
                _LOGGER.debug(
                    "Launching %s failed, falling back to KEY_AMBIENT: %s",
                    AMBIENT_SETTINGS_APP_ID,
                    exc,
                )
        await self.async_send_key("KEY_AMBIENT")

    def get_ambient_sleep_options(self) -> list[str]:
        return list(AMBIENT_SLEEP_OPTIONS)

    async def async_set_ambient_sleep_timer(self, option: str) -> None:
        """Arm or cancel the 100% local sleep timer (Off / 1–4 hours)."""
        if option not in AMBIENT_SLEEP_SECONDS:
            raise HomeAssistantError(
                f"Invalid sleep timer option {option!r}; expected one of {AMBIENT_SLEEP_OPTIONS}."
            )
        self._cancel_ambient_sleep_timer()
        seconds = AMBIENT_SLEEP_SECONDS[option]
        if seconds > 0:
            self.tv_state.ambient_sleep_timer = option
            self.tv_state.ambient_sleep_ends_at = time.time() + seconds

            async def _sleep_and_power_off(delay_s: float) -> None:
                try:
                    await asyncio.sleep(delay_s)
                    self.tv_state.ambient_sleep_timer = "Off"
                    self.tv_state.ambient_sleep_ends_at = None
                    self._ambient_sleep_task = None
                    if self.tv_state.power == PowerState.ON:
                        await self.async_power_off()
                    else:
                        self.async_set_updated_data(self.tv_state)
                except asyncio.CancelledError:
                    raise

            self._ambient_sleep_task = self.hass.async_create_task(_sleep_and_power_off(seconds))
        self.async_set_updated_data(self.tv_state)

    async def _poll_soundbar(self) -> None:
        if self.soundbar_client is not None and self.soundbar_state is not None:
            await self.soundbar_client.async_poll_state(self.soundbar_state)
            if (
                self.tv_state.power == PowerState.ON
                and self._can_delegate_volume_to_soundbar()
                and self.soundbar_state.volume is not None
                and (self._is_external_audio_active() or self.tv_state.volume == 0)
            ):
                self.tv_state.volume = self.soundbar_state.volume
                if self.soundbar_state.muted is not None:
                    self.tv_state.muted = self.soundbar_state.muted

    async def _poll_ip_control_and_upnp(self) -> None:
        if self.ip_control is not None:
            try:
                states = await self.ip_control.async_get_tv_states()
                self.tv_state.ip_control_connected = True
                self.capabilities.ip_control_available = True
                self.tv_state.last_error = None
                self._reauth_triggered = False
                if "volume" in states and states["volume"] is not None:
                    self.tv_state.volume = int(states["volume"])
                if "mute" in states and states["mute"] is not None:
                    mute_val = states["mute"]
                    if isinstance(mute_val, bool):
                        self.tv_state.muted = mute_val
                    else:
                        self.tv_state.muted = str(mute_val).lower() in ("muteon", "true", "on", "1")
                if states.get("inputSource"):
                    self.tv_state.input_source = str(states["inputSource"])
                if states.get("pictureSize"):
                    self.tv_state.picture_size = str(states["pictureSize"])

                self._ingest_setting_option(states.get("soundMode"), "sound")
                self._ingest_setting_option(states.get("pictureMode"), "picture")

                now = time.monotonic()
                if self.capabilities.ip_control_external_speaker is not False and (
                    self._last_external_speakers_ts == 0.0
                    or (now - self._last_external_speakers_ts)
                    >= EXTERNAL_SPEAKER_POLL_INTERVAL_SECONDS
                ):
                    self._last_external_speakers_ts = now
                    try:
                        ext_raw = await self.ip_control.async_get_external_speakers()
                        self.tv_state.external_speakers = [
                            ExternalSpeaker(
                                device_name=dev["deviceName"],
                                device_id=dev["deviceId"],
                            )
                            for dev in ext_raw
                        ]
                        self.capabilities.ip_control_external_speaker = True
                    except IPControlUnsupportedError as exc:
                        if exc.permanent:
                            self.capabilities.ip_control_external_speaker = False
                        _LOGGER.debug("externalSpeakerControl unavailable: %s", exc)
                    except (IPControlModeLockedError, IPControlError) as exc:
                        _LOGGER.debug("externalSpeakerControl skipped: %s", exc)

                if "speakerSelect" in states and isinstance(states["speakerSelect"], str):
                    raw_speaker = states["speakerSelect"]
                    if raw_speaker == "":
                        self._last_selected_external_speaker = None
                        self.tv_state.speaker_select = "TV + Soundbar"
                    else:
                        ext_map = {
                            sp.device_name: sp.device_id for sp in self.tv_state.external_speakers
                        }
                        resolved = resolve_speaker_select_option(raw_speaker, ext_map)
                        ext_names = set(ext_map.keys())
                        if (
                            resolved == "External"
                            and self._last_selected_external_speaker in ext_names
                        ):
                            self.tv_state.speaker_select = self._last_selected_external_speaker
                        else:
                            if resolved in ("Internal", "AudioOut/Optical"):
                                self._last_selected_external_speaker = None
                            self.tv_state.speaker_select = resolved

                if self.capabilities.ip_control_direct_volume is not False:
                    try:
                        self.tv_state.volume = await self.ip_control.async_get_volume()
                        self.capabilities.ip_control_direct_volume = True
                    except IPControlUnsupportedError as exc:
                        if exc.permanent:
                            self.capabilities.ip_control_direct_volume = False
                    except (IPControlModeLockedError, IPControlError):
                        pass
            except IPControlAuthError as exc:
                self.tv_state.ip_control_connected = False
                self.tv_state.last_error = f"IP Control auth error: {exc}"
                self._record_contact("ip_control_auth_error", "token rejected")
                if (
                    not self._reauth_triggered
                    and self.config_entry is not None
                    and hasattr(self.config_entry, "async_start_reauth")
                ):
                    self._reauth_triggered = True
                    self.config_entry.async_start_reauth(self.hass)
            except (IPControlTransportError, IPControlError) as exc:
                self.tv_state.ip_control_connected = False
                _LOGGER.debug("IP Control poll skipped/failed: %s", exc)

        # UPnP volume/mute fallback when IP Control isn't giving volume
        if (
            self.tv_state.volume is None or self.capabilities.ip_control_direct_volume is False
        ) and self.capabilities.upnp_volume_available is not False:
            try:
                self.tv_state.volume = await self.upnp_volume.async_get_volume()
                self.tv_state.muted = await self.upnp_volume.async_get_mute()
                self.capabilities.upnp_volume_available = True
            except UpnpVolumeError:
                if self.capabilities.upnp_volume_available is None:
                    self.capabilities.upnp_volume_available = False

    def get_input_sources(self) -> list[str]:
        """Return TV/HDMI input names (custom MobileBFF labels when available, else HDMI1–4)."""
        if self.tv_state.mobilebff_sources:
            names: list[str] = []
            seen: set[str] = set()
            for src in self.tv_state.mobilebff_sources:
                folded = src.name.casefold()
                if folded not in seen:
                    seen.add(folded)
                    names.append(src.name)
            if names:
                return names
        return list(DEFAULT_HDMI_SOURCES)

    def get_display_input_source(self) -> str | None:
        """Return the active input's custom TV name when MobileBFF provides one."""
        raw = self.tv_state.input_source
        if self.tv_state.mobilebff_sources:
            if raw:
                norm = raw.upper().replace(" ", "")
                for src in self.tv_state.mobilebff_sources:
                    if src.port_key and src.port_key == norm:
                        return src.name
                    if src.name.casefold() == raw.casefold():
                        return src.name
            active_src = next((src for src in self.tv_state.mobilebff_sources if src.current), None)
            if active_src is not None:
                return active_src.name
        return raw

    def get_available_sources(self) -> list[str]:
        sources = self.get_input_sources()
        seen_lower = {s.casefold() for s in sources}
        user_names = sorted(
            {app.name for app in self.tv_state.installed_apps if is_user_launchable_app(app)},
            key=str.casefold,
        )
        for app_name in user_names:
            folded = app_name.casefold()
            if folded not in seen_lower:
                seen_lower.add(folded)
                sources.append(app_name)
        return sources

    def _ingest_setting_option(self, raw_value: Any, kind: str) -> None:
        if not isinstance(raw_value, str) or not raw_value:
            return
        if kind == "sound":
            self.tv_state.sound_mode = raw_value
            if raw_value not in self.tv_state.sound_modes:
                self.tv_state.sound_modes.append(raw_value)
        elif kind == "picture":
            self.tv_state.picture_mode = raw_value
            if raw_value not in self.tv_state.picture_modes:
                self.tv_state.picture_modes.append(raw_value)

    def _merge_options(
        self, defaults: tuple[str, ...], learned: list[str], current: str | None
    ) -> list[str]:
        merged = list(defaults)
        seen = set(merged)
        for item in (*learned, current):
            if item and item not in seen:
                seen.add(item)
                merged.append(item)
        return merged

    def get_audio_output_options(self) -> list[str]:
        """Return selectable audio output targets (Internal, Optical, external speakers)."""
        options = ["Internal", "AudioOut/Optical"]
        seen = set(options)
        for sp in self.tv_state.external_speakers:
            if sp.device_name not in seen:
                seen.add(sp.device_name)
                options.append(sp.device_name)
        current = self.tv_state.speaker_select
        if current and current not in seen:
            options.append(current)
        return options

    def get_sound_mode_options(self) -> list[str]:
        """Return selectable TV sound modes merged with observed firmware modes."""
        return self._merge_options(
            self.profile.default_sound_modes, self.tv_state.sound_modes, self.tv_state.sound_mode
        )

    def get_picture_mode_options(self) -> list[str]:
        """Return selectable TV picture modes merged with observed firmware modes."""
        return self._merge_options(
            self.profile.default_picture_modes,
            self.tv_state.picture_modes,
            self.tv_state.picture_mode,
        )

    def get_soundbar_input_options(self) -> list[str]:
        """Return selectable input sources for the linked Samsung soundbar."""
        if self.soundbar_state is None:
            return list(SOUNDBAR_INPUT_SOURCES.keys())
        return self._merge_options(
            tuple(SOUNDBAR_INPUT_SOURCES.keys()),
            self.soundbar_state.input_sources,
            self.soundbar_state.input_source,
        )

    def get_soundbar_sound_mode_options(self) -> list[str]:
        """Return selectable sound modes for the linked Samsung soundbar."""
        if self.tv_state.power == PowerState.ON and self.tv_state.speaker_select == "TV + Soundbar":
            options = list(SOUNDBAR_Q_SYMPHONY_SOUND_MODES)
            if (
                self.soundbar_state is not None
                and self.soundbar_state.sound_mode
                and self.soundbar_state.sound_mode not in options
            ):
                options.append(self.soundbar_state.sound_mode)
            return options
        if self.soundbar_state is None:
            return list(SOUNDBAR_SOUND_MODES.keys())
        return self._merge_options(
            tuple(SOUNDBAR_SOUND_MODES.keys()),
            self.soundbar_state.sound_modes,
            self.soundbar_state.sound_mode,
        )

    # -- Unified Command Routing ---------------------------------------------

    async def _async_ws_send_key(self, key: str) -> None:
        """Send a remote key over WS (:8002) and surface a safe HomeAssistantError on failure."""
        try:
            await self.ws_remote.async_send_key(key)
        except WSRemoteError:
            raise HomeAssistantError(
                f"Could not send remote command to {self.tv_name} ({self.host}). "
                "Verify the TV is reachable and remote access is allowed."
            ) from None

    async def async_power_on(self) -> None:
        if self.mac:
            await async_send_wol(self.mac)
        if self.ip_control is not None:
            self.ip_control.clear_unreachable_backoff()
            try:
                await self.ip_control.async_power_on()
            except IPControlError:
                pass
        if self.agent_client is not None:
            self.agent_client.set_tv_awake(True)
            self.agent_client.trigger_reconnect()
        await self.async_request_refresh()

    async def async_power_off(self) -> None:
        if self.ip_control is not None:
            try:
                await self.ip_control.async_power_off()
                await self.async_request_refresh()
                return
            except IPControlError:
                pass
        await self._async_ws_send_key("KEY_POWER")
        await self.async_request_refresh()

    async def async_set_volume(self, level_0_to_100: int) -> None:
        level = max(0, min(100, int(level_0_to_100)))
        if self._can_delegate_volume_to_soundbar() and (
            self._is_external_audio_active() or self.tv_state.volume == 0
        ):
            await self.async_soundbar_set_volume(level)
            if self.soundbar_state is not None and self.soundbar_state.volume is not None:
                self.tv_state.volume = self.soundbar_state.volume
                self.async_set_updated_data(self.tv_state)
            return

        mode_locked = False
        if self.ip_control is not None and self.capabilities.ip_control_direct_volume is not False:
            try:
                self.tv_state.volume = await self.ip_control.async_set_volume(level)
                self.capabilities.ip_control_direct_volume = True
                self.async_set_updated_data(self.tv_state)
                return
            except IPControlUnsupportedError as exc:
                if exc.permanent:
                    self.capabilities.ip_control_direct_volume = False
            except IPControlModeLockedError:
                mode_locked = True
            except IPControlError:
                pass

        if mode_locked:
            if self._can_delegate_volume_to_soundbar():
                await self.async_soundbar_set_volume(level)
                if self.soundbar_state is not None and self.soundbar_state.volume is not None:
                    self.tv_state.volume = self.soundbar_state.volume
            self.async_set_updated_data(self.tv_state)
            return

        if self.capabilities.upnp_volume_available is not False:
            try:
                self.tv_state.volume = await self.upnp_volume.async_set_volume(level)
                self.capabilities.upnp_volume_available = True
                self.async_set_updated_data(self.tv_state)
                return
            except UpnpVolumeError:
                pass

        if (
            self.tv_state.volume is not None
            and not mode_locked
            and self.capabilities.ip_control_direct_volume is False
        ):
            diff = level - self.tv_state.volume
            key = "KEY_VOLUP" if diff > 0 else "KEY_VOLDOWN"
            for _ in range(min(abs(diff), 10)):
                await self.async_send_key(key)

    async def async_volume_up(self) -> None:
        if self.ip_control is not None:
            try:
                await self.ip_control.async_volume_up()
                return
            except IPControlError:
                pass
        await self._async_ws_send_key("KEY_VOLUP")

    async def async_volume_down(self) -> None:
        if self.ip_control is not None:
            try:
                await self.ip_control.async_volume_down()
                return
            except IPControlError:
                pass
        await self._async_ws_send_key("KEY_VOLDOWN")

    async def async_set_mute(self, mute: bool) -> None:
        if self._can_delegate_volume_to_soundbar() and self._is_external_audio_active():
            await self.async_soundbar_set_mute(mute)
            if self.soundbar_state is not None and self.soundbar_state.muted is not None:
                self.tv_state.muted = self.soundbar_state.muted
                self.async_set_updated_data(self.tv_state)
            return

        if self.ip_control is not None:
            try:
                self.tv_state.muted = await self.ip_control.async_set_mute(mute)
                self.async_set_updated_data(self.tv_state)
                return
            except IPControlError:
                pass
        if self.capabilities.upnp_volume_available is not False:
            try:
                self.tv_state.muted = await self.upnp_volume.async_set_mute(mute)
                self.async_set_updated_data(self.tv_state)
                return
            except UpnpVolumeError:
                pass
        await self._async_ws_send_key("KEY_MUTE")

    async def async_select_source(self, source: str) -> None:
        # 0. Exact MobileBFF source_id (e.g. s/source.layer.hdmi@HDMI1)
        exact_bff = next(
            (src for src in self.tv_state.mobilebff_sources if src.source_id == source),
            None,
        )
        if exact_bff is not None:
            self._clear_inferred_foreground()
            if self.ws_remote.token and self.mobilebff.token != self.ws_remote.token:
                self.mobilebff.set_token(self.ws_remote.token)
            try:
                await self.mobilebff.async_launch_source(exact_bff.source_id)
                self.tv_state.input_source = exact_bff.port_key or exact_bff.name
                self.async_set_updated_data(self.tv_state)
                return
            except MobileBFFError as exc:
                _LOGGER.debug("MobileBFF launch_source (%s) failed: %s", source, exc)
                if exact_bff.port_key and exact_bff.port_key in HDMI_KEY_FALLBACK:
                    source = exact_bff.port_key

        # 1. Check installed apps by name or exact app_id. When several entries share the
        # name (native agent id + Store appId), prefer the one with a Store appId.
        matches = [app for app in self.tv_state.installed_apps if source in (app.name, app.app_id)]
        if matches:
            preferred = next(
                (
                    app
                    for app in matches
                    if app.app_id in self._store_app_ids
                    or _NUMERIC_STORE_APP_RE.fullmatch(app.app_id)
                ),
                matches[0],
            )
            await self.async_launch_app(preferred.app_id)
            return

        # 2. Try custom MobileBFF HDMI/TV input name (e.g. "PlayStation 5")
        normalized = source.upper().replace(" ", "")
        matched_bff = next(
            (
                src
                for src in self.tv_state.mobilebff_sources
                if src.name.casefold() == source.casefold()
                or (src.port_key and src.port_key == normalized)
            ),
            None,
        )
        if matched_bff is not None:
            self._clear_inferred_foreground()
            if self.ws_remote.token and self.mobilebff.token != self.ws_remote.token:
                self.mobilebff.set_token(self.ws_remote.token)
            try:
                await self.mobilebff.async_launch_source(matched_bff.source_id)
                self.tv_state.input_source = matched_bff.port_key or matched_bff.name
                self.async_set_updated_data(self.tv_state)
                return
            except MobileBFFError as exc:
                _LOGGER.debug("MobileBFF launch_source (%s) failed: %s", matched_bff.name, exc)
                if matched_bff.port_key:
                    normalized = matched_bff.port_key

        # 3. Try HDMI / TV input switching via IP Control or WS remote key
        if normalized in HDMI_KEY_FALLBACK:
            self._clear_inferred_foreground()
            if (
                self.ip_control is not None
                and self.capabilities.ip_control_input_source is not False
            ):
                try:
                    await self.ip_control.async_set_input_source(normalized)
                    self.tv_state.input_source = normalized
                    self.capabilities.ip_control_input_source = True
                    self.async_set_updated_data(self.tv_state)
                    return
                except IPControlUnsupportedError as exc:
                    if exc.permanent:
                        self.capabilities.ip_control_input_source = False
                except IPControlError:
                    pass
            await self._async_ws_send_key(HDMI_KEY_FALLBACK[normalized])
            return

        # 3. Assume explicit app_id
        await self.async_launch_app(source)

    async def async_launch_app(self, app_id: str) -> None:
        launched = False
        # Some Store apps (e.g. BBC iPlayer on Tizen 5.0) are listed by the agent under a
        # native id whose tizen.application.launch() succeeds without opening anything.
        # Launch them by their Store appId over :8002. Skip this without a paired WS token,
        # which would show an Allow prompt and time out before reaching the agent.
        store_id = self._store_app_ids.get(app_id)
        if store_id and self.ws_remote.token:
            try:
                await self.ws_remote.async_launch_app(store_id)
                launched = True
            except WSRemoteError as exc:
                _LOGGER.debug("Store launch of %s (%s) failed: %s", app_id, store_id, exc)
        elif not store_id and (known_id := KNOWN_STORE_APP_IDS.get(app_id)):
            # Some TVs return no Store list, so there is no mapping to use. :8001 needs no token.
            launched = await self.rest_client.async_kickstart_app(known_id, timeout=5.0)
        if not launched and self.agent_client is not None and self.agent_client.connected:
            try:
                aliases = dict(self.profile.agent_launch_aliases)
                await self.agent_client.async_launch_app(aliases.get(app_id, app_id))
                launched = True
            except TizenAgentError:
                pass
        if not launched:
            try:
                await self.ws_remote.async_launch_app(app_id)
                launched = True
            except WSRemoteError:
                await self.rest_client.async_kickstart_app(app_id)
                launched = True
        info = self._lookup_app_info(app_id)
        if self._is_inferable_sideload_app(info):
            self._pending_launch_app_id = app_id
            self._pending_launch_ts = time.monotonic()
            # If already running and no other app is visible, show it right away.
            running_match = next(
                (app for app in self.tv_state.running_apps if app.app_id == app_id),
                None,
            )
            if running_match is not None and (
                self.tv_state.foreground_app is None
                or self.tv_state.foreground_app.app_id == self._inferred_fg_app_id
            ):
                self._inferred_fg_app_id = app_id
                self._pending_launch_app_id = None
                self.tv_state.foreground_app = self._lookup_app_info(app_id, running_match)
                self.async_set_updated_data(self.tv_state)

    async def async_kill_app(self, app_id: str) -> int:
        if self.agent_client is None or not self.agent_client.connected:
            raise TizenAgentError("kill_app requires connected On-TV Agent")

        fg = self.tv_state.foreground_app
        native_fg_id = self.resolve_foreground_native_app_id()
        targets_foreground = fg is not None and app_id in (fg.app_id, native_fg_id)

        killed = await self.agent_client.async_kill_app(app_id)
        if killed > 0:
            if app_id == self._inferred_fg_app_id:
                self._clear_inferred_foreground(notify=True)
            return killed

        # If caller passed a numeric Store ID (e.g. 3201512006963 for Plex) while the native
        # Tizen context runs under another ID (kIciSQlYEM.plex), try killing the native ID too.
        if targets_foreground and native_fg_id and native_fg_id != app_id:
            killed = await self.agent_client.async_kill_app(native_fg_id)
            if killed > 0:
                if native_fg_id == self._inferred_fg_app_id:
                    self._clear_inferred_foreground(notify=True)
                return killed

        # Launcher-stub apps (e.g. Prime Video's evKhCgZelL.AmazonIgnitionLauncher2) hand off
        # playback to a separate hidden/native runtime not exposed to tizen.application.kill();
        # fall back to KEY_EXIT when closing the active foreground app.
        if targets_foreground:
            await self.async_send_key("KEY_EXIT")
            self._clear_inferred_foreground(notify=True)
            return 1

        return 0

    async def async_send_key(self, key: str) -> None:
        try:
            await self.ws_remote.async_send_key(key)
        except WSRemoteError:
            if self.ip_control is not None:
                try:
                    await self.ip_control.async_send_key(key)
                except IPControlError:
                    raise HomeAssistantError(
                        f"Could not send remote command to {self.tv_name} ({self.host}). "
                        "Verify the TV is reachable and remote access is allowed."
                    ) from None
            else:
                raise HomeAssistantError(
                    f"Could not send remote command to {self.tv_name} ({self.host}). "
                    "Verify the TV is reachable and remote access is allowed."
                ) from None
        if key in (
            "KEY_EXIT",
            "KEY_HOME",
            "KEY_SOURCE",
            "KEY_TV",
            "KEY_HDMI",
            "KEY_HDMI1",
            "KEY_HDMI2",
            "KEY_HDMI3",
            "KEY_HDMI4",
        ):
            self._clear_inferred_foreground(notify=True)

    async def async_send_keys(
        self,
        keys: Sequence[str],
        *,
        repeats: int = 1,
        delay: float = 0.3,
        hold: float = 0.0,
    ) -> None:
        """Send a sequence of remote keys (with optional repeats, delay, or hold)."""
        try:
            await self.ws_remote.async_send_keys(keys, repeats=repeats, delay=delay, hold=hold)
            self._record_contact("send_keys", f"{len(keys)} key(s) x{repeats}")
        except WSRemoteError:
            raise HomeAssistantError(
                f"Could not send remote keys to {self.tv_name} ({self.host}). "
                "Verify the TV is powered on and remote access is allowed."
            ) from None

    async def async_hold_key(self, key: str, *, duration: float = 1.0) -> None:
        """Press and hold a remote key for `duration` seconds."""
        try:
            await self.ws_remote.async_hold_key(key, duration=duration)
            self._record_contact("hold_key", f"{key} ({duration:.1f}s)")
        except WSRemoteError:
            raise HomeAssistantError(
                f"Could not hold remote key on {self.tv_name} ({self.host})."
            ) from None

    async def async_send_text(self, text: str, *, done: bool = True) -> None:
        """Type text into the TV's currently focused on-screen keyboard."""
        try:
            await self.ws_remote.async_send_text(text, done=done)
            self._record_contact("send_text", f"{len(text)} chars")
        except WSRemoteError:
            raise HomeAssistantError(
                f"Could not send text input to {self.tv_name} ({self.host})."
            ) from None

    async def async_pointer(
        self,
        *,
        dx: int = 0,
        dy: int = 0,
        click: str | None = None,
        scroll: str | None = None,
        steps: int = 1,
    ) -> None:
        """Move, click, or scroll the TV's pointer over :8002 WS."""
        try:
            if dx or dy:
                await self.ws_remote.async_move_pointer(dx, dy)
            if click in ("left", "right"):
                await self.ws_remote.async_click_pointer(click)
            if scroll in ("up", "down"):
                await self.ws_remote.async_scroll_pointer(scroll, steps=steps)
            self._record_contact("pointer", f"dx={dx},dy={dy},click={click},scroll={scroll}")
        except WSRemoteError:
            raise HomeAssistantError(
                f"Could not control pointer on {self.tv_name} ({self.host})."
            ) from None

    def _find_installed_tizentube_id(self) -> str | None:
        for app in self.tv_state.installed_apps:
            if is_tizentube_app(app.app_id):
                return app.app_id
        for app in self.tv_state.running_apps:
            if is_tizentube_app(app.app_id):
                return app.app_id
        if self.tv_state.foreground_app and is_tizentube_app(self.tv_state.foreground_app.app_id):
            return self.tv_state.foreground_app.app_id
        return None

    async def async_open_url(self, url: str, *, app: str = "auto") -> None:
        """Open a URL in TizenTube, Official YouTube, or the TV browser.

        When `url` is a YouTube link and `app` is `"auto"`:
          1. Uses the most recently opened YouTube app (TizenTube vs Official YouTube).
          2. If none seen yet, prefers installed TizenTube when the On-TV Agent is connected.
          3. Otherwise launches the Official YouTube app via DIAL + YouTube Lounge.
        """
        cleaned = url.strip()
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise HomeAssistantError("URL must start with http:// or https://")

        mode = (app or "auto").strip().lower()
        yt_link = parse_youtube_url(cleaned) if mode != "browser" else None

        if yt_link is not None:
            installed_tt = self._find_installed_tizentube_id()
            agent_ready = self.agent_client is not None and self.agent_client.connected
            target = mode
            if target == "auto":
                last_yt = self.tv_state.last_youtube_app_id
                if last_yt and is_tizentube_app(last_yt) and agent_ready:
                    target = "tizentube"
                elif last_yt and is_official_youtube_app(last_yt):
                    target = "youtube"
                elif installed_tt and agent_ready:
                    target = "tizentube"
                else:
                    target = "youtube"

            if target == "tizentube":
                if not agent_ready or self.agent_client is None:
                    raise HomeAssistantError(
                        "Opening YouTube links in TizenTube requires a connected On-TV Agent."
                    )
                tt_id = installed_tt or DEFAULT_TIZENTUBE_APP_ID
                is_running = any(a.app_id == tt_id for a in self.tv_state.running_apps) or (
                    self.tv_state.foreground_app is not None
                    and self.tv_state.foreground_app.app_id == tt_id
                )
                try:
                    if is_running:
                        with contextlib.suppress(TizenAgentError):
                            await self.agent_client.async_kill_app(tt_id)
                            await asyncio.sleep(0.35)
                    payload = json.dumps(
                        {
                            "moduleName": "@foxreis/tizentube",
                            "moduleType": "npm",
                            "args": yt_link.to_tizentube_args(),
                        }
                    )
                    await self.agent_client.async_launch_app(
                        tt_id,
                        app_control_data=[{"key": "module", "value": [payload]}],
                    )
                    self.tv_state.last_youtube_app_id = tt_id
                    self._record_contact("open_url", f"tizentube:{yt_link.video_id}")
                    return
                except TizenAgentError:
                    raise HomeAssistantError(
                        f"Could not launch YouTube video in TizenTube on {self.tv_name}."
                    ) from None

            if target == "youtube":
                try:
                    await async_play_youtube_official(
                        self.host,
                        self._session,
                        yt_link,
                        client_name=self.tv_name,
                    )
                    self.tv_state.last_youtube_app_id = OFFICIAL_YOUTUBE_APP_IDS[0]
                    self._record_contact("open_url", f"youtube:{yt_link.video_id}")
                    return
                except YouTubeLoungeError:
                    raise HomeAssistantError(
                        f"Could not cast YouTube video to official YouTube app on {self.tv_name}."
                    ) from None

        try:
            await self.ws_remote.async_open_browser_url(cleaned)
            self._record_contact("open_url", f"browser:{parsed.netloc}")
        except WSRemoteError:
            raise HomeAssistantError(
                f"Could not open URL in TV browser on {self.tv_name} ({self.host})."
            ) from None

    async def async_play_media_url(
        self,
        url: str,
        *,
        mime_type: str = "",
        title: str = "Home Assistant",
        autoplay: bool = True,
        restore_source: bool = False,
        restore_poll_interval: float = 1.0,
        restore_max_wait: float = 45.0,
    ) -> None:
        """Cast a local HTTP media or TTS URL to the TV via UPnP AVTransport (:9197)."""
        if self._restore_task is not None and not self._restore_task.done():
            self._restore_task.cancel()
            self._restore_task = None

        prev_app_id = (
            self.tv_state.foreground_app.app_id
            if self.tv_state.foreground_app is not None
            else None
        )
        prev_input = self.tv_state.input_source

        try:
            await self.upnp_avtransport.async_play_url(
                url,
                mime_type=mime_type,
                title=title,
                autoplay=autoplay,
            )
        except UpnpAVTransportError:
            raise HomeAssistantError(
                f"Could not cast media to {self.tv_name} ({self.host}) on port 9197. "
                "Verify the TV is powered on and the media URL is reachable over HTTP."
            ) from None

        if restore_source and autoplay and (prev_app_id or prev_input):
            self._restore_task = self.hass.async_create_task(
                self._async_restore_after_media(
                    prev_app_id,
                    prev_input,
                    poll_interval=restore_poll_interval,
                    max_wait=restore_max_wait,
                )
            )

    async def _async_restore_after_media(
        self,
        prev_app_id: str | None,
        prev_input: str | None,
        *,
        poll_interval: float = 1.0,
        max_wait: float = 45.0,
    ) -> None:
        """Wait for a short TTS/announcement clip to finish, then restore previous app/input."""
        seen_playing = False
        elapsed = 0.0
        polls = 0
        try:
            while elapsed < max_wait:
                await asyncio.sleep(poll_interval)
                elapsed += poll_interval
                polls += 1
                try:
                    state = await self.upnp_avtransport.async_get_transport_state()
                except UpnpAVTransportError:
                    break
                if state in ("PLAYING", "TRANSITIONING"):
                    seen_playing = True
                    continue
                if state in ("STOPPED", "NO_MEDIA_PRESENT") and (seen_playing or polls >= 3):
                    break
            if prev_app_id:
                await self.async_launch_app(prev_app_id)
            elif prev_input:
                await self.async_select_source(prev_input)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("Post-announcement source restore skipped: %s", exc)

    # -- On-TV Full-Screen Alert, Notify & Live Camera Display (:8765) -------

    def _display_entry_id(self) -> str:
        if self.config_entry is not None and getattr(self.config_entry, "entry_id", None):
            return str(self.config_entry.entry_id)
        return self.host

    def _revoke_display_tokens(self) -> None:
        get_camera_proxy_store(self.hass).revoke_entry(self._display_entry_id())

    def _cancel_display_restore_task(self) -> None:
        if self._display_restore_task is not None and not self._display_restore_task.done():
            self._display_restore_task.cancel()
        self._display_restore_task = None

    def _capture_display_prev_source(self, restore_source: bool) -> None:
        """Snapshot the active app or HDMI input before opening an on-TV alert/camera."""
        self._display_restore_enabled = bool(restore_source)
        if self._display_active:
            return
        fg = self.tv_state.foreground_app
        fg_id = fg.app_id if fg is not None else None
        if fg_id and fg_id != self.agent_app_id:
            self._display_prev_app_id = fg_id
        else:
            self._display_prev_app_id = None
        self._display_prev_input = self.tv_state.input_source

    def _on_display_closed(self, reason: str) -> None:
        was_active = self._display_active
        should_restore = self._display_restore_enabled and was_active
        prev_app = self._display_prev_app_id
        prev_input = self._display_prev_input
        self._display_active = False
        self._display_restore_enabled = False
        self._display_prev_app_id = None
        self._display_prev_input = None
        self._cancel_display_restore_task()
        self._revoke_display_tokens()
        self._record_contact("display_closed", reason)
        if should_restore and (prev_app or prev_input):
            self.hass.async_create_task(self._async_restore_display_source(prev_app, prev_input))

    async def _async_restore_display_source(
        self, prev_app_id: str | None, prev_input: str | None
    ) -> None:
        try:
            await asyncio.sleep(0.35)
            if prev_app_id and prev_app_id != self.agent_app_id:
                await self.async_launch_app(prev_app_id)
            elif prev_input:
                await self.async_select_source(prev_input)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("Post-display source restore skipped: %s", exc)

    def _schedule_display_fallback_restore(self, duration: float) -> None:
        self._cancel_display_restore_task()
        if duration <= 0 or not self._display_restore_enabled:
            return

        async def _fallback() -> None:
            try:
                await asyncio.sleep(duration + 2.0)
                if self._display_active:
                    self._on_display_closed("timeout_fallback")
            except asyncio.CancelledError:
                raise

        self._display_restore_task = self.hass.async_create_task(_fallback())

    def _require_connected_agent(self) -> TizenAgentClient:
        if self.agent_client is None or not self.agent_client.connected:
            raise HomeAssistantError(
                f"On-TV Agent is not connected on {self.tv_name} ({self.host}). "
                "Install and pair Samsung Tizen Local Agent to show on-TV alerts or cameras."
            )
        return self.agent_client

    def _build_camera_proxy_urls(
        self,
        camera_entity_id: str,
        *,
        ttl_seconds: float,
        refresh_interval: float = 1.0,
    ) -> tuple[str, str]:
        base = resolve_local_base_url(self.hass)
        if not base:
            raise HomeAssistantError(
                "Could not determine a local Home Assistant URL for the TV to reach the camera "
                "proxy. Configure Home Assistant's Local Network URL in "
                "Settings → System → Network."
            )
        token = get_camera_proxy_store(self.hass).issue(
            entity_id=camera_entity_id,
            entry_id=self._display_entry_id(),
            ttl_seconds=ttl_seconds,
            refresh_interval=refresh_interval,
        )
        snap_url = base + PROXY_SNAPSHOT_PATH.format(token=token)
        stream_url = base + PROXY_STREAM_PATH.format(token=token)
        return stream_url, snap_url

    async def async_show_message(
        self,
        message: str,
        *,
        title: str | None = None,
        severity: str = "info",
        duration: float = 12.0,
        image_url: str | None = None,
        camera_entity_id: str | None = None,
        message_id: str | None = None,
        restore_source: bool = True,
    ) -> None:
        """Display a full-screen alert/notification card via the On-TV Agent."""
        agent = self._require_connected_agent()
        self._capture_display_prev_source(restore_source)
        self._revoke_display_tokens()

        resolved_img: str | None = None
        if camera_entity_id:
            ttl = max(float(duration) + 60.0, 120.0) if duration > 0 else 600.0
            _, resolved_img = self._build_camera_proxy_urls(camera_entity_id, ttl_seconds=ttl)
        elif image_url:
            resolved_img = await async_resolve_tv_media_url(self.hass, image_url)

        payload: dict[str, Any] = {
            "mode": "message",
            "title": title or "Home Assistant",
            "message": message,
            "severity": severity,
            "duration": float(duration),
            "ui_app_id": self.agent_app_id,
            "launch_ui": True,
        }
        if resolved_img:
            payload["image_url"] = resolved_img
        if message_id:
            payload["id"] = message_id

        try:
            await agent.async_show_display(payload)
        except TizenAgentError as exc:
            self._revoke_display_tokens()
            raise HomeAssistantError(
                f"Could not display message on {self.tv_name}: {exc}"
            ) from None

        self._display_active = True
        self._schedule_display_fallback_restore(float(duration))

    async def async_update_message(
        self,
        *,
        message: str | None = None,
        title: str | None = None,
        severity: str | None = None,
        image_url: str | None = None,
        camera_entity_id: str | None = None,
        caption: str | None = None,
        duration: float | None = None,
        message_id: str | None = None,
    ) -> None:
        """Live-update an active on-TV alert message or camera caption without relaunching."""
        agent = self._require_connected_agent()
        payload: dict[str, Any] = {}
        if message_id:
            payload["id"] = message_id
        if title is not None:
            payload["title"] = title
        if message is not None:
            payload["message"] = message
        if severity is not None:
            payload["severity"] = severity
        if caption is not None:
            payload["caption"] = caption
        if duration is not None:
            payload["duration"] = float(duration)

        if camera_entity_id:
            ttl = max(float(duration or 60.0) + 60.0, 120.0)
            _, snap_url = self._build_camera_proxy_urls(camera_entity_id, ttl_seconds=ttl)
            payload["image_url"] = snap_url
        elif image_url is not None:
            payload["image_url"] = (
                await async_resolve_tv_media_url(self.hass, image_url) if image_url else ""
            )

        try:
            await agent.async_update_display(payload)
        except TizenAgentError as exc:
            raise HomeAssistantError(f"Could not update display on {self.tv_name}: {exc}") from None

        if duration is not None and self._display_active:
            self._schedule_display_fallback_restore(float(duration))

    async def async_play_camera(
        self,
        *,
        camera_entity_ids: Sequence[str] | None = None,
        stream_url: str | Sequence[str] | None = None,
        snapshot_url: str | Sequence[str] | None = None,
        title: str | None = None,
        caption: str | None = None,
        duration: float = 30.0,
        refresh_interval: float = 1.0,
        restore_source: bool = True,
    ) -> None:
        """Stream 1 to 4 HA camera entities or direct MJPEG/snapshot URLs on the TV."""
        agent = self._require_connected_agent()
        cameras: list[dict[str, Any]] = []
        ttl = max(float(duration) + 60.0, 120.0) if duration > 0 else 600.0
        refresh_ms = max(250, int(round(float(refresh_interval) * 1000)))

        self._capture_display_prev_source(restore_source)
        self._revoke_display_tokens()

        for cam_id in list(camera_entity_ids or [])[:4]:
            cam_stream, cam_snap = self._build_camera_proxy_urls(
                cam_id, ttl_seconds=ttl, refresh_interval=refresh_interval
            )
            cam_title = title
            if not cam_title or len(camera_entity_ids or []) > 1:
                st = getattr(self.hass, "states", None)
                state_obj = st.get(cam_id) if st is not None else None
                cam_title = (
                    state_obj.attributes.get("friendly_name")
                    if state_obj is not None and isinstance(state_obj.attributes, dict)
                    else None
                ) or cam_id
            cameras.append(
                {
                    "title": str(cam_title),
                    "stream_url": cam_stream,
                    "snapshot_url": cam_snap,
                    "refresh_ms": refresh_ms,
                }
            )

        raw_streams = [stream_url] if isinstance(stream_url, str) else list(stream_url or [])
        raw_snaps = [snapshot_url] if isinstance(snapshot_url, str) else list(snapshot_url or [])
        direct_count = max(len(raw_streams), len(raw_snaps))
        for idx in range(direct_count):
            if len(cameras) >= 4:
                break
            s_raw = raw_streams[idx] if idx < len(raw_streams) else None
            p_raw = raw_snaps[idx] if idx < len(raw_snaps) else None
            resolved_stream = await async_resolve_tv_media_url(self.hass, s_raw) if s_raw else None
            resolved_snap = await async_resolve_tv_media_url(self.hass, p_raw) if p_raw else None
            if resolved_stream or resolved_snap:
                cam_label = (
                    title
                    if title and direct_count == 1 and not cameras
                    else (f"{title} {idx + 1}" if title else f"Camera {len(cameras) + 1}")
                )
                cameras.append(
                    {
                        "title": cam_label,
                        "stream_url": resolved_stream,
                        "snapshot_url": resolved_snap,
                        "refresh_ms": refresh_ms,
                    }
                )

        if not cameras:
            raise HomeAssistantError(
                "Provide at least one camera_entity_id, stream_url, or snapshot_url."
            )

        payload: dict[str, Any] = {
            "mode": "camera",
            "title": title or cameras[0]["title"],
            "caption": caption or "",
            "cameras": cameras,
            "duration": float(duration),
            "ui_app_id": self.agent_app_id,
            "launch_ui": True,
        }

        try:
            await agent.async_show_display(payload)
        except TizenAgentError as exc:
            self._revoke_display_tokens()
            raise HomeAssistantError(
                f"Could not start camera view on {self.tv_name}: {exc}"
            ) from None

        self._display_active = True
        self._schedule_display_fallback_restore(float(duration))

    async def async_dismiss_display(self) -> None:
        """Immediately close any active alert or camera view on the TV."""
        agent = self._require_connected_agent()
        try:
            await agent.async_clear_display(reason="dismissed")
        except TizenAgentError as exc:
            raise HomeAssistantError(
                f"Could not dismiss display on {self.tv_name}: {exc}"
            ) from None
        self._on_display_closed("dismissed")

    async def async_set_audio_output(self, option: str) -> None:
        """Switch TV audio output between Internal, Optical, or an external speaker."""
        if self.ip_control is None:
            return
        if option == "TV + Soundbar":
            _LOGGER.debug(
                "Q-Symphony (%s) is readback-only over IP Control :1515; ignoring write",
                option,
            )
            self.async_set_updated_data(self.tv_state)
            return
        matched_ext = next(
            (
                sp
                for sp in self.tv_state.external_speakers
                if option in (sp.device_name, sp.device_id)
            ),
            None,
        )
        if matched_ext is None and option == "External" and self.tv_state.external_speakers:
            matched_ext = next(
                (
                    sp
                    for sp in self.tv_state.external_speakers
                    if "hdmi" in sp.device_name.lower() or "arc" in sp.device_name.lower()
                ),
                self.tv_state.external_speakers[0],
            )
        try:
            if matched_ext is not None:
                await self.ip_control.async_set_external_speaker(
                    matched_ext.device_name, matched_ext.device_id
                )
                self._last_selected_external_speaker = matched_ext.device_name
                self.tv_state.speaker_select = matched_ext.device_name
            else:
                await self.ip_control.async_set_speaker_select(option)
                self._last_selected_external_speaker = None
                self.tv_state.speaker_select = option
            self.capabilities.ip_control_speaker_select = True
            self.async_set_updated_data(self.tv_state)
            self.hass.async_create_task(self.async_request_refresh())
        except IPControlUnsupportedError as exc:
            if exc.permanent:
                self.capabilities.ip_control_speaker_select = False
            _LOGGER.debug("Audio output selection %r unsupported: %s", option, exc)
            self.async_set_updated_data(self.tv_state)
        except (IPControlModeLockedError, IPControlError) as exc:
            _LOGGER.debug("Audio output selection %r rejected: %s", option, exc)
            self.async_set_updated_data(self.tv_state)

    async def _async_apply_ip_mode(
        self,
        *,
        kind: str,
        cap_attr: str,
        value: str,
        setter: Any,
    ) -> None:
        if self.ip_control is None:
            return
        try:
            updated = await setter(value)
            self._ingest_setting_option(updated, kind)
            setattr(self.capabilities, cap_attr, True)
            self.async_set_updated_data(self.tv_state)
        except IPControlUnsupportedError as exc:
            if exc.permanent:
                setattr(self.capabilities, cap_attr, False)
            _LOGGER.debug("%s setting %r unsupported: %s", kind, value, exc)
            self.async_set_updated_data(self.tv_state)
        except (IPControlModeLockedError, IPControlError) as exc:
            _LOGGER.debug("%s setting %r rejected: %s", kind, value, exc)
            self.async_set_updated_data(self.tv_state)

    async def async_set_sound_mode(self, mode: str) -> None:
        """Set TV sound mode via IP Control soundModeControl."""
        if self.ip_control is None:
            return
        await self._async_apply_ip_mode(
            kind="sound",
            cap_attr="ip_control_sound_mode",
            value=mode,
            setter=self.ip_control.async_set_sound_mode,
        )

    async def async_set_picture_mode(self, mode: str) -> None:
        """Set TV picture mode via IP Control pictureModeControl."""
        if self.ip_control is None:
            return
        await self._async_apply_ip_mode(
            kind="picture",
            cap_attr="ip_control_picture_mode",
            value=mode,
            setter=self.ip_control.async_set_picture_mode,
        )

    # -- Linked Soundbar Commands (:1516) ------------------------------------

    async def _async_run_soundbar_cmd(self, coro_fn: Any) -> None:
        if self.soundbar_client is None or self.soundbar_state is None:
            return
        try:
            await coro_fn()
            self.soundbar_state.connected = True
            self.soundbar_state.last_error = None
        except IPControlError as exc:
            _LOGGER.debug("Soundbar command failed: %s", exc)
            self.soundbar_state.last_error = str(exc)
        self.async_set_updated_data(self.tv_state)

    async def async_soundbar_power_on(self) -> None:
        async def _op() -> None:
            assert self.soundbar_client is not None and self.soundbar_state is not None
            await self.soundbar_client.async_power_on()
            self.soundbar_state.power = PowerState.ON

        await self._async_run_soundbar_cmd(_op)

    async def async_soundbar_power_off(self) -> None:
        async def _op() -> None:
            assert self.soundbar_client is not None and self.soundbar_state is not None
            await self.soundbar_client.async_power_off()
            self.soundbar_state.power = PowerState.STANDBY

        await self._async_run_soundbar_cmd(_op)

    async def async_soundbar_set_volume(self, level_0_to_100: int) -> None:
        level = max(0, min(100, int(level_0_to_100)))

        async def _op() -> None:
            assert self.soundbar_client is not None and self.soundbar_state is not None
            self.soundbar_state.volume = await self.soundbar_client.async_set_volume(level)

        await self._async_run_soundbar_cmd(_op)

    async def async_soundbar_set_mute(self, mute: bool) -> None:
        async def _op() -> None:
            assert self.soundbar_client is not None and self.soundbar_state is not None
            self.soundbar_state.muted = await self.soundbar_client.async_set_mute(mute)

        await self._async_run_soundbar_cmd(_op)

    async def async_soundbar_select_source(self, source: str) -> None:
        async def _op() -> None:
            assert self.soundbar_client is not None and self.soundbar_state is not None
            updated = await self.soundbar_client.async_set_input_source(source)
            self.soundbar_state.input_source = updated
            if updated not in self.soundbar_state.input_sources:
                self.soundbar_state.input_sources.append(updated)

        await self._async_run_soundbar_cmd(_op)

    async def async_soundbar_set_sound_mode(self, mode: str) -> None:
        async def _op() -> None:
            assert self.soundbar_client is not None and self.soundbar_state is not None
            updated = await self.soundbar_client.async_set_sound_mode(mode)
            self.soundbar_state.sound_mode = updated
            if updated not in self.soundbar_state.sound_modes:
                self.soundbar_state.sound_modes.append(updated)

        await self._async_run_soundbar_cmd(_op)
