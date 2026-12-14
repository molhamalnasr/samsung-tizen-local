"""Unit tests for UPnP AVTransport (:9197) local media & TTS casting."""

from __future__ import annotations

import asyncio
import types
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import web
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.samsung_tizen_local.adapters.upnp_avtransport import (
    UpnpAVTransportClient,
    UpnpAVTransportError,
    build_didl_lite,
    resolve_mime_and_upnp_class,
)
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.media_player import SamsungTizenMediaPlayer
from custom_components.samsung_tizen_local.models import AppInfo
from custom_components.samsung_tizen_local.profiles import TIZEN_5_2019


def test_resolve_mime_and_didl_lite_escaping() -> None:
    assert resolve_mime_and_upnp_class("audio/mpeg", "http://192.168.1.10:8123/tts.mp3") == (
        "audio/mpeg",
        "object.item.audioItem.musicTrack",
    )
    assert resolve_mime_and_upnp_class("video", "http://192.168.1.10:8123/clip.mp4") == (
        "video/mp4",
        "object.item.videoItem",
    )
    assert resolve_mime_and_upnp_class("image", "http://192.168.1.10:8123/photo.png") == (
        "image/png",
        "object.item.imageItem.photo",
    )

    didl = build_didl_lite(
        "http://192.168.1.10:8123/api/tts_proxy/abc.mp3?a=1&b=2",
        mime_type="audio/mpeg",
        title='Door <Front> & "Bell"',
    )
    assert "object.item.audioItem.musicTrack" in didl
    assert "http-get:*:audio/mpeg:*" in didl
    assert "Door &lt;Front&gt; &amp;" in didl
    assert "?a=1&amp;b=2" in didl


@pytest.mark.asyncio
async def test_upnp_avtransport_soap_actions_and_errors() -> None:
    received: list[tuple[str, str]] = []
    state_seq = ["PLAYING", "STOPPED"]
    fail_mode = {"fail": False}

    async def handle_avt(request: web.Request) -> web.Response:
        soap_action = request.headers.get("SOAPACTION", "")
        body = await request.text()
        received.append((soap_action, body))
        if fail_mode["fail"]:
            return web.Response(status=500, text="UPnP fault")
        if "#GetTransportInfo" in soap_action:
            cur = state_seq.pop(0) if state_seq else "STOPPED"
            return web.Response(
                content_type="text/xml",
                text=(
                    "<u:GetTransportInfoResponse>"
                    f"<CurrentTransportState>{cur}</CurrentTransportState>"
                    "</u:GetTransportInfoResponse>"
                ),
            )
        return web.Response(content_type="text/xml", text="<ok/>")

    app = web.Application()
    app.router.add_post("/upnp/control/AVTransport1", handle_avt)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    client = UpnpAVTransportClient("127.0.0.1", port=port)
    try:
        await client.async_play_url(
            "http://192.168.1.10:8123/api/tts_proxy/hello.mp3",
            mime_type="audio/mpeg",
            title="TTS Announcement",
        )
        actions = [a.split("#")[-1].strip('"') for a, _ in received]
        assert actions == ["Stop", "SetAVTransportURI", "Play"]
        assert "http://192.168.1.10:8123/api/tts_proxy/hello.mp3" in received[1][1]
        assert "TTS Announcement" in received[1][1]

        assert await client.async_get_transport_state() == "PLAYING"
        assert await client.async_get_transport_state() == "STOPPED"

        fail_mode["fail"] = True
        with pytest.raises(UpnpAVTransportError):
            await client.async_play()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_media_player_play_media_tts_announce_restores_app_and_handles_browse() -> None:
    hass = HomeAssistant()
    rest_mock = AsyncMock()
    ip_mock = AsyncMock()
    ws_mock = AsyncMock()
    upnp_mock = AsyncMock()
    avt_mock = AsyncMock()
    avt_mock.async_get_transport_state = AsyncMock(side_effect=["PLAYING", "STOPPED"])
    agent_mock = AsyncMock()
    agent_mock.connected = True

    coord = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        rest_client=rest_mock,
        ip_control=ip_mock,
        ws_remote=ws_mock,
        upnp_volume=upnp_mock,
        upnp_avtransport=avt_mock,
        agent_client=agent_mock,
    )
    coord.tv_state.foreground_app = AppInfo(
        app_id="xvvl3S1TT1.TizenTubeStandalone", name="TizenTube"
    )
    entry = ConfigEntry(entry_id="living_room_tv", data={"host": "192.168.1.100"})
    mp = SamsungTizenMediaPlayer(coord, entry)
    mp.hass = hass
    mp.entity_id = "media_player.living_room_tv"

    # 1. MediaType.APP launches TV app directly
    await mp.async_play_media("app", "11101200001")
    agent_mock.async_launch_app.assert_awaited_once_with("11101200001")
    agent_mock.async_launch_app.reset_mock()

    # 2. media-source:// TTS announcement resolves URL, casts via AVTransport, and restores app
    with (
        patch(
            "custom_components.samsung_tizen_local.media_player.media_source.async_resolve_media",
            new_callable=AsyncMock,
            return_value=types.SimpleNamespace(
                url="/api/tts_proxy/doorbell.mp3", mime_type="audio/mpeg"
            ),
        ),
        patch(
            "custom_components.samsung_tizen_local.media_player.async_process_play_media_url",
            return_value="http://192.168.1.10:8123/api/tts_proxy/doorbell.mp3",
        ),
    ):
        await coord.async_play_media_url(
            "http://192.168.1.10:8123/api/tts_proxy/doorbell.mp3",
            mime_type="audio/mpeg",
            title="Doorbell",
            restore_source=True,
            restore_poll_interval=0.01,
            restore_max_wait=1.0,
        )
        assert coord._restore_task is not None
        await coord._restore_task
        agent_mock.async_launch_app.assert_awaited_once_with("xvvl3S1TT1.TizenTubeStandalone")

        avt_mock.async_play_url.reset_mock()
        await mp.async_play_media(
            "music",
            "media-source://tts/cloud?message=Hello",
            extra={"title": "Hello"},
            announce=False,
        )
        avt_mock.async_play_url.assert_awaited_once_with(
            "http://192.168.1.10:8123/api/tts_proxy/doorbell.mp3",
            mime_type="audio/mpeg",
            title="Hello",
            autoplay=True,
        )

    # 3. Browse media forwards cleanly to media_source
    browsed = await mp.async_browse_media(None, "media-source://media_source")
    assert browsed.media_content_id == "media-source://media_source"

    # 4. Cast failures raise clean HomeAssistantError without leaking transport stack
    avt_mock.async_play_url.side_effect = UpnpAVTransportError("HTTP 500")
    with pytest.raises(HomeAssistantError) as exc_info:
        await coord.async_play_media_url("http://192.168.1.10:8123/test.mp3")
    assert exc_info.value.__cause__ is None

    # Clean up any pending task
    await coord.async_stop()
    await asyncio.sleep(0)
