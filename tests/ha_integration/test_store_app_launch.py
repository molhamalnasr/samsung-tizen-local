"""Store apps listed by both the agent and the :8002 Store launch by their Store appId."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import HomeAssistant

from custom_components.samsung_tizen_local.adapters.ws_remote import WSRemoteError
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.models import AppInfo
from custom_components.samsung_tizen_local.profiles import TIZEN_5_2019


def _coordinator() -> tuple[SamsungTizenCoordinator, MagicMock, MagicMock]:
    ws_mock = MagicMock()
    ws_mock.token = "ws-token"
    ws_mock.async_launch_app = AsyncMock()
    agent_mock = MagicMock()
    agent_mock.connected = True
    agent_mock.async_launch_app = AsyncMock()
    rest_mock = MagicMock()
    rest_mock.async_kickstart_app = AsyncMock(return_value=True)
    coord = SamsungTizenCoordinator(
        HomeAssistant(),
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        rest_client=rest_mock,
        ip_control=MagicMock(),
        ws_remote=ws_mock,
        upnp_volume=MagicMock(),
        agent_client=agent_mock,
    )
    return coord, ws_mock, agent_mock


def _merge(coord: SamsungTizenCoordinator) -> list[AppInfo]:
    agent_apps = [
        AppInfo(app_id="DqEoaplKlw.bbchybrid", name="BBC iPlayer"),
        AppInfo(app_id="xvvl3S1TT1.TizenTubeStandalone", name="TizenTube"),
    ]
    store_apps = [
        {"appId": "3201601007670", "name": "BBC iPlayer", "app_type": 2},
        {"appId": "3201907018807", "name": "Netflix", "app_type": 2},
    ]
    return coord._merge_store_apps(agent_apps, store_apps)


@pytest.mark.asyncio
async def test_same_named_store_app_launches_by_store_id() -> None:
    coord, ws_mock, agent_mock = _coordinator()
    merged = _merge(coord)

    # The native agent entry's Store appId is remembered.
    assert coord._store_app_ids == {"DqEoaplKlw.bbchybrid": "3201601007670"}
    assert "3201907018807" in [a.app_id for a in merged]

    await coord.async_launch_app("DqEoaplKlw.bbchybrid")
    ws_mock.async_launch_app.assert_awaited_once_with("3201601007670")
    agent_mock.async_launch_app.assert_not_awaited()


@pytest.mark.asyncio
async def test_agent_only_app_still_launches_via_agent() -> None:
    coord, ws_mock, agent_mock = _coordinator()
    _merge(coord)

    await coord.async_launch_app("xvvl3S1TT1.TizenTubeStandalone")
    agent_mock.async_launch_app.assert_awaited_once_with("xvvl3S1TT1.TizenTubeStandalone")
    ws_mock.async_launch_app.assert_not_awaited()


@pytest.mark.asyncio
async def test_store_launch_failure_falls_back_to_agent() -> None:
    coord, ws_mock, agent_mock = _coordinator()
    _merge(coord)
    ws_mock.async_launch_app.side_effect = WSRemoteError("ws down")

    await coord.async_launch_app("DqEoaplKlw.bbchybrid")
    ws_mock.async_launch_app.assert_awaited_once_with("3201601007670")
    agent_mock.async_launch_app.assert_awaited_once_with("DqEoaplKlw.bbchybrid")


@pytest.mark.asyncio
async def test_select_source_by_name_uses_store_id() -> None:
    coord, ws_mock, agent_mock = _coordinator()
    coord.tv_state.installed_apps = _merge(coord)

    await coord.async_select_source("BBC iPlayer")
    ws_mock.async_launch_app.assert_awaited_once_with("3201601007670")
    agent_mock.async_launch_app.assert_not_awaited()


@pytest.mark.asyncio
async def test_builtin_and_native_apps_keep_agent_path() -> None:
    coord, ws_mock, agent_mock = _coordinator()
    agent_apps = [
        AppInfo(app_id="com.samsung.tv.cobalt-yt", name="YouTube"),
        AppInfo(app_id="com.samsung.tv.coba.internet", name="Internet"),
        AppInfo(app_id="AbCdEfGhIj.Example", name="Example"),
        AppInfo(app_id="KlMnOpQrSt.Player", name="Player"),
    ]
    store_apps = [
        {"appId": "111299001912", "name": "YouTube", "app_type": 2},
        {"appId": "org.tizen.browser", "name": "Internet", "app_type": 4},
        {"appId": "3201999999999", "name": "Example", "app_type": 4},
        {"appId": "org.tizen.browser", "name": "Player", "app_type": 2},
    ]
    coord.tv_state.installed_apps = coord._merge_store_apps(agent_apps, store_apps)
    assert coord._store_app_ids == {}

    await coord.async_select_source("YouTube")
    await coord.async_select_source("Internet")
    assert [c.args[0] for c in agent_mock.async_launch_app.await_args_list] == [
        "com.samsung.tv.cobalt-yt",
        "com.samsung.tv.coba.internet",
    ]
    ws_mock.async_launch_app.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("token", [None, ""])
async def test_unpaired_ws_skips_store_launch(token: str | None) -> None:
    coord, ws_mock, agent_mock = _coordinator()
    _merge(coord)
    ws_mock.token = token

    await coord.async_launch_app("DqEoaplKlw.bbchybrid")
    ws_mock.async_launch_app.assert_not_awaited()
    agent_mock.async_launch_app.assert_awaited_once_with("DqEoaplKlw.bbchybrid")


def test_store_map_is_rebuilt_and_ignores_hidden_apps() -> None:
    coord, _, _ = _coordinator()
    _merge(coord)
    assert coord._store_app_ids == {"DqEoaplKlw.bbchybrid": "3201601007670"}

    store_apps = [{"appId": "3201601007670", "name": "BBC iPlayer", "app_type": 2}]
    hidden = AppInfo(app_id="DqEoaplKlw.bbchybrid", name="BBC iPlayer", show=False)
    coord._merge_store_apps([hidden], store_apps)
    assert coord._store_app_ids == {}

    _merge(coord)
    coord._merge_store_apps([], store_apps)
    assert coord._store_app_ids == {}
