"""Pytest configuration and lightweight Home Assistant stubs for local testing."""

from __future__ import annotations

import re
import sys
import types
from enum import IntFlag, StrEnum
from pathlib import Path
from typing import Any

HA_ROOT = Path(__file__).resolve().parents[2]
if str(HA_ROOT) not in sys.path:
    sys.path.insert(0, str(HA_ROOT))


def _install_homeassistant_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    sys.modules["homeassistant"] = ha

    # const
    const_mod = types.ModuleType("homeassistant.const")
    const_mod.ATTR_ENTITY_ID = "entity_id"
    const_mod.CONF_HOST = "host"
    const_mod.CONF_NAME = "name"

    class EntityCategory(StrEnum):
        CONFIG = "config"
        DIAGNOSTIC = "diagnostic"

    const_mod.EntityCategory = EntityCategory
    sys.modules["homeassistant.const"] = const_mod

    # core
    core_mod = types.ModuleType("homeassistant.core")

    class HomeAssistant:
        def __init__(self) -> None:
            self.data: dict[str, Any] = {}
            self.config = types.SimpleNamespace(
                path=lambda *parts: str(Path("/tmp/ha_test_config", *parts))
            )
            self.http = types.SimpleNamespace(
                _static_paths=[],
                _views=[],
                async_register_static_paths=self._async_register_static_paths,
                register_view=lambda view: self.http._views.append(view),
            )
            self.services = types.SimpleNamespace(
                _registered={},
                has_service=lambda d, s: (d, s) in self.services._registered,
                async_register=lambda d, s, h, schema=None, supports_response=None: (
                    self.services._registered.__setitem__((d, s), h)
                ),
            )

        async def _async_register_static_paths(self, configs: list[Any]) -> None:
            self.http._static_paths.extend(configs)

        def async_create_task(self, coro: Any) -> Any:
            import asyncio

            return asyncio.create_task(coro)

        async def async_add_executor_job(self, func: Any, *args: Any) -> Any:
            return func(*args)

    class ServiceCall:
        def __init__(self, data: dict[str, Any]) -> None:
            self.data = data

    class SupportsResponse(StrEnum):
        NONE = "none"
        OPTIONAL = "optional"
        ONLY = "only"

    core_mod.HomeAssistant = HomeAssistant
    core_mod.ServiceCall = ServiceCall
    core_mod.SupportsResponse = SupportsResponse
    core_mod.callback = lambda func: func
    sys.modules["homeassistant.core"] = core_mod

    # util
    util_mod = types.ModuleType("homeassistant.util")

    def _slugify(text: str | None) -> str:
        if not text:
            return ""
        cleaned = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
        return cleaned

    util_mod.slugify = _slugify
    sys.modules["homeassistant.util"] = util_mod

    # exceptions
    exc_mod = types.ModuleType("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        pass

    exc_mod.HomeAssistantError = HomeAssistantError
    sys.modules["homeassistant.exceptions"] = exc_mod

    # config_entries
    ce_mod = types.ModuleType("homeassistant.config_entries")

    class ConfigEntry:
        def __init__(
            self,
            *,
            entry_id: str = "test_entry",
            title: str = "Living Room TV",
            data: dict[str, Any] | None = None,
            options: dict[str, Any] | None = None,
        ) -> None:
            self.entry_id = entry_id
            self.title = title
            self.data = data or {}
            self.options = options or {}

        def async_on_unload(self, func: Any) -> None:
            pass

        def add_update_listener(self, func: Any) -> Any:
            return func

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs: Any) -> None:
            pass

    ce_mod.ConfigEntry = ConfigEntry
    ce_mod.ConfigFlow = ConfigFlow
    sys.modules["homeassistant.config_entries"] = ce_mod

    # data_entry_flow
    def_mod = types.ModuleType("homeassistant.data_entry_flow")
    def_mod.FlowResult = dict
    sys.modules["homeassistant.data_entry_flow"] = def_mod

    # helpers
    helpers_mod = types.ModuleType("homeassistant.helpers")
    sys.modules["homeassistant.helpers"] = helpers_mod

    aiohttp_mod = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aiohttp_mod.async_get_clientsession = lambda hass: None
    sys.modules["homeassistant.helpers.aiohttp_client"] = aiohttp_mod

    selector_mod = types.ModuleType("homeassistant.helpers.selector")

    class TextSelectorType(StrEnum):
        TEXT = "text"
        PASSWORD = "password"

    class TextSelectorConfig(dict):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)

    class TextSelector:
        def __init__(self, config: TextSelectorConfig | None = None) -> None:
            self.config = config or TextSelectorConfig()

    selector_mod.TextSelectorType = TextSelectorType
    selector_mod.TextSelectorConfig = TextSelectorConfig
    selector_mod.TextSelector = TextSelector
    sys.modules["homeassistant.helpers.selector"] = selector_mod

    cv_mod = types.ModuleType("homeassistant.helpers.config_validation")
    cv_mod.string = str
    cv_mod.boolean = bool
    cv_mod.entity_ids = lambda val: [val] if isinstance(val, str) else list(val)
    cv_mod.ensure_list = lambda val: [val] if isinstance(val, str) else list(val)
    sys.modules["homeassistant.helpers.config_validation"] = cv_mod

    er_mod = types.ModuleType("homeassistant.helpers.entity_registry")
    er_mod.async_get = lambda hass: types.SimpleNamespace(
        async_get=lambda _eid: None,
        async_get_entity_id=lambda _domain, _platform, _uid: None,
    )
    helpers_mod.entity_registry = er_mod
    sys.modules["homeassistant.helpers.entity_registry"] = er_mod

    dr_mod = types.ModuleType("homeassistant.helpers.device_registry")

    class DeviceInfo(dict):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)

    dr_mod.DeviceInfo = DeviceInfo
    sys.modules["homeassistant.helpers.device_registry"] = dr_mod

    ep_mod = types.ModuleType("homeassistant.helpers.entity_platform")
    ep_mod.AddEntitiesCallback = Any
    sys.modules["homeassistant.helpers.entity_platform"] = ep_mod

    net_mod = types.ModuleType("homeassistant.helpers.network")

    class NoURLAvailableError(Exception):
        pass

    net_mod.NoURLAvailableError = NoURLAvailableError
    net_mod.get_url = lambda hass, **kwargs: "http://192.0.2.50:8123"
    helpers_mod.network = net_mod
    sys.modules["homeassistant.helpers.network"] = net_mod

    uc_mod = types.ModuleType("homeassistant.helpers.update_coordinator")

    class DataUpdateCoordinator:
        def __init__(
            self, hass: Any, logger: Any, *, name: str, update_interval: Any = None
        ) -> None:
            self.hass = hass
            self.logger = logger
            self.name = name
            self.update_interval = update_interval
            self.data: Any = None

        @classmethod
        def __class_getitem__(cls, item: Any) -> type[DataUpdateCoordinator]:
            return cls

        def async_set_updated_data(self, data: Any) -> None:
            self.data = data

        async def async_request_refresh(self) -> None:
            self.data = await self._async_update_data()

        async def async_config_entry_first_refresh(self) -> None:
            await self.async_request_refresh()

    class CoordinatorEntity:
        def __init__(self, coordinator: Any) -> None:
            self.coordinator = coordinator

        @classmethod
        def __class_getitem__(cls, item: Any) -> type[CoordinatorEntity]:
            return cls

    uc_mod.DataUpdateCoordinator = DataUpdateCoordinator
    uc_mod.CoordinatorEntity = CoordinatorEntity
    sys.modules["homeassistant.helpers.update_coordinator"] = uc_mod

    # components
    comp_mod = types.ModuleType("homeassistant.components")
    sys.modules["homeassistant.components"] = comp_mod

    mp_mod = types.ModuleType("homeassistant.components.media_player")

    class MediaPlayerDeviceClass(StrEnum):
        TV = "tv"
        SPEAKER = "speaker"

    class MediaPlayerState(StrEnum):
        ON = "on"
        OFF = "off"
        PLAYING = "playing"
        PAUSED = "paused"

    class MediaPlayerEntityFeature(IntFlag):
        PAUSE = 1
        PLAY = 2
        STOP = 4
        NEXT_TRACK = 8
        PREVIOUS_TRACK = 16
        VOLUME_SET = 32
        VOLUME_STEP = 64
        VOLUME_MUTE = 128
        TURN_ON = 256
        TURN_OFF = 512
        SELECT_SOURCE = 1024
        SELECT_SOUND_MODE = 2048
        PLAY_MEDIA = 4096
        BROWSE_MEDIA = 8192

    class MediaType(StrEnum):
        APP = "app"
        MUSIC = "music"
        VIDEO = "video"
        IMAGE = "image"

    class BrowseMedia:
        def __init__(self, **kwargs: Any) -> None:
            self.__dict__.update(kwargs)

    class MediaPlayerEntity:
        pass

    mp_mod.ATTR_MEDIA_ANNOUNCE = "announce"
    mp_mod.ATTR_MEDIA_EXTRA = "extra"
    mp_mod.BrowseMedia = BrowseMedia
    mp_mod.MediaPlayerDeviceClass = MediaPlayerDeviceClass
    mp_mod.MediaPlayerState = MediaPlayerState
    mp_mod.MediaPlayerEntityFeature = MediaPlayerEntityFeature
    mp_mod.MediaPlayerEntity = MediaPlayerEntity
    mp_mod.MediaType = MediaType
    mp_mod.async_process_play_media_url = lambda hass, url: url
    sys.modules["homeassistant.components.media_player"] = mp_mod

    ms_mod = types.ModuleType("homeassistant.components.media_source")
    ms_mod.is_media_source_id = lambda value: (
        isinstance(value, str) and value.startswith("media-source://")
    )

    async def _default_resolve_media(hass: Any, media_id: str, target_id: str | None = None) -> Any:
        return types.SimpleNamespace(url=media_id, mime_type="audio/mpeg")

    async def _default_browse_media(hass: Any, media_content_id: str | None = None) -> BrowseMedia:
        return BrowseMedia(title="Media", media_content_id=media_content_id)

    ms_mod.async_resolve_media = _default_resolve_media
    ms_mod.async_browse_media = _default_browse_media
    comp_mod.media_source = ms_mod
    sys.modules["homeassistant.components.media_source"] = ms_mod

    rem_mod = types.ModuleType("homeassistant.components.remote")

    class RemoteEntity:
        pass

    rem_mod.RemoteEntity = RemoteEntity
    sys.modules["homeassistant.components.remote"] = rem_mod

    bs_mod = types.ModuleType("homeassistant.components.binary_sensor")

    class BinarySensorDeviceClass(StrEnum):
        CONNECTIVITY = "connectivity"

    class BinarySensorEntity:
        pass

    bs_mod.BinarySensorDeviceClass = BinarySensorDeviceClass
    bs_mod.BinarySensorEntity = BinarySensorEntity
    sys.modules["homeassistant.components.binary_sensor"] = bs_mod

    sens_mod = types.ModuleType("homeassistant.components.sensor")

    class SensorEntity:
        pass

    sens_mod.SensorEntity = SensorEntity
    sys.modules["homeassistant.components.sensor"] = sens_mod

    sel_mod = types.ModuleType("homeassistant.components.select")

    class SelectEntity:
        pass

    sel_mod.SelectEntity = SelectEntity
    sys.modules["homeassistant.components.select"] = sel_mod

    sw_mod = types.ModuleType("homeassistant.components.switch")

    class SwitchEntity:
        pass

    sw_mod.SwitchEntity = SwitchEntity
    comp_mod.switch = sw_mod
    sys.modules["homeassistant.components.switch"] = sw_mod

    btn_mod = types.ModuleType("homeassistant.components.button")

    class ButtonEntity:
        pass

    btn_mod.ButtonEntity = ButtonEntity
    sys.modules["homeassistant.components.button"] = btn_mod

    notify_mod = types.ModuleType("homeassistant.components.notify")

    class NotifyEntityFeature(IntFlag):
        TITLE = 1

    class NotifyEntity:
        pass

    notify_mod.NotifyEntityFeature = NotifyEntityFeature
    notify_mod.NotifyEntity = NotifyEntity
    comp_mod.notify = notify_mod
    sys.modules["homeassistant.components.notify"] = notify_mod

    cam_mod = types.ModuleType("homeassistant.components.camera")

    async def _default_get_image(hass: Any, entity_id: str, timeout: int = 10) -> Any:
        return types.SimpleNamespace(content=b"\xff\xd8\xff\xd9", content_type="image/jpeg")

    async def _default_get_mjpeg(hass: Any, request: Any, entity_id: str) -> Any:
        return None

    cam_mod.async_get_image = _default_get_image
    cam_mod.async_get_mjpeg_stream = _default_get_mjpeg
    comp_mod.camera = cam_mod
    sys.modules["homeassistant.components.camera"] = cam_mod

    upd_mod = types.ModuleType("homeassistant.components.update")

    class UpdateEntity:
        @property
        def latest_version(self) -> str | None:
            return getattr(self, "_attr_latest_version", None)

    upd_mod.UpdateEntity = UpdateEntity
    sys.modules["homeassistant.components.update"] = upd_mod

    diag_mod = types.ModuleType("homeassistant.components.diagnostics")

    def _redact(data: Any, to_redact: set[str]) -> Any:
        if isinstance(data, dict):
            return {
                k: ("**REDACTED**" if k in to_redact else _redact(v, to_redact))
                for k, v in data.items()
            }
        if isinstance(data, list):
            return [_redact(v, to_redact) for v in data]
        return data

    diag_mod.async_redact_data = _redact
    sys.modules["homeassistant.components.diagnostics"] = diag_mod

    frontend_mod = types.ModuleType("homeassistant.components.frontend")

    def _add_extra_js_url(hass: Any, url: str) -> None:
        hass.data.setdefault("_extra_js_urls", []).append(url)

    frontend_mod.add_extra_js_url = _add_extra_js_url
    comp_mod.frontend = frontend_mod
    sys.modules["homeassistant.components.frontend"] = frontend_mod

    http_mod = types.ModuleType("homeassistant.components.http")

    class StaticPathConfig:
        def __init__(self, url_path: str, path: str, cache_headers: bool = True) -> None:
            self.url_path = url_path
            self.path = path
            self.cache_headers = cache_headers

    class HomeAssistantView:
        url: str = ""
        name: str = ""
        requires_auth: bool = True

    http_mod.StaticPathConfig = StaticPathConfig
    http_mod.HomeAssistantView = HomeAssistantView
    comp_mod.http = http_mod
    sys.modules["homeassistant.components.http"] = http_mod

    ws_mod = types.ModuleType("homeassistant.components.websocket_api")

    def _async_register_command(hass: Any, command: Any) -> None:
        hass.data.setdefault("_ws_commands", []).append(command)

    ws_mod.async_register_command = _async_register_command

    ws_conn_mod = types.ModuleType("homeassistant.components.websocket_api.connection")

    class ActiveConnection:
        def __init__(self) -> None:
            self.results: list[tuple[int, Any]] = []
            self.errors: list[tuple[int, str, str]] = []

        def send_result(self, msg_id: int, result: Any = None) -> None:
            self.results.append((msg_id, result))

        def send_error(self, msg_id: int, code: str, message: str) -> None:
            self.errors.append((msg_id, code, message))

    ws_conn_mod.ActiveConnection = ActiveConnection

    ws_dec_mod = types.ModuleType("homeassistant.components.websocket_api.decorators")

    def _websocket_command(schema: dict[Any, Any]) -> Any:
        def _decorator(func: Any) -> Any:
            func._ws_schema = schema
            return func

        return _decorator

    def _async_response(func: Any) -> Any:
        return func

    ws_dec_mod.websocket_command = _websocket_command
    ws_dec_mod.async_response = _async_response

    ws_mod.connection = ws_conn_mod
    ws_mod.decorators = ws_dec_mod
    comp_mod.websocket_api = ws_mod
    sys.modules["homeassistant.components.websocket_api"] = ws_mod
    sys.modules["homeassistant.components.websocket_api.connection"] = ws_conn_mod
    sys.modules["homeassistant.components.websocket_api.decorators"] = ws_dec_mod

    # voluptuous stub if missing
    if "voluptuous" not in sys.modules:
        vol_mod = types.ModuleType("voluptuous")

        class _Marker:
            def __init__(
                self,
                schema: Any,
                default: Any = ...,
                description: dict[str, Any] | None = None,
            ) -> None:
                self.schema = schema
                self.default = default
                self.description = description

            def __hash__(self) -> int:
                return hash((type(self), self.schema))

            def __eq__(self, other: object) -> bool:
                return isinstance(other, type(self)) and self.schema == other.schema

        class _Required(_Marker):
            pass

        class _Optional(_Marker):
            pass

        class _Schema:
            def __init__(self, schema: dict[Any, Any]) -> None:
                self.schema = schema

        vol_mod.UNDEFINED = ...
        vol_mod.Schema = _Schema
        vol_mod.Required = _Required
        vol_mod.Optional = _Optional
        vol_mod.All = lambda *args: args
        vol_mod.Coerce = lambda t: t
        vol_mod.Range = lambda **kwargs: kwargs
        vol_mod.In = lambda items: items
        sys.modules["voluptuous"] = vol_mod


_install_homeassistant_stubs()
