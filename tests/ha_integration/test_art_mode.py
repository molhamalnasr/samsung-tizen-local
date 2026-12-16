"""Tests for Samsung The Frame Art Mode adapter, switch entity, and coordinator actions."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp import web
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.samsung_tizen_local.adapters.art_mode import (
    ArtModeError,
    SamsungFrameArtClient,
    detect_image_type,
)
from custom_components.samsung_tizen_local.const import DOMAIN
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.models import PowerState
from custom_components.samsung_tizen_local.profiles import get_profile
from custom_components.samsung_tizen_local.switch import (
    SamsungTizenAmbientModeSwitch,
    SamsungTizenArtModeSwitch,
)
from custom_components.samsung_tizen_local.switch import (
    async_setup_entry as async_setup_switch_entry,
)

_FAKE_JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9"
_FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class _LocalArtServer:
    """In-process mock for wss://:8002/api/v2/channels/com.samsung.art-app + D2D TCP socket."""

    def __init__(self) -> None:
        self.received_requests: list[dict[str, Any]] = []
        self.uploaded_header: dict[str, Any] | None = None
        self.uploaded_bytes: bytes = b""
        self.art_mode = "on"
        self.current_id = "MY_F0001"
        self._runner: web.AppRunner | None = None
        self.port: int = 0

    def _start_d2d_receiver(self) -> tuple[int, threading.Event]:
        srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv_sock.bind(("127.0.0.1", 0))
        srv_sock.listen(1)
        d2d_port = srv_sock.getsockname()[1]
        done = threading.Event()

        def _accept() -> None:
            try:
                conn, _ = srv_sock.accept()
                conn.settimeout(5.0)
                try:
                    raw_len = conn.recv(4)
                    hdr_len = int.from_bytes(raw_len, "big")
                    hdr = b""
                    while len(hdr) < hdr_len:
                        hdr += conn.recv(hdr_len - len(hdr))
                    parsed = json.loads(hdr.decode("utf-8"))
                    self.uploaded_header = parsed
                    file_len = int(parsed["fileLength"])
                    body = bytearray()
                    while len(body) < file_len:
                        body += conn.recv(file_len - len(body))
                    self.uploaded_bytes = bytes(body)
                finally:
                    conn.close()
            finally:
                srv_sock.close()
                done.set()

        threading.Thread(target=_accept, daemon=True).start()
        return d2d_port, done

    async def _ws_handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"event": "ms.channel.connect", "data": {"token": "rotated_ws_tok"}})
        await ws.send_json({"event": "ms.channel.ready"})

        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            outer = json.loads(msg.data)
            inner = json.loads(outer["params"]["data"])
            self.received_requests.append(inner)
            req = inner["request"]
            req_id = inner["request_id"]

            if req == "get_artmode_status":
                reply = {"request_id": req_id, "value": self.art_mode}
                await ws.send_json({"event": "d2d_service_message", "data": json.dumps(reply)})
            elif req == "set_artmode_status":
                self.art_mode = str(inner.get("value", "off"))
            elif req == "get_current_artwork":
                reply = {"request_id": req_id, "content_id": self.current_id}
                await ws.send_json({"event": "d2d_service_message", "data": json.dumps(reply)})
            elif req == "get_content_list":
                items = [
                    {"content_id": "MY_F0001", "category_id": "MY-C0002", "matte_id": "none"},
                    {"content_id": "MY_F0001", "category_id": "MY-C0002", "matte_id": "none"},
                    {
                        "content_id": "SAM-S0700",
                        "category_id": "MY-C0004",
                        "matte_id": "modern_warm",
                    },
                ]
                reply = {"request_id": req_id, "content_list": json.dumps(items)}
                await ws.send_json({"event": "d2d_service_message", "data": json.dumps(reply)})
            elif req in ("select_image", "change_matte", "delete_image_list"):
                if req == "select_image":
                    self.current_id = str(inner["content_id"])
                reply = {"request_id": req_id, "event": req}
                await ws.send_json({"event": "d2d_service_message", "data": json.dumps(reply)})
            elif req == "send_image":
                d2d_port, done = self._start_d2d_receiver()
                ready = {
                    "event": "ready_to_use",
                    "request_id": req_id,
                    "conn_info": json.dumps(
                        {"ip": "127.0.0.1", "port": d2d_port, "key": "d2d_key", "secured": False}
                    ),
                }
                await ws.send_json({"event": "d2d_service_message", "data": json.dumps(ready)})
                await asyncio.to_thread(done.wait, 5.0)
                added = {"event": "image_added", "content_id": "MY_F0099"}
                await ws.send_json({"event": "d2d_service_message", "data": json.dumps(added)})
        return ws

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/api/v2/channels/com.samsung.art-app", self._ws_handler)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()


def test_detect_image_type() -> None:
    assert detect_image_type(_FAKE_JPG) == "jpg"
    assert detect_image_type(_FAKE_PNG) == "png"
    assert detect_image_type(b"GIF89a...") is None


