"""BBC iPlayer opens by its Store appId on TVs that return no Store list."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from homeassistant.core import HomeAssistant

from custom_components.samsung_tizen_local.adapters.rest_info import SamsungRestInfoClient
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.profiles import TIZEN_55_TO_9_2020PLUS

IPLAYER = "DqEoaplKlw.bbchybrid"
IPLAYER_STORE = "3201601007670"
NETFLIX_STORE = "3201907018807"


def _coordinator(rest_ok: bool = True) -> tuple[SamsungTizenCoordinator, MagicMock, MagicMock]:
    rest_mock = MagicMock()
    rest_mock.async_kickstart_app = AsyncMock(return_value=rest_ok)
    agent_mock = MagicMock()
    agent_mock.connected = True
    agent_mock.async_launch_app = AsyncMock()
    ws_mock = MagicMock()
    ws_mock.token = "paired"
    ws_mock.async_launch_app = AsyncMock()
    coord = SamsungTizenCoordinator(
        HomeAssistant(),
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_55_TO_9_2020PLUS,
        rest_client=rest_mock,
        ip_control=MagicMock(),
        ws_remote=ws_mock,
        upnp_volume=MagicMock(),
        agent_client=agent_mock,
    )
    return coord, rest_mock, agent_mock


@pytest.mark.asyncio
@pytest.mark.parametrize("app_id", [IPLAYER, IPLAYER_STORE])
async def test_iplayer_launches_once_over_rest(app_id: str) -> None:
    coord, rest_mock, agent_mock = _coordinator()

    await coord.async_launch_app(app_id)
    rest_mock.async_kickstart_app.assert_awaited_once_with(IPLAYER_STORE, timeout=5.0)
    agent_mock.async_launch_app.assert_not_awaited()
    coord.ws_remote.async_launch_app.assert_not_awaited()


@pytest.mark.asyncio
async def test_iplayer_rejected_over_rest_falls_back_to_agent() -> None:
    coord, _, agent_mock = _coordinator(rest_ok=False)

    await coord.async_launch_app(IPLAYER)
    agent_mock.async_launch_app.assert_awaited_once_with(IPLAYER)


@pytest.mark.asyncio
async def test_store_list_mapping_still_wins() -> None:
    coord, rest_mock, _ = _coordinator()
    coord._store_app_ids = {IPLAYER: IPLAYER_STORE}

    await coord.async_launch_app(IPLAYER)
    coord.ws_remote.async_launch_app.assert_awaited_once_with(IPLAYER_STORE)
    rest_mock.async_kickstart_app.assert_not_awaited()


@pytest.mark.asyncio
async def test_other_store_apps_keep_agent_path() -> None:
    coord, rest_mock, agent_mock = _coordinator()

    await coord.async_launch_app(NETFLIX_STORE)
    agent_mock.async_launch_app.assert_awaited_once_with(NETFLIX_STORE)
    rest_mock.async_kickstart_app.assert_not_awaited()


@asynccontextmanager
async def _tv(status: int, delay: float) -> AsyncIterator[tuple[int, list[str]]]:
    posts: list[str] = []

    async def handler(request: web.Request) -> web.Response:
        posts.append(request.match_info["app_id"])
        await asyncio.sleep(delay)
        return web.Response(status=status)

    app = web.Application()
    app.router.add_post("/api/v2/applications/{app_id}", handler)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        yield runner.addresses[0][1], posts
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "delay", "expected"),
    [(200, 0.0, True), (404, 0.0, False), (200, 1.0, True)],
    ids=["answered", "rejected", "no_reply_in_time"],
)
async def test_kickstart_result(status: int, delay: float, expected: bool) -> None:
    async with _tv(status, delay) as (port, posts):
        client = SamsungRestInfoClient("127.0.0.1", port=port)
        assert await client.async_kickstart_app(IPLAYER_STORE, timeout=0.3) is expected
        assert posts == [IPLAYER_STORE]


@pytest.mark.asyncio
async def test_kickstart_unreachable_tv_is_a_failure() -> None:
    async with _tv(200, 0.0) as (port, _):
        pass
    client = SamsungRestInfoClient("127.0.0.1", port=port)
    assert await client.async_kickstart_app(IPLAYER_STORE, timeout=0.3) is False
