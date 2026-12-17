"""Tests for optional com.samsung.tv.mobilebff adapter, custom HDMI names, and Quick Settings."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from custom_components.samsung_tizen_local.adapters.mobilebff import (
    MOBILEBFF_EVENT,
    MobileBFFAuthError,
    MobileBFFError,
    MobileBFFUnsupportedError,
    SamsungMobileBFFClient,
    merge_settings,
    parse_sources,
    parse_tiles,
)
from custom_components.samsung_tizen_local.const import DOMAIN
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.media_player import SamsungTizenMediaPlayer
from custom_components.samsung_tizen_local.models import (
    AppInfo,
    MobileBFFSetting,
    MobileBFFSource,
    PowerState,
)
from custom_components.samsung_tizen_local.profiles import get_profile
from custom_components.samsung_tizen_local.sensor import async_setup_entry as sensor_setup_entry


class _FakeWS:
    def __init__(self, responses: list[dict[str, Any]] | None = None) -> None:
        self._responses = list(responses or [])
        self.sent: list[dict[str, Any]] = []
        self.closed = False

    async def send_json(self, payload: dict[str, Any]) -> None:
        self.sent.append(payload)
        # Auto-stamp seqId onto queued mobilebff replies when marker "__SEQ__" is used
        raw = payload.get("params", {}).get("data")
        if isinstance(raw, str):
            req = json.loads(raw)
            seq_id = req.get("seqId")
            for msg in self._responses:
                if msg.get("event") == MOBILEBFF_EVENT and isinstance(msg.get("data"), dict):
                    if msg["data"].get("seqId") == "__SEQ__" and msg["data"].get("_for") == req.get(
                        "id"
                    ):
                        msg["data"]["seqId"] = seq_id

    async def receive(self) -> Any:
        if not self._responses:
            return aiohttp.WSMessage(aiohttp.WSMsgType.CLOSED, None, None)
        nxt = self._responses.pop(0)
        if nxt.get("_type") == "timeout":
            raise TimeoutError
        payload = dict(nxt)
        if isinstance(payload.get("data"), dict) and payload.get("event") == MOBILEBFF_EVENT:
            body = {k: v for k, v in payload["data"].items() if not k.startswith("_")}
            payload["data"] = json.dumps(body)
        return aiohttp.WSMessage(aiohttp.WSMsgType.TEXT, json.dumps(payload), None)

    async def close(self) -> None:
        self.closed = True


class _FakeSession:
    def __init__(self, ws: _FakeWS | Exception) -> None:
        self._ws = ws
        self.urls: list[str] = []

    async def ws_connect(self, url: str, **_kwargs: Any) -> _FakeWS:
        self.urls.append(url)
        if isinstance(self._ws, Exception):
            raise self._ws
        return self._ws


def test_parse_sources_and_tiles_filters_private_and_merges_placeholders() -> None:
    sources = parse_sources(
        [
            {
                "sourceId": "s/source.layer.tv@TV",
                "title": "TV",
                "currentSource": "false",
                "powerState": "1",
            },
            {
                "sourceId": "s/source.layer.hdmi@HDMI1",
                "title": "PlayStation 5",
                "currentSource": "true",
                "powerState": "1",
            },
            {"sourceId": "invalid", "title": "SkipMe"},
        ]
    )
    assert len(sources) == 2
    assert sources[1] == MobileBFFSource(
        source_id="s/source.layer.hdmi@HDMI1",
        name="PlayStation 5",
        current=True,
        powered=True,
        port_key="HDMI1",
    )

    tiles = parse_tiles(
        [
            {
                "id": "s/setting.layer.network",
                "current_element_index": "0",
                "elements": [{"id": "s/setting.layer.network", "subTitle": "MyHomeWiFi"}],
            },
            {
                "id": "s/setting.layer.bt_devices",
                "current_element_index": "0",
                "elements": [{"id": "s/setting.layer.bt_devices", "subTitle": "AirPods"}],
            },
            {
                "id": "s/setting.layer.gamemode",
                "current_element_index": "1",
                "elements": [
                    {"id": "s/setting.layer.gamemode@Off", "subTitle": "Off", "dim": "false"},
                    {"id": "s/setting.layer.gamemode@On", "subTitle": "On", "dim": "false"},
                ],
            },
            {
                "id": "s/setting.layer.energysavingsolution",
                "current_element_index": "1",
                "elements": [
                    {"id": "s/setting.layer.energysavingsolution", "icon": "177_energy_off.json"},
                    {"id": "s/setting.layer.energysavingsolution", "icon": "176_energy_on.json"},
                ],
            },
            {
                "id": "s/setting.layer.sleeptimer",
                "current_element_index": "0",
                "elements": [
                    {"id": "s/setting.layer.sleeptimer@TimerOff", "subTitle": "Off", "dim": "false"}
                ],
            },
        ]
    )
    assert "network" not in tiles
    assert "bt_devices" not in tiles
    assert tiles["gamemode"].value == "On"
    assert tiles["gamemode"].choices == ("Off", "On")
    assert tiles["energysavingsolution"].value == "on"
    assert tiles["sleeptimer"].value == "TimerOff"

    # A dimmed single-option placeholder must never overwrite a real value
    placeholder = {
        "gamemode": MobileBFFSetting(
            key="gamemode",
            value="Off",
            label="Off",
            choices=("Off",),
            dimmed=True,
            placeholder=True,
        )
    }
    merge_settings(tiles, placeholder)
    assert tiles["gamemode"].value == "On"


@pytest.mark.asyncio
async def test_mobilebff_client_probe_and_read_and_token_redaction() -> None:
    secret_token = "SUPER_SECRET_WS_TOKEN_987654"
    ws = _FakeWS(
        [
            {"event": "ms.channel.connect", "data": {"token": "NEW_TOKEN_111"}},
            {"event": "ms.channel.ready"},
            {
                "event": MOBILEBFF_EVENT,
                "data": {
                    "_for": "get.extsources",
                    "seqId": "__SEQ__",
                    "statusCode": "100",
                    "response": [
                        {
                            "sourceId": "s/source.layer.hdmi@HDMI1",
                            "title": "PlayStation 5",
                            "currentSource": "true",
                            "powerState": "1",
                        }
                    ],
                },
            },
            {
                "event": MOBILEBFF_EVENT,
                "data": {
                    "_for": "get.settings.data",
                    "seqId": "__SEQ__",
                    "statusCode": "100",
                    "response": [
                        {
                            "id": "s/setting.layer.gamemode",
                            "current_element_index": "1",
                            "elements": [
                                {"id": "s/setting.layer.gamemode@Off", "subTitle": "Off"},
                                {"id": "s/setting.layer.gamemode@On", "subTitle": "On"},
                            ],
                        }
                    ],
                },
            },
            {
                "event": MOBILEBFF_EVENT,
                "data": {
                    "id": "event.setting.update",
                    "response": {
                        "updateElement": [
                            {
                                "id": "s/setting.layer.sleeptimer",
                                "current_element_index": "0",
                                "elements": [
                                    {
                                        "id": "s/setting.layer.sleeptimer@Timer30",
                                        "subTitle": "30 min",
                                    }
                                ],
                            }
                        ]
                    },
                },
            },
        ]
    )
    rotated: list[str] = []
    client = SamsungMobileBFFClient(
        "192.0.2.50",
        token=secret_token,
        session=_FakeSession(ws),  # type: ignore[arg-type]
        on_token=rotated.append,
    )
    sources, settings = await client.async_probe_and_read(
        timeout=2.0, collect_quiet=0.05, collect_limit=0.2
    )
    assert rotated == ["NEW_TOKEN_111"]
    assert len(sources) == 1
    assert sources[0].name == "PlayStation 5"
    assert settings["gamemode"].value == "On"
    assert settings["sleeptimer"].value == "Timer30"

    # Connection error must NEVER leak token or WebSocket URL
    err_client = SamsungMobileBFFClient(
        "192.0.2.50",
        token=secret_token,
        session=_FakeSession(aiohttp.ClientError(f"handshake failed wss://?token={secret_token}")),  # type: ignore[arg-type]
    )
    with pytest.raises(MobileBFFError) as exc_info:
        await err_client.async_read_sources(timeout=1.0)
    assert secret_token not in str(exc_info.value)
    assert exc_info.value.__cause__ is None

    # Unauthorized event raises MobileBFFAuthError without leaking token
    unauth_ws = _FakeWS([{"event": "ms.channel.unauthorized"}])
    unauth_client = SamsungMobileBFFClient(
        "192.0.2.50",
        token=secret_token,
        session=_FakeSession(unauth_ws),  # type: ignore[arg-type]
    )
    with pytest.raises(MobileBFFAuthError) as auth_exc:
        await unauth_client.async_read_sources(timeout=1.0)
    assert secret_token not in str(auth_exc.value)


@pytest.mark.asyncio
async def test_coordinator_mobilebff_custom_hdmi_sensors_and_unsupported_disable() -> None:
    hass = HomeAssistant()
    entry = ConfigEntry(entry_id="bff_1", title="Neo QLED")

    # 1. Unsupported TV (e.g. 2019 Tizen 5.0 Q70R): probes once, marks False, creates 0 BFF sensors
    unsupported_bff = SamsungMobileBFFClient("192.0.2.10", token="tok_old")
    unsupported_bff.async_probe_and_read = AsyncMock(  # type: ignore[method-assign]
        side_effect=MobileBFFUnsupportedError("no host")
    )
    coord_old = SamsungTizenCoordinator(
        hass,
        host="192.0.2.10",
        name="Q70R",
        mac="AA:BB:CC:DD:EE:FF",
        profile=get_profile("tizen_5_2019"),
        mobilebff=unsupported_bff,
    )
    coord_old.tv_state.power = PowerState.ON
    await coord_old._poll_mobilebff()
    assert coord_old.capabilities.mobilebff_available is False
    # Subsequent polls do not touch mobilebff again
    coord_old._last_mobilebff_ts = 0.0
    await coord_old._poll_mobilebff()
    assert unsupported_bff.async_probe_and_read.await_count == 1

    hass.data[DOMAIN] = {entry.entry_id: coord_old}
    added_old: list[Any] = []
    await sensor_setup_entry(hass, entry, added_old.extend)
    assert not any(
        getattr(ent, "_attr_translation_key", None)
        in ("game_mode", "tv_sleep_timer", "energy_saving")
        for ent in added_old
    )

    # 2. Supported TV (2022-2026 Tizen 6.5-9.0): custom HDMI names + launch_source + 3 sensors
    bff = SamsungMobileBFFClient("192.0.2.20", token="tok_new")
    bff.async_probe_and_read = AsyncMock(  # type: ignore[method-assign]
        return_value=(
            [
                MobileBFFSource("s/source.layer.tv@TV", "TV", current=False, port_key="TV"),
                MobileBFFSource(
                    "s/source.layer.hdmi@HDMI1", "PlayStation 5", current=True, port_key="HDMI1"
                ),
                MobileBFFSource(
                    "s/source.layer.hdmi@HDMI2", "Apple TV 4K", current=False, port_key="HDMI2"
                ),
            ],
            {
                "gamemode": MobileBFFSetting("gamemode", "On", "On", ("Off", "On")),
                "sleeptimer": MobileBFFSetting("sleeptimer", "TimerOff", "Off", ("TimerOff",)),
                "energysavingsolution": MobileBFFSetting(
                    "energysavingsolution", "off", "Off", ("off", "on")
                ),
            },
        )
    )
    bff.async_launch_source = AsyncMock()  # type: ignore[method-assign]

    coord_new = SamsungTizenCoordinator(
        hass,
        host="192.0.2.20",
        name="Neo QLED",
        mac="AA:BB:CC:DD:EE:01",
        profile=get_profile("tizen_6plus_2020plus"),
        mobilebff=bff,
    )
    coord_new.tv_state.power = PowerState.ON
    coord_new.tv_state.installed_apps = [AppInfo(app_id="11101200001", name="Netflix")]

    # Simulate TV starting OFF (mobilebff_available=None) -> register sensors -> then TV turns ON
    entry2 = ConfigEntry(entry_id="bff_2", title="Neo QLED")
    hass.data[DOMAIN][entry2.entry_id] = coord_new
    added_new: list[Any] = []
    await sensor_setup_entry(hass, entry2, added_new.extend)
    assert len(added_new) == 3  # Foreground, ActiveInput, TVProfile initially

    await coord_new._poll_mobilebff()
    assert coord_new.capabilities.mobilebff_available is True
    # Dynamic callback added the 3 Quick Settings sensors automatically
    assert len(added_new) == 6
    by_key = {getattr(ent, "_attr_translation_key", None): ent for ent in added_new}
    assert by_key["game_mode"].native_value == "On"
    assert by_key["tv_sleep_timer"].native_value == "TimerOff"
    assert by_key["energy_saving"].native_value == "off"

    mp = SamsungTizenMediaPlayer(coord_new, entry2)
    assert mp.source == "PlayStation 5"
    assert mp.source_list == ["TV", "PlayStation 5", "Apple TV 4K", "Netflix"]

    # Selecting custom HDMI name routes to mobilebff launch.extsource
    await mp.async_select_source("Apple TV 4K")
    bff.async_launch_source.assert_awaited_once_with("s/source.layer.hdmi@HDMI2")
    assert mp.source == "Apple TV 4K"