@pytest.mark.asyncio
async def test_art_mode_client_protocol_and_d2d_upload() -> None:
    server = _LocalArtServer()
    await server.start()
    captured_tokens: list[str] = []

    class _PlainWSArtClient(SamsungFrameArtClient):
        def _build_url(self) -> str:
            return super()._build_url().replace("wss://", "ws://", 1)

    client = _PlainWSArtClient(
        "127.0.0.1",
        port=server.port,
        token="secret_frame_token_123",
        on_token=captured_tokens.append,
    )
    try:
        art_on, current_id = await client.async_get_status_and_current()
        assert art_on is True
        assert current_id == "MY_F0001"
        assert captured_tokens[-1] == "rotated_ws_tok"

        artworks = await client.async_list_art()
        assert [a["content_id"] for a in artworks] == ["MY_F0001", "SAM-S0700"]

        filtered = await client.async_list_art(category="MY-C0002")
        assert [a["content_id"] for a in filtered] == ["MY_F0001"]

        await client.async_select_art("SAM-S0700", show=True, matte_id="shadowbox_polar")
        assert server.current_id == "SAM-S0700"

        new_id = await client.async_upload_art(_FAKE_JPG, matte_id="modern_warm", show=True)
        assert new_id == "MY_F0099"
        assert server.uploaded_bytes == _FAKE_JPG
        assert server.uploaded_header is not None
        assert server.uploaded_header["fileType"] == "jpg"
        assert server.uploaded_header["secKey"] == "d2d_key"
        assert server.current_id == "MY_F0099"

        await client.async_set_art_mode(False)
        await asyncio.sleep(0.05)
        assert server.art_mode == "off"

        await client.async_delete_art(["MY_F0099"])
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_art_mode_errors_never_leak_token() -> None:
    secret = "super_secret_frame_ws_token_999"
    client = SamsungFrameArtClient("127.0.0.1", port=1, token=secret)
    with pytest.raises(ArtModeError) as exc_info:
        await client.async_get_art_mode(timeout=1.0)
    assert secret not in str(exc_info.value)
    assert exc_info.value.__cause__ is None


@pytest.mark.asyncio
async def test_coordinator_frame_detection_switch_and_actions(tmp_path: Path) -> None:
    hass = HomeAssistant()
    entry = ConfigEntry(entry_id="frame_entry", title="The Frame")

    fake_rest = AsyncMock()
    fake_rest.async_get_device_info = AsyncMock(
        return_value={
            "device": {
                "PowerState": "standby",
                "model": "24_PONTUSM_QTV",
                "modelName": "GQ55LS03DAUXZG",
                "FrameTVSupport": "true",
            }
        }
    )
    fake_art = AsyncMock()
    fake_art.token = "tok"
    fake_art.async_get_status_and_current = AsyncMock(return_value=(True, "MY_F0001"))
    fake_art.async_set_art_mode = AsyncMock()
    fake_art.async_list_art = AsyncMock(
        return_value=[{"content_id": "MY_F0001", "category_id": "MY-C0002"}]
    )
    fake_art.async_select_art = AsyncMock()
    fake_art.async_upload_art = AsyncMock(return_value="MY_F0042")

    coord = SamsungTizenCoordinator(
        hass,
        config_entry=entry,
        host="192.0.2.30",
        name="The Frame",
        mac="AA:BB:CC:DD:EE:FF",
        profile=get_profile("tizen_55_to_9_2020plus"),
        rest_client=fake_rest,
        art_mode=fake_art,
    )
    await coord.async_request_refresh()

    assert coord.capabilities.frame_tv_support is True
    assert coord.tv_state.power == PowerState.STANDBY
    assert coord.tv_state.art_mode_on is True
    assert coord.tv_state.current_artwork_id == "MY_F0001"

    # Switch platform creates Art Mode switch ONLY when frame_tv_support is True
    hass.data[DOMAIN] = {entry.entry_id: coord}
    added: list[Any] = []
    await async_setup_switch_entry(hass, entry, added.extend)
    assert len(added) == 1
    sw: SamsungTizenArtModeSwitch = added[0]
    assert sw.available is True
    assert sw.is_on is True
    assert sw.extra_state_attributes == {"current_artwork_id": "MY_F0001"}

    await sw.async_turn_off()
    fake_art.async_set_art_mode.assert_awaited_once_with(False)
    assert sw.is_on is False

    listed = await coord.async_list_art()
    assert listed["artworks"] == [{"content_id": "MY_F0001", "category_id": "MY-C0002"}]

    await coord.async_select_art("MY_F0001", matte_id="shadowbox_polar")
    fake_art.async_select_art.assert_awaited_once_with(
        "MY_F0001", show=True, matte_id="shadowbox_polar"
    )

    art_file = tmp_path / "sunset.png"
    art_file.write_bytes(_FAKE_PNG)
    uploaded = await coord.async_upload_art(file_path=str(art_file), matte_id="none", show=True)
    assert uploaded == {"content_id": "MY_F0042"}
    assert coord.tv_state.current_artwork_id == "MY_F0042"

    # Non-Frame TV creates Ambient Mode switch (not Art Mode) and rejects Art Mode actions
    non_frame = SamsungTizenCoordinator(
        hass,
        host="192.0.2.31",
        name="Q70R",
        mac="11:22:33:44:55:66",
        profile=get_profile("tizen_5_2019"),
    )
    non_frame_entry = ConfigEntry(entry_id="q70r_entry", title="Q70R")
    hass.data[DOMAIN][non_frame_entry.entry_id] = non_frame
    non_frame_added: list[Any] = []
    await async_setup_switch_entry(hass, non_frame_entry, non_frame_added.extend)
    assert not any(isinstance(ent, SamsungTizenArtModeSwitch) for ent in non_frame_added)
    assert any(isinstance(ent, SamsungTizenAmbientModeSwitch) for ent in non_frame_added)

    with pytest.raises(HomeAssistantError):
        await non_frame.async_list_art()
