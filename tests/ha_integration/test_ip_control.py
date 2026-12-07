"""Tests for SamsungIPControlClient against a local TLS JSON-RPC mock server."""

from __future__ import annotations

import asyncio
import json
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from custom_components.samsung_tizen_local.adapters.ip_control import (
    IPControlAuthError,
    IPControlModeLockedError,
    IPControlUnsupportedError,
    SamsungIPControlClient,
    resolve_speaker_select_option,
)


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
def mock_ip_control_server(tmp_path: Path):
    cert_path, key_path = _create_self_signed_cert(tmp_path)
    state: dict[str, Any] = {
        "valid_token": "tok_test_123456",
        "power": "powerOn",
        "volume": 24,
        "mute": "muteOff",
        "inputSource": "HDMI1",
        "speakerSelect": "Internal",
        "externalSpeakers": [{"deviceName": "Q810GD (HDMI-eARC)", "deviceId": "RCV-1"}],
        "pictureMode": "Standard",
        "soundMode": "Amplify",
        "seen_headers": [],
        "unsupported_method": None,
        "permanent_unsupported_method": None,
        "locked_method": None,
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def do_POST(self) -> None:  # noqa: N802
            accept = self.headers.get("Accept", "")
            ctype = self.headers.get("Content-Type", "")
            state["seen_headers"].append({"accept": accept, "content_type": ctype})
            if "application/json" not in accept or "application/json" not in ctype:
                self.send_response(400)
                self.end_headers()
                return

            length = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(length).decode("utf-8"))
            method = req.get("method")
            params = req.get("params") or {}

            if method == "createAccessToken":
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {"AccessToken": state["valid_token"]},
                }
            elif params.get("AccessToken") == "stale_token":
                resp = {"code": -32700, "message": "Parse error"}
            elif params.get("AccessToken") != state["valid_token"]:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "error": {"code": -32010, "message": "Unauthorized"},
                }
            elif method == state["permanent_unsupported_method"]:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "error": {"code": -32001, "message": "Not supported"},
                }
            elif method == state["unsupported_method"]:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "error": {"code": -32601, "message": "Method not found"},
                }
            elif method == state["locked_method"]:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "error": {"code": -32002, "message": "Failed"},
                }
            elif method == "powerControl":
                if "power" in params:
                    state["power"] = params["power"]
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": {"power": state["power"]}}
            elif method == "getTVStates":
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {
                        "volume": state["volume"],
                        "mute": state["mute"],
                        "inputSource": state["inputSource"],
                        "speakerSelect": state["speakerSelect"],
                        "pictureMode": state["pictureMode"],
                        "soundMode": state["soundMode"],
                    },
                }
            elif method == "speakerSelectControl":
                if "speakerSelect" in params:
                    state["speakerSelect"] = params["speakerSelect"]
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {"speakerSelect": state["speakerSelect"]},
                }
            elif method == "externalSpeakerControl":
                if "deviceId" in params and "deviceName" in params:
                    state["speakerSelect"] = params["deviceId"]
                    resp = {"jsonrpc": "2.0", "id": req["id"], "result": {}}
                else:
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req["id"],
                        "result": state["externalSpeakers"],
                    }
            elif method == "pictureModeControl":
                if "pictureMode" in params:
                    state["pictureMode"] = params["pictureMode"]
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {"pictureMode": state["pictureMode"]},
                }
            elif method == "soundModeControl":
                if "soundMode" in params:
                    state["soundMode"] = params["soundMode"]
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {"soundMode": state["soundMode"]},
                }
            elif method == "getVideoStates":
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {"brightness": 45, "contrast": 90},
                }
            elif method == "getDeviceInformation":
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {
                        "modelID": "19_MUSEM_QTV",
                        "FWVersion": "T-MSMDEUC-1420.1",
                        "serialNumber": "00001234",
                    },
                }
            elif method == "directVolumeControl":
                if "volume" in params:
                    state["volume"] = int(params["volume"])
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": {"volume": state["volume"]}}
            elif method == "muteControl":
                if "mute" in params:
                    state["mute"] = params["mute"]
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": {"mute": state["mute"]}}
            elif method == "inputSourceControl":
                if "inputSource" in params:
                    state["inputSource"] = params["inputSource"]
                resp = {
                    "jsonrpc": "2.0",
                    "id": req["id"],
                    "result": {"inputSource": state["inputSource"]},
                }
            else:
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": {}}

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
async def test_pair_headers_and_crud(mock_ip_control_server) -> None:
    port, state = mock_ip_control_server
    client = SamsungIPControlClient("127.0.0.1", port=port)

    token = await client.async_pair()
    assert token == "tok_test_123456"
    assert state["seen_headers"][0]["accept"] == "application/json"
    assert state["seen_headers"][0]["content_type"] == "application/json"

    assert await client.async_get_power_state() == "powerOn"
    assert await client.async_set_volume(42) == 42
    assert await client.async_get_volume() == 42
    assert await client.async_set_mute(True) is True
    assert await client.async_get_mute() is True
    assert await client.async_set_input_source("HDMI2") == "HDMI2"
    tv_states = await client.async_get_tv_states()
    assert tv_states["inputSource"] == "HDMI2"


