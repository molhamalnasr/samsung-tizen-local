"""Unit tests ensuring SamsungWSRemoteClient and Coordinator never leak WS tokens."""

from __future__ import annotations

from unittest.mock import AsyncMock

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.samsung_tizen_local.adapters.ws_remote import (
    SamsungWSRemoteClient,
    WSRemoteError,
)
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.profiles import TIZEN_5_2019

SECRET_TOKEN = "9876543210SECRETTOKEN"


class _FakeSession:
    """Stub aiohttp session raising an error whose text embeds the full WS URL + token."""

    def ws_connect(self, url: str, **_kwargs: object) -> object:
        raise aiohttp.ClientError(f"403, message='Invalid response status', url={url!r}")


@pytest.mark.asyncio
async def test_ws_remote_errors_never_leak_token_or_chain_cause() -> None:
    """WSRemoteError omits aiohttp error text and breaks the exception chain."""
    client = SamsungWSRemoteClient(
        "192.168.1.100",
        token=SECRET_TOKEN,
        session=_FakeSession(),  # type: ignore[arg-type]
    )

    with pytest.raises(WSRemoteError) as exc_info:
        await client.async_send_key("KEY_POWER")

    assert SECRET_TOKEN not in str(exc_info.value)
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__suppress_context__ is True

    with pytest.raises(WSRemoteError) as pair_exc:
        await client.async_pair()

    assert SECRET_TOKEN not in str(pair_exc.value)
    assert pair_exc.value.__cause__ is None
    assert pair_exc.value.__suppress_context__ is True


@pytest.mark.asyncio
async def test_coordinator_converts_ws_remote_errors_to_homeassistant_error() -> None:
    """Coordinator raises safe HomeAssistantError on WS remote failures."""
    hass = HomeAssistant()
    ws_client = SamsungWSRemoteClient(
        "192.168.1.100",
        token=SECRET_TOKEN,
        session=_FakeSession(),  # type: ignore[arg-type]
    )
    rest_mock = AsyncMock()
    upnp_mock = AsyncMock()
    coord = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        rest_client=rest_mock,
        ip_control=None,
        ws_remote=ws_client,
        upnp_volume=upnp_mock,
        agent_client=None,
    )

    for action in (
        lambda: coord.async_power_off(),
        lambda: coord.async_volume_up(),
        lambda: coord.async_volume_down(),
        lambda: coord.async_send_key("KEY_ENTER"),
    ):
        with pytest.raises(HomeAssistantError) as exc_info:
            await action()
        assert SECRET_TOKEN not in str(exc_info.value)
        assert exc_info.value.__cause__ is None
        assert exc_info.value.__suppress_context__ is True
