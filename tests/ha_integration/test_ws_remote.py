"""Unit tests ensuring SamsungWSRemoteClient and Coordinator never leak WS tokens."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.samsung_tizen_local.adapters.ws_remote import (
    SamsungWSRemoteClient,
    WSRemoteAuthError,
    WSRemoteError,
)
from custom_components.samsung_tizen_local.const import CONF_WS_TOKEN
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.models import AppInfo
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


class _FakeWS:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.sent: list[dict[str, object]] = []

    async def __aenter__(self) -> _FakeWS:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def receive_json(self, *, timeout: float = 5.0) -> object:  # noqa: ARG002
        nxt = self._responses.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt

    async def send_json(self, payload: dict[str, object]) -> None:
        self.sent.append(payload)


class _ScriptedSession:
    def __init__(self, responses: list[object]) -> None:
        self.ws = _FakeWS(responses)

    def ws_connect(self, _url: str, **_kwargs: object) -> _FakeWS:
        return self.ws


@pytest.mark.asyncio
async def test_ws_remote_auth_errors_and_token_callback() -> None:
    """Auth rejection/handshake timeout raises WSRemoteAuthError; new token fires on_token."""
    # 1. ms.channel.unauthorized -> WSRemoteAuthError without leaking token
    unauth_client = SamsungWSRemoteClient(
        "192.168.1.100",
        token=SECRET_TOKEN,
        session=_ScriptedSession([{"event": "ms.channel.unauthorized"}]),  # type: ignore[arg-type]
    )
    with pytest.raises(WSRemoteAuthError) as exc_info:
        await unauth_client.async_get_installed_apps()
    assert SECRET_TOKEN not in str(exc_info.value)

    # 2. Handshake timeout waiting for Allow popup -> WSRemoteAuthError
    timeout_client = SamsungWSRemoteClient(
        "192.168.1.100",
        token=SECRET_TOKEN,
        session=_ScriptedSession([TimeoutError("popup pending")]),  # type: ignore[arg-type]
    )
    with pytest.raises(WSRemoteAuthError):
        await timeout_client.async_get_installed_apps()

    # 3. Rotated token returned in ms.channel.connect triggers on_token callback
    captured: list[str] = []
    ok_session = _ScriptedSession(
        [
            {"event": "ms.channel.connect", "data": {"token": "ROTATED_TOKEN_42"}},
            {
                "event": "ed.installedApp.get",
                "data": {"data": [{"appId": "11101200001", "name": "Netflix"}]},
            },
        ]
    )
    ok_client = SamsungWSRemoteClient(
        "192.168.1.100",
        token="OLD_TOKEN",
        session=ok_session,  # type: ignore[arg-type]
        on_token=captured.append,
    )
    apps = await ok_client.async_get_installed_apps()
    assert apps == [{"appId": "11101200001", "name": "Netflix"}]
    assert ok_client.token == "ROTATED_TOKEN_42"
    assert captured == ["ROTATED_TOKEN_42"]


@pytest.mark.asyncio
async def test_coordinator_persists_rotated_ws_token_and_guards_store_app_polling() -> None:
    """Coordinator persists rotated ws_token and avoids :8002 popup loops."""
    hass = HomeAssistant()
    updates: list[dict[str, object]] = []
    entry = ConfigEntry(
        entry_id="tv_entry",
        data={"host": "192.168.1.100", CONF_WS_TOKEN: "INITIAL_TOKEN"},
    )
    hass.config_entries = MagicMock()  # type: ignore[attr-defined]
    hass.config_entries.async_update_entry = MagicMock(
        side_effect=lambda e, *, data: (setattr(e, "data", data), updates.append(data))
    )

    agent_mock = MagicMock()
    agent_mock.connected = True
    agent_mock.async_list_apps = AsyncMock(
        return_value=[AppInfo(app_id="xvvl3S1TT1.TizenTubeStandalone", name="TizenTube")]
    )
    agent_mock.async_call = AsyncMock(return_value={})
    agent_mock.async_get_health = AsyncMock(return_value={"version": "0.6.0"})
    agent_mock.async_set_store_apps = AsyncMock()

    # 1. Missing ws_token skips :8002 background polling completely
    coord_unpaired = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        ws_token=None,
        rest_client=AsyncMock(),
        ip_control=None,
        upnp_volume=AsyncMock(),
        agent_client=agent_mock,
    )
    coord_unpaired.ws_remote.async_get_installed_apps = AsyncMock()  # type: ignore[method-assign]
    await coord_unpaired.async_refresh_apps()
    coord_unpaired.ws_remote.async_get_installed_apps.assert_not_awaited()

    # 2. poll_store_apps=False skips :8002 even when ws_token is present
    coord_disabled = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        ws_token="INITIAL_TOKEN",
        poll_store_apps=False,
        rest_client=AsyncMock(),
        ip_control=None,
        upnp_volume=AsyncMock(),
        agent_client=agent_mock,
    )
    coord_disabled.ws_remote.async_get_installed_apps = AsyncMock()  # type: ignore[method-assign]
    await coord_disabled.async_refresh_apps()
    coord_disabled.ws_remote.async_get_installed_apps.assert_not_awaited()

    # 3. WSRemoteAuthError trips circuit breaker so subsequent refreshes never re-prompt
    coord = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        ws_token="INITIAL_TOKEN",
        config_entry=entry,
        rest_client=AsyncMock(),
        ip_control=None,
        upnp_volume=AsyncMock(),
        agent_client=agent_mock,
    )
    coord.ws_remote.async_get_installed_apps = AsyncMock(  # type: ignore[method-assign]
        side_effect=WSRemoteAuthError("rejected")
    )
    await coord.async_refresh_apps()
    await coord.async_refresh_apps()
    assert coord.ws_remote.async_get_installed_apps.await_count == 1
    assert any(c["event"] == "ws_store_apps_auth_error" for c in coord.contact_log)

    # 4. Capturing a rotated token persists CONF_WS_TOKEN and syncs all WS adapters
    coord._handle_ws_token("NEW_PERSISTED_TOKEN")
    assert coord.ws_remote.token == "NEW_PERSISTED_TOKEN"
    assert coord.art_mode.token == "NEW_PERSISTED_TOKEN"
    assert coord.mobilebff.token == "NEW_PERSISTED_TOKEN"
    assert entry.data[CONF_WS_TOKEN] == "NEW_PERSISTED_TOKEN"
    assert len(updates) == 1
    assert coord._ws_store_apps_auth_blocked is False
