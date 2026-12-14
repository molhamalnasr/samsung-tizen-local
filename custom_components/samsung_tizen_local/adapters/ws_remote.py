"""Samsung Tizen WebSocket remote control adapter (wss://:8002)."""

from __future__ import annotations

import base64
import json
import ssl
from typing import Any

import aiohttp

from ..const import DEFAULT_WS_PORT


class WSRemoteError(Exception):
    """Error communicating with Samsung WS remote endpoint."""


class SamsungWSRemoteClient:
    """Async client for wss://<host>:8002/api/v2/channels/samsung.remote.control."""

    def __init__(
        self,
        host: str,
        *,
        port: int = DEFAULT_WS_PORT,
        token: str | None = None,
        name: str = "HomeAssistantLocal",
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._token = token
        self._name = name
        self._external_session = session

    @property
    def token(self) -> str | None:
        return self._token

    def set_token(self, token: str | None) -> None:
        self._token = token

    def _build_url(self, include_token: bool = True) -> str:
        encoded_name = base64.b64encode(self._name.encode("utf-8")).decode("ascii")
        url = (
            f"wss://{self._host}:{self._port}/api/v2/channels/"
            f"samsung.remote.control?name={encoded_name}"
        )
        if include_token and self._token:
            url += f"&token={self._token}"
        return url

    def _ssl_context(self) -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def _ws_timeout(self, seconds: float) -> Any:
        if hasattr(aiohttp, "ClientWSTimeout"):
            return aiohttp.ClientWSTimeout(ws_close=seconds)
        return seconds

    async def async_pair(self, *, timeout: float = 30.0) -> str | None:
        """Connect to :8002 without token to trigger Allow popup and capture token."""
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            async with session.ws_connect(
                self._build_url(include_token=False),
                ssl=self._ssl_context(),
                timeout=self._ws_timeout(timeout),
            ) as ws:
                msg = await ws.receive_json(timeout=timeout)
                if isinstance(msg, dict):
                    data = msg.get("data") if isinstance(msg.get("data"), dict) else {}
                    token = data.get("token")
                    if isinstance(token, str) and token:
                        self._token = token
                        return token
                    if msg.get("event") == "ms.channel.connect":
                        return self._token
                return None
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise WSRemoteError(
                f"WebSocket remote pairing failed for {self._host}:{self._port}"
            ) from None
        finally:
            if own_session:
                await session.close()

    async def _send_payload(self, payload: dict[str, Any], *, timeout: float = 5.0) -> None:
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            async with session.ws_connect(
                self._build_url(include_token=True),
                ssl=self._ssl_context(),
                timeout=self._ws_timeout(timeout),
            ) as ws:
                connect_msg = await ws.receive_json(timeout=timeout)
                if isinstance(connect_msg, dict):
                    data = connect_msg.get("data")
                    if isinstance(data, dict) and isinstance(data.get("token"), str):
                        self._token = data["token"]
                await ws.send_json(payload)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise WSRemoteError(
                f"WebSocket remote command failed for {self._host}:{self._port}"
            ) from None
        finally:
            if own_session:
                await session.close()

    async def async_send_key(self, key: str, *, cmd: str = "Click") -> None:
        """Send a Samsung remote key (e.g. KEY_VOLUP, KEY_MUTE, KEY_POWER)."""
        await self._send_payload(
            {
                "method": "ms.remote.control",
                "params": {
                    "Cmd": cmd,
                    "DataOfCmd": key,
                    "Option": "false",
                    "TypeOfRemote": "SendRemoteKey",
                },
            }
        )

    async def async_launch_app(self, app_id: str) -> None:
        """Launch a Samsung app via WS ed.apps.launch."""
        await self._send_payload(
            {
                "method": "ms.channel.emit",
                "params": {
                    "event": "ed.apps.launch",
                    "to": "host",
                    "data": {
                        "action_type": "DEEP_LINK",
                        "appId": app_id,
                    },
                },
            }
        )

    async def async_send_raw(self, payload_json: str) -> None:
        await self._send_payload(json.loads(payload_json))
