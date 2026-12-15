"""Unit tests for v0.4.0 features (playback, open_url, remote, SSDP, reauth, diagnostics)."""

from __future__ import annotations

import json
import types
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.media_player import MediaPlayerState
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.samsung_tizen_local.adapters.ip_control import IPControlAuthError
from custom_components.samsung_tizen_local.adapters.ws_remote import SamsungWSRemoteClient
from custom_components.samsung_tizen_local.adapters.youtube_lounge import (
    parse_lounge_bind,
    parse_youtube_url,
)
from custom_components.samsung_tizen_local.button import SCREEN_BUTTONS, SamsungScreenButton
from custom_components.samsung_tizen_local.config_flow import SamsungTizenLocalConfigFlow
from custom_components.samsung_tizen_local.const import (
    CONF_AGENT_TOKEN,
    CONF_IP_CONTROL_TOKEN,
    CONF_MAC,
    CONF_SOUNDBAR_TOKEN,
    CONF_WS_TOKEN,
    DOMAIN,
)
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.diagnostics import async_get_config_entry_diagnostics
from custom_components.samsung_tizen_local.media_player import SamsungTizenMediaPlayer
from custom_components.samsung_tizen_local.models import AppInfo, PowerState
from custom_components.samsung_tizen_local.profiles import get_profile
from custom_components.samsung_tizen_local.update import OnTvAgentUpdateEntity


def _make_coordinator(
    hass: HomeAssistant,
    *,
    agent_connected: bool = True,
) -> tuple[SamsungTizenCoordinator, AsyncMock, AsyncMock]:
    rest = AsyncMock()
    rest.async_get_device_info.return_value = {"device": {"PowerState": "on"}}
    ws = AsyncMock(spec=SamsungWSRemoteClient)
    agent = AsyncMock()
    agent.connected = agent_connected
    agent.async_launch_app = AsyncMock()
    agent.async_kill_app = AsyncMock(return_value=1)
    coord = SamsungTizenCoordinator(
        hass,
        host="192.0.2.50",
        name="Living Room TV",
        mac="AA:BB:CC:DD:EE:FF",
        profile=get_profile("tizen_5_2019"),
        rest_client=rest,
        ws_remote=ws,
        agent_client=agent,
    )
    coord.tv_state.power = PowerState.ON
    return coord, ws, agent


def test_parse_youtube_urls_and_lounge_bind() -> None:
    link1 = parse_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL123&t=1m30s")
    assert link1 is not None
    assert link1.video_id == "dQw4w9WgXcQ"
    assert link1.playlist_id == "PL123"
    assert link1.start_seconds == 90
    assert link1.to_tizentube_args() == "v=dQw4w9WgXcQ&list=PL123&t=90"

    link2 = parse_youtube_url("https://youtu.be/dQw4w9WgXcQ?t=45")
    assert link2 is not None
    assert link2.video_id == "dQw4w9WgXcQ"
    assert link2.start_seconds == 45

    link3 = parse_youtube_url("https://youtube.com/shorts/dQw4w9WgXcQ")
    assert link3 is not None
    assert link3.video_id == "dQw4w9WgXcQ"

    assert parse_youtube_url("https://example.com/watch?v=dQw4w9WgXcQ") is None
    assert parse_youtube_url("ftp://youtube.com/watch?v=dQw4w9WgXcQ") is None

    raw_bind = '32\n[[0,["c","SID_ABC","",8]],[1,["S","GSESS_XYZ"]]]\n'
    # exact length chunk test
    chunk = json.dumps([[0, ["c", "SID_ABC", "", 8]], [1, ["S", "GSESS_XYZ"]]])
    sid, gsession, aid = parse_lounge_bind(f"{len(chunk)}\n{chunk}\n")
    assert sid == "SID_ABC"
    assert gsession == "GSESS_XYZ"
    assert aid == 1
    assert raw_bind


@pytest.mark.asyncio
async def test_playback_state_agent_version_and_update_entity() -> None:
    hass = HomeAssistant()
    coord, _, _ = _make_coordinator(hass)
    entry = ConfigEntry(entry_id="tv1", data={CONF_HOST: "192.0.2.50"})
    mp = SamsungTizenMediaPlayer(coord, entry)
    upd = OnTvAgentUpdateEntity(coord, entry, "0.4.0")

    assert mp.state == MediaPlayerState.ON
    assert upd.available is False

    coord._handle_agent_event(
        {
            "type": "state_snapshot",
            "version": "0.3.0",
            "power": "on",
            "foreground_app": {"id": "xvvl3S1TT1.TizenTubeStandalone", "name": "TizenTube"},
            "running_apps": [{"id": "xvvl3S1TT1.TizenTubeStandalone", "name": "TizenTube"}],
            "playback": {"state": "playing", "line": "sdp_dv", "rate": 52},
        }
    )
    assert mp.state == MediaPlayerState.PLAYING
    assert mp.extra_state_attributes["playback_line"] == "sdp_dv"
    assert mp.extra_state_attributes["playback_rate"] == 52
    assert mp.extra_state_attributes["agent_version"] == "0.3.0"
    assert coord.tv_state.last_youtube_app_id == "xvvl3S1TT1.TizenTubeStandalone"
    assert upd.available is True
    assert upd.installed_version == "0.3.0"
    assert upd.latest_version == "0.4.0"

    coord._handle_agent_event(
        {
            "type": "playback_changed",
            "playback": {"state": "paused", "line": "sdp_dv", "rate": 24},
        }
    )
    assert mp.state == MediaPlayerState.PAUSED

    coord._handle_agent_event({"type": "power_changed", "power": "standby"})
    assert mp.state == MediaPlayerState.OFF
    assert coord.tv_state.playback_state is None


