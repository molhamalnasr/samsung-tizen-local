"""Tests for local Samsung soundbar discovery and classification."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from custom_components.samsung_tizen_local.adapters.soundbar_discovery import (
    async_probe_soundbar_host,
    classify_soundbar_protocol,
    is_samsung_soundbar_rest_info,
)

HW_Q810GD_REST = {
    "device": {
        "ModelNumber": "HW-Q810GD",
        "OS": "Tizen",
        "PowerState": "standby",
        "duid": "uuid:00000000-0000-0000-0000-000000000001",
        "firmwareVersion": "SAT-MT8532D24WWC-1072.1",
        "ip": "192.168.1.101",
        "model": "24_MT8532_AISPK",
        "name": "Q-Series Soundbar",
        "type": "Samsung SmartTV",
        "wifiMac": "00:11:22:33:44:55",
    },
    "id": "uuid:00000000-0000-0000-0000-000000000001",
    "name": "Q-Series Soundbar",
}

TV_Q70R_REST = {
    "device": {
        "OS": "Tizen",
        "PowerState": "on",
        "model": "19_MUSEM_QTV",
        "modelName": "GQ55Q70RGTXZG",
        "name": "[TV] Living room TV",
        "type": "Samsung SmartTV",
    }
}


def test_is_samsung_soundbar_rest_info() -> None:
    assert is_samsung_soundbar_rest_info(HW_Q810GD_REST) is True
    assert is_samsung_soundbar_rest_info(TV_Q70R_REST) is False
    assert is_samsung_soundbar_rest_info(None) is False


def test_classify_soundbar_protocol() -> None:
    assert classify_soundbar_protocol([1516, 8001, 8008], True, True) == "ip_control_1516"
    assert classify_soundbar_protocol([56001, 8080], False, False) == "wam_56001"
    assert classify_soundbar_protocol([8001, 8002, 8008, 8080, 10001], True, True) == "tizen_msf"
    assert classify_soundbar_protocol([8008], False, True) == "cast_upnp"
    assert classify_soundbar_protocol([], False, False) == "unknown"


@pytest.fixture
def mock_soundbar_http():
    class RestHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/api/v2/":
                body = json.dumps(HW_Q810GD_REST).encode("utf-8")
            elif self.path == "/setup/eureka_info":
                body = json.dumps(
                    {
                        "name": "Q-Series Soundbar",
                        "mac_address": "00:11:22:33:44:55",
                    }
                ).encode("utf-8")
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv_rest = HTTPServer(("127.0.0.1", 0), RestHandler)
    srv_cast = HTTPServer(("127.0.0.1", 0), RestHandler)
    t1 = threading.Thread(target=srv_rest.serve_forever, daemon=True)
    t2 = threading.Thread(target=srv_cast.serve_forever, daemon=True)
    t1.start()
    t2.start()
    try:
        yield srv_rest.server_port, srv_cast.server_port
    finally:
        srv_rest.shutdown()
        srv_rest.server_close()
        srv_cast.shutdown()
        srv_cast.server_close()


@pytest.mark.asyncio
async def test_probe_soundbar_host_identifies_hw_q810gd(mock_soundbar_http) -> None:
    rest_port, cast_port = mock_soundbar_http
    # Map non-open logical ports to an unlikely closed port or rely on fast localhost ECONNREFUSED,
    # while mapping 8001 and 8008 to our two mock HTTP servers.
    result = await async_probe_soundbar_host(
        "127.0.0.1",
        timeout=0.5,
        port_overrides={8001: rest_port, 8008: cast_port},
    )
    assert result is not None
    assert result.model_number == "HW-Q810GD"
    assert result.model == "24_MT8532_AISPK"
    assert result.mac == "00:11:22:33:44:55"
    assert result.firmware == "SAT-MT8532D24WWC-1072.1"
    assert result.power_state == "standby"
    assert result.protocol == "tizen_msf"
    assert 8001 in result.open_ports
    assert 8008 in result.open_ports