@pytest.mark.asyncio
async def test_error_mapping(mock_ip_control_server) -> None:
    port, state = mock_ip_control_server

    stale = SamsungIPControlClient("127.0.0.1", port=port, token="stale_token")
    with pytest.raises(IPControlAuthError):
        await stale.async_get_tv_states()

    bad = SamsungIPControlClient("127.0.0.1", port=port, token="wrong")
    with pytest.raises(IPControlAuthError):
        await bad.async_get_tv_states()

    good = SamsungIPControlClient("127.0.0.1", port=port, token=state["valid_token"])
    state["permanent_unsupported_method"] = "directVolumeControl"
    with pytest.raises(IPControlUnsupportedError) as exc_perm:
        await good.async_get_volume()
    assert exc_perm.value.permanent is True

    state["permanent_unsupported_method"] = None
    state["unsupported_method"] = "directVolumeControl"
    with pytest.raises(IPControlUnsupportedError) as exc_temp:
        await good.async_get_volume()
    assert exc_temp.value.permanent is False

    state["unsupported_method"] = None
    state["locked_method"] = "inputSourceControl"
    with pytest.raises(IPControlModeLockedError):
        await good.async_set_input_source("HDMI3")


@pytest.mark.asyncio
async def test_settings_and_speaker_controls(mock_ip_control_server) -> None:
    port, state = mock_ip_control_server
    client = SamsungIPControlClient("127.0.0.1", port=port, token=state["valid_token"])

    assert await client.async_get_speaker_select() == "Internal"
    assert await client.async_set_speaker_select("AudioOut/Optical") == "AudioOut/Optical"

    speakers = await client.async_get_external_speakers()
    assert speakers == [{"deviceName": "Q810GD (HDMI-eARC)", "deviceId": "RCV-1"}]

    await client.async_set_external_speaker("Q810GD (HDMI-eARC)", "RCV-1")
    ext_map = {item["deviceName"]: item["deviceId"] for item in speakers}
    assert resolve_speaker_select_option("RCV-1", ext_map) == "Q810GD (HDMI-eARC)"
    assert resolve_speaker_select_option("internal", ext_map) == "Internal"

    assert await client.async_get_picture_mode() == "Standard"
    assert await client.async_set_picture_mode("Movie") == "Movie"
    assert await client.async_get_sound_mode() == "Amplify"
    assert await client.async_set_sound_mode("Adaptive Sound") == "Adaptive Sound"

    video = await client.async_get_video_states()
    assert video["contrast"] == 90
    dev_info = await client.async_get_device_information()
    assert dev_info["modelID"] == "19_MUSEM_QTV"


@pytest.mark.asyncio
async def test_serialized_gate_concurrency(mock_ip_control_server) -> None:
    port, state = mock_ip_control_server
    client = SamsungIPControlClient("127.0.0.1", port=port, token=state["valid_token"])
    results = await asyncio.gather(
        client.async_get_tv_states(),
        client.async_get_volume(),
        client.async_get_mute(),
    )
    assert len(results) == 3