@pytest.mark.asyncio
async def test_open_url_smart_youtube_routing_tizentube_official_and_browser() -> None:
    hass = HomeAssistant()
    coord, ws, agent = _make_coordinator(hass)
    coord.tv_state.installed_apps = [
        AppInfo(app_id="xvvl3S1TT1.TizenTubeStandalone", name="TizenTube"),
        AppInfo(app_id="111299001912", name="YouTube"),
    ]
    coord.tv_state.running_apps = [
        AppInfo(app_id="xvvl3S1TT1.TizenTubeStandalone", name="TizenTube")
    ]

    # 1. Auto prefers installed TizenTube when agent is connected (and kills running instance first)
    await coord.async_open_url("https://youtu.be/dQw4w9WgXcQ?t=30")
    agent.async_kill_app.assert_awaited_once_with("xvvl3S1TT1.TizenTubeStandalone")
    agent.async_launch_app.assert_awaited_once()
    call_args = agent.async_launch_app.await_args
    assert call_args.args[0] == "xvvl3S1TT1.TizenTubeStandalone"
    ac_data = call_args.kwargs["app_control_data"]
    assert ac_data[0]["key"] == "module"
    decoded = json.loads(ac_data[0]["value"][0])
    assert decoded["args"] == "v=dQw4w9WgXcQ&t=30"

    # 2. Switching foreground to Official YouTube updates last_youtube_app_id -> auto uses official
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": {"id": "111299001912", "name": "YouTube"},
            "running_apps": [{"id": "111299001912", "name": "YouTube"}],
        }
    )
    with patch(
        "custom_components.samsung_tizen_local.coordinator.async_play_youtube_official",
        new_callable=AsyncMock,
    ) as mock_lounge:
        await coord.async_open_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        mock_lounge.assert_awaited_once()
        assert mock_lounge.await_args.args[2].video_id == "dQw4w9WgXcQ"

    # 3. Explicit browser mode or non-YouTube URL launches org.tizen.browser
    await coord.async_open_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ", app="browser")
    await coord.async_open_url("https://www.home-assistant.io")
    assert ws.async_open_browser_url.await_count == 2

    # 4. Invalid scheme rejected
    with pytest.raises(HomeAssistantError):
        await coord.async_open_url("javascript:alert(1)")


@pytest.mark.asyncio
async def test_ws_remote_advanced_methods_and_screen_buttons() -> None:
    hass = HomeAssistant()
    coord, ws, _ = _make_coordinator(hass)
    entry = ConfigEntry(entry_id="tv1", data={CONF_HOST: "192.0.2.50"})

    await coord.async_send_text("Hello TV", done=True)
    ws.async_send_text.assert_awaited_once_with("Hello TV", done=True)

    await coord.async_send_keys(["KEY_HOME", "KEY_ENTER"], repeats=2, delay=0.2, hold=0.0)
    ws.async_send_keys.assert_awaited_once_with(
        ["KEY_HOME", "KEY_ENTER"], repeats=2, delay=0.2, hold=0.0
    )

    await coord.async_hold_key("KEY_POWER", duration=2.0)
    ws.async_hold_key.assert_awaited_once_with("KEY_POWER", duration=2.0)

    await coord.async_pointer(dx=50, dy=-20, click="left", scroll="down", steps=3)
    ws.async_move_pointer.assert_awaited_once_with(50, -20)
    ws.async_click_pointer.assert_awaited_once_with("left")
    ws.async_scroll_pointer.assert_awaited_once_with("down", steps=3)

    key, code = SCREEN_BUTTONS[0]
    btn = SamsungScreenButton(coord, entry, key, code)
    assert btn.available is True
    await btn.async_press()
    ws.async_send_key.assert_awaited_once_with(code)


