"""Apps whose listed id opens nothing are launched by the id the TV really uses."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import HomeAssistant

from custom_components.samsung_tizen_local.adapters.tizen_agent import TizenAgentError
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.models import AppInfo
from custom_components.samsung_tizen_local.profiles import (
    GENERIC_FALLBACK,
    TIZEN_5_2019,
    TIZEN_55_TO_9_2020PLUS,
    TVProfile,
)

INTERNET = "com.samsung.tv.coba.internet"
YOUTUBE = "com.samsung.tv.cobalt-yt"


def _coordinator(profile: TVProfile) -> tuple[SamsungTizenCoordinator, MagicMock, MagicMock]:
    ws_mock = MagicMock()
    ws_mock.async_launch_app = AsyncMock()
    agent_mock = MagicMock()
    agent_mock.connected = True
    agent_mock.async_launch_app = AsyncMock()
    coord = SamsungTizenCoordinator(
        HomeAssistant(),
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=profile,
        rest_client=MagicMock(),
        ip_control=MagicMock(),
        ws_remote=ws_mock,
        upnp_volume=MagicMock(),
        agent_client=agent_mock,
    )
    coord.tv_state.installed_apps = [
        AppInfo(app_id=INTERNET, name="Internet"),
        AppInfo(app_id=YOUTUBE, name="YouTube"),
    ]
    return coord, ws_mock, agent_mock


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("profile", "source", "launched"),
    [
        (TIZEN_5_2019, "Internet", "org.tizen.browser"),
        (TIZEN_5_2019, "YouTube", YOUTUBE),
        (TIZEN_55_TO_9_2020PLUS, "Internet", INTERNET),
        (GENERIC_FALLBACK, "Internet", INTERNET),
    ],
)
async def test_select_source_launch_id(profile: TVProfile, source: str, launched: str) -> None:
    coord, ws_mock, agent_mock = _coordinator(profile)

    await coord.async_select_source(source)
    agent_mock.async_launch_app.assert_awaited_once_with(launched)
    ws_mock.async_launch_app.assert_not_awaited()


@pytest.mark.asyncio
async def test_agent_failure_keeps_existing_fallback() -> None:
    coord, ws_mock, agent_mock = _coordinator(TIZEN_5_2019)
    agent_mock.async_launch_app.side_effect = TizenAgentError("launch failed")

    await coord.async_select_source("Internet")
    agent_mock.async_launch_app.assert_awaited_once_with("org.tizen.browser")
    ws_mock.async_launch_app.assert_awaited_once_with(INTERNET)
