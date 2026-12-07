"""Tests for SamsungSoundbarIPControlClient (:1516) and linked HA soundbar entities."""

from __future__ import annotations

import json
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from custom_components.samsung_tizen_local.adapters.soundbar_ip_control import (
    SamsungSoundbarIPControlClient,
)
from custom_components.samsung_tizen_local.binary_sensor import (
    SoundbarConnectedBinarySensor,
)
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.media_player import SamsungSoundbarMediaPlayer
from custom_components.samsung_tizen_local.models import PowerState
from custom_components.samsung_tizen_local.profiles import TIZEN_5_2019
from custom_components.samsung_tizen_local.select import (
    SoundbarInputSourceSelect,
    SoundbarSoundModeSelect,
)
from custom_components.samsung_tizen_local.sensor import SoundbarCodecSensor


def _create_self_signed_cert(tmp_path: Path) -> tuple[Path, Path]:
    cert_path = tmp_path / "cert.pem"
    key_path = tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    return cert_path, key_path


@pytest.fixture
def mock_soundbar_ip_control(tmp_path: Path):
    cert_path, key_path = _create_self_signed_cert(tmp_path)
    state: dict[str, Any] = {
        "valid_token": "sb_tok_initial",
        "pair_count": 0,
        "power": "powerOn",
        "volume": "18",
        "mute": False,
        "inputSource": "ARC",
        "soundMode": "ADAPTIVE",
        "codec": "PCM",
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            accept = self.headers.get("Accept", "")
            ctype = self.headers.get("Content-Type", "")
            if "application/json" not in accept or "application/json" not in ctype:
                self.send_response(400)
                self.end_headers()
                return

            length = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(length).decode("utf-8"))
            method = req.get("method")
            params = req.get("params") or {}

            if method == "createAccessToken":
                state["pair_count"] += 1
                state["valid_token"] = f"sb_tok_{state['pair_count']}"
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {"AccessToken": state["valid_token"]},
                }
            elif params.get("AccessToken") != state["valid_token"]:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "error": {"code": -32010, "message": "Unauthorized"},
                }
            elif method == "powerControl":
                if "power" in params:
                    state["power"] = params["power"]
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": {"power": state["power"]}}
            elif method in ("volumeControl", "getVolume"):
                if "volume" in params:
                    state["volume"] = str(int(params["volume"]))
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": {"volume": state["volume"]}}
            elif method in ("muteControl", "getMute"):
                if "mute" in params:
                    state["mute"] = bool(params["mute"])
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": {"mute": state["mute"]}}
            elif method == "inputSelectControl":
                if "inputSource" in params:
                    state["inputSource"] = params["inputSource"]
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {"inputSource": state["inputSource"]},
                }
            elif method == "soundModeControl":
                if "soundMode" in params:
                    state["soundMode"] = params["soundMode"]
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {"soundMode": state["soundMode"]},
                }
            elif method == "getCodec":
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": {"codec": state["codec"]}}
            else:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "error": {"code": -32601, "message": "Method not found"},
                }

            body = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port, state
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_soundbar_client_self_healing_and_controls(mock_soundbar_ip_control) -> None:
    port, state = mock_soundbar_ip_control
    client = SamsungSoundbarIPControlClient("127.0.0.1", port=port)

    # First call auto-pairs because no token was passed initially
    assert await client.async_get_power_state() == "powerOn"
    assert state["pair_count"] == 1
    assert await client.async_get_volume() == 18
    assert await client.async_set_volume(25) == 25
    assert await client.async_get_mute() is False
    assert await client.async_set_mute(True) is True
    assert await client.async_get_input_source() == "ARC"
    assert await client.async_set_input_source("Digital In (Optical)") == "Digital In (Optical)"
    assert state["inputSource"] == "D_IN"
    assert await client.async_set_input_source("HDMI In") == "HDMI In"
    assert state["inputSource"] == "HDMI_IN1"
    assert await client.async_get_sound_mode() == "Adaptive Sound"
    assert await client.async_set_sound_mode("Surround") == "Surround"
    assert state["soundMode"] == "SURROUND"
    assert await client.async_get_codec() == "PCM"

    # Simulate token invalidation (-32010): client auto-re-pairs and retries seamlessly
    state["valid_token"] = "revoked_elsewhere"
    assert await client.async_get_volume() == 25
    assert state["pair_count"] == 2


@pytest.mark.asyncio
async def test_coordinator_and_linked_soundbar_entities_work_while_tv_off(
    mock_soundbar_ip_control,
) -> None:
    sb_port, _ = mock_soundbar_ip_control
    hass = HomeAssistant()
    entry = ConfigEntry(entry_id="living_room_tv", data={"host": "192.168.1.100"})

    # TV is OFF (rest_client returns None), yet soundbar must still update & respond!
    rest_mock = MagicMock()
    rest_mock.async_get_device_info = AsyncMock(return_value=None)

    sb_client = SamsungSoundbarIPControlClient("127.0.0.1", port=sb_port)
    coord = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        rest_client=rest_mock,
        soundbar_host="127.0.0.1",
        soundbar_port=sb_port,
        soundbar_name="Q-Series Soundbar",
        soundbar_model="HW-Q810GD",
        soundbar_client=sb_client,
    )
    await coord.async_request_refresh()

    assert coord.tv_state.power == PowerState.OFF
    assert coord.soundbar_state is not None
    assert coord.soundbar_state.connected is True
    assert coord.soundbar_state.power == PowerState.ON

    sb_mp = SamsungSoundbarMediaPlayer(coord, entry)
    sb_mode = SoundbarSoundModeSelect(coord, entry)
    sb_input = SoundbarInputSourceSelect(coord, entry)
    sb_codec = SoundbarCodecSensor(coord, entry)
    sb_conn = SoundbarConnectedBinarySensor(coord, entry)

    assert sb_conn.is_on is True
    assert sb_codec.native_value == "PCM"
    assert sb_mp.available is True
    assert sb_mp.volume_level == pytest.approx(0.18)
    assert sb_mp.source == "ARC"
    assert sb_mp.sound_mode == "Adaptive Sound"
    assert sb_mode.current_option == "Adaptive Sound"
    assert sb_input.current_option == "ARC"

    await sb_mp.async_set_volume_level(0.30)
    assert sb_mp.volume_level == pytest.approx(0.30)
    await sb_mode.async_select_option("Game")
    assert sb_mode.current_option == "Game"
    await sb_input.async_select_option("HDMI In")
    assert sb_input.current_option == "HDMI In"
    await sb_mp.async_turn_off()
    assert coord.soundbar_state.power == PowerState.STANDBY