@pytest.mark.asyncio
async def test_diagnostics_redacts_secrets_and_includes_contact_log() -> None:
    hass = HomeAssistant()
    coord, _, _ = _make_coordinator(hass)
    coord._record_contact("agent_ws", "connected")
    entry = ConfigEntry(
        entry_id="tv_diag",
        title="Living Room TV",
        data={
            CONF_HOST: "192.0.2.50",
            CONF_MAC: "AA:BB:CC:DD:EE:FF",
            CONF_IP_CONTROL_TOKEN: "secret-ip-token",
            CONF_WS_TOKEN: "secret-ws-token",
            CONF_AGENT_TOKEN: "secret-agent-token",
            CONF_SOUNDBAR_TOKEN: "secret-sb-token",
        },
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coord

    diag = await async_get_config_entry_diagnostics(hass, entry)
    dumped = json.dumps(diag)
    for secret in (
        "secret-ip-token",
        "secret-ws-token",
        "secret-agent-token",
        "secret-sb-token",
        "192.0.2.50",
        "AA:BB:CC:DD:EE:FF",
    ):
        assert secret not in dumped
    assert diag["entry"]["data"][CONF_AGENT_TOKEN] == "**REDACTED**"
    assert len(diag["contact_log"]) == 1


@pytest.mark.asyncio
async def test_ssdp_discovery_and_reauth_config_flow() -> None:
    flow = SamsungTizenLocalConfigFlow()
    flow.hass = HomeAssistant()  # type: ignore[assignment]
    flow.context = {}
    flow.async_set_unique_id = AsyncMock()  # type: ignore[method-assign]
    flow._abort_if_unique_id_configured = lambda **kwargs: None  # type: ignore[method-assign]
    flow.async_show_form = lambda **kwargs: {"type": "form", **kwargs}  # type: ignore[method-assign]
    flow.async_abort = lambda **kwargs: {"type": "abort", **kwargs}  # type: ignore[method-assign]

    disc = types.SimpleNamespace(ssdp_location="http://192.0.2.77:7678/nservice/")
    with patch(
        "custom_components.samsung_tizen_local.config_flow.SamsungRestInfoClient.async_get_device_info",
        new_callable=AsyncMock,
        return_value={
            "device": {
                "duid": "uuid:samsung-tv-1",
                "name": "Living Room TV",
                "model": "19_MUSEM_QTV",
                "modelName": "GQ55Q70R",
                "wifiMac": "AA:BB:CC:DD:EE:FF",
            }
        },
    ):
        res = await flow.async_step_ssdp(disc)
    assert res["type"] == "form"
    assert res["step_id"] == "ssdp_confirm"
    assert flow._data[CONF_HOST] == "192.0.2.77"
    assert flow.context["title_placeholders"] == {"name": "Living Room TV"}

    # Reauth updates IP Control & WS tokens and aborts with reauth_successful
    entry = ConfigEntry(
        entry_id="reauth1",
        data={
            CONF_HOST: "192.0.2.77",
            CONF_NAME: "Living Room TV",
            CONF_IP_CONTROL_TOKEN: "old-ip",
            CONF_WS_TOKEN: "old-ws",
        },
    )
    flow._reauth_entry = entry
    flow.async_update_reload_and_abort = (  # type: ignore[method-assign]
        lambda e, **kwargs: {"type": "abort", "entry": e, **kwargs}
    )
    with (
        patch(
            "custom_components.samsung_tizen_local.config_flow.SamsungIPControlClient.async_pair",
            new_callable=AsyncMock,
            return_value="new-ip-token",
        ),
        patch(
            "custom_components.samsung_tizen_local.config_flow.SamsungWSRemoteClient.async_pair",
            new_callable=AsyncMock,
            return_value="new-ws-token",
        ),
    ):
        res2 = await flow.async_step_reauth_confirm(
            {"re_pair_ip_control": True, "re_pair_ws": True}
        )
    assert res2["type"] == "abort"
    assert res2["reason"] == "reauth_successful"
    assert res2["data"][CONF_IP_CONTROL_TOKEN] == "new-ip-token"
    assert res2["data"][CONF_WS_TOKEN] == "new-ws-token"


@pytest.mark.asyncio
async def test_ip_control_auth_error_triggers_reauth_once() -> None:
    hass = HomeAssistant()
    reauth_calls: list[HomeAssistant] = []
    entry = ConfigEntry(entry_id="tv_reauth", data={CONF_HOST: "192.0.2.50"})
    entry.async_start_reauth = lambda h: reauth_calls.append(h)  # type: ignore[attr-defined]
    ip_mock = AsyncMock()
    ip_mock.async_get_tv_states.side_effect = IPControlAuthError("Token revoked")
    rest = AsyncMock()
    rest.async_get_device_info.return_value = {"device": {"PowerState": "on"}}
    coord = SamsungTizenCoordinator(
        hass,
        config_entry=entry,
        host="192.0.2.50",
        name="Living Room TV",
        mac="AA:BB:CC:DD:EE:FF",
        profile=get_profile("tizen_5_2019"),
        rest_client=rest,
        ip_control=ip_mock,
    )
    await coord._async_update_data()
    await coord._async_update_data()
    assert len(reauth_calls) == 1
    assert coord.tv_state.ip_control_connected is False
