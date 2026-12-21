"""Samsung Tizen WebSocket remote control adapter (wss://:8002)."""

from __future__ import annotations

import asyncio
import base64
import json
import ssl
from collections.abc import Callable, Sequence
from typing import Any

import aiohttp

from ..const import DEFAULT_WS_PORT


class WSRemoteError(Exception):
    """Error communicating with Samsung WS remote endpoint."""


class WSRemoteAuthError(WSRemoteError):
    """TV rejected or timed out waiting for :8002 WebSocket authorization."""


_AUTH_REJECT_EVENTS = frozenset({"ms.channel.unauthorized", "ms.channel.timeOut"})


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
        on_token: Callable[[str], None] | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._token = token
        self._name = name
        self._external_session = session
        self._on_token = on_token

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

    def _capture_token(self, msg: Any) -> str | None:
        if not isinstance(msg, dict):
            return None
        data = msg.get("data")
        token = data.get("token") if isinstance(data, dict) else None
        if isinstance(token, str) and token:
            self._token = token
            if self._on_token is not None:
                self._on_token(token)
            return token
        return None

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
                async with asyncio.timeout(timeout):
                    while True:
                        msg = await ws.receive_json(timeout=timeout)
                        if not isinstance(msg, dict):
                            continue
                        event = msg.get("event")
                        if event in _AUTH_REJECT_EVENTS:
                            raise WSRemoteAuthError(
                                f"WebSocket remote pairing rejected by {self._host}:{self._port}"
                            ) from None
                        token = self._capture_token(msg)
                        if token:
                            return token
                        if event == "ms.channel.connect":
                            return self._token
        except WSRemoteAuthError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise WSRemoteError(
                f"WebSocket remote pairing failed for {self._host}:{self._port}"
            ) from None
        finally:
            if own_session:
                await session.close()

    async def _send_payload(self, payload: dict[str, Any], *, timeout: float = 5.0) -> None:
        await self._send_payloads([payload], timeout=timeout)

    async def _send_payloads(
        self,
        payloads: Sequence[dict[str, Any]],
        *,
        delay: float = 0.0,
        timeout: float = 5.0,
    ) -> None:
        if not payloads:
            return
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            async with session.ws_connect(
                self._build_url(include_token=True),
                ssl=self._ssl_context(),
                timeout=self._ws_timeout(timeout),
            ) as ws:
                connect_msg = await ws.receive_json(timeout=timeout)
                if (
                    isinstance(connect_msg, dict)
                    and connect_msg.get("event") in _AUTH_REJECT_EVENTS
                ):
                    raise WSRemoteAuthError(
                        f"WebSocket remote authorization rejected by {self._host}:{self._port}"
                    ) from None
                self._capture_token(connect_msg)
                for idx, payload in enumerate(payloads):
                    if idx > 0 and delay > 0:
                        await asyncio.sleep(delay)
                    await ws.send_json(payload)
        except WSRemoteAuthError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise WSRemoteError(
                f"WebSocket remote command failed for {self._host}:{self._port}"
            ) from None
        finally:
            if own_session:
                await session.close()

    @staticmethod
    def _remote_key_payload(key: str, cmd: str = "Click") -> dict[str, Any]:
        return {
            "method": "ms.remote.control",
            "params": {
                "Cmd": cmd,
                "DataOfCmd": key,
                "Option": "false",
                "TypeOfRemote": "SendRemoteKey",
            },
        }

    async def async_send_key(self, key: str, *, cmd: str = "Click") -> None:
        """Send a Samsung remote key (e.g. KEY_VOLUP, KEY_MUTE, KEY_POWER)."""
        await self._send_payload(self._remote_key_payload(key, cmd))

    async def async_send_keys(
        self,
        keys: Sequence[str],
        *,
        repeats: int = 1,
        delay: float = 0.3,
        hold: float = 0.0,
    ) -> None:
        """Send a sequence of remote keys over a single WebSocket session."""
        if not keys or repeats < 1:
            return
        if hold > 0:
            for _ in range(repeats):
                for key in keys:
                    await self.async_hold_key(key, duration=hold)
                    if delay > 0:
                        await asyncio.sleep(delay)
            return
        payloads = [self._remote_key_payload(key, "Click") for _ in range(repeats) for key in keys]
        await self._send_payloads(payloads, delay=max(0.0, delay))

    async def async_hold_key(self, key: str, *, duration: float = 1.0) -> None:
        """Press and hold a Samsung remote key using auto-repeat Press frames, then Release."""
        hold_s = max(0.1, min(30.0, float(duration)))
        interval = 0.15
        press_count = max(2, int(round(hold_s / interval)))
        payloads = [self._remote_key_payload(key, "Press") for _ in range(press_count)]
        payloads.append(self._remote_key_payload(key, "Release"))
        await self._send_payloads(
            payloads,
            delay=interval,
            timeout=max(5.0, hold_s + 5.0),
        )

    async def async_send_text(self, text: str, *, done: bool = True) -> None:
        """Type UTF-8 text into the TV's currently open on-screen keyboard."""
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        payloads: list[dict[str, Any]] = [
            {
                "method": "ms.remote.control",
                "params": {
                    "Cmd": encoded,
                    "DataOfCmd": "base64",
                    "TypeOfRemote": "SendInputString",
                },
            }
        ]
        if done:
            payloads.append(
                {
                    "method": "ms.remote.control",
                    "params": {"TypeOfRemote": "SendInputEnd"},
                }
            )
        await self._send_payloads(payloads, delay=0.05)

    async def async_move_pointer(self, dx: int, dy: int) -> None:
        """Move the TV's mouse pointer by (dx, dy) pixels."""
        await self._send_payload(
            {
                "method": "ms.remote.control",
                "params": {
                    "Cmd": "Move",
                    "Position": {"x": int(dx), "y": int(dy), "Time": "0"},
                    "TypeOfRemote": "ProcessMouseDevice",
                },
            }
        )

    async def async_click_pointer(self, button: str = "left") -> None:
        """Send a left or right mouse click on the TV."""
        cmd = "RightClick" if button.lower() == "right" else "LeftClick"
        await self._send_payload(
            {
                "method": "ms.remote.control",
                "params": {
                    "Cmd": cmd,
                    "TypeOfRemote": "ProcessMouseDevice",
                },
            }
        )

    async def async_scroll_pointer(self, direction: str = "down", *, steps: int = 1) -> None:
        """Scroll the TV pointer wheel up or down."""
        wheel = "MOUSE_WHEEL_FORWARD" if direction.lower() == "up" else "MOUSE_WHEEL_BACKWARD"
        count = max(1, min(20, int(steps)))
        payloads = [
            {
                "method": "ms.remote.control",
                "params": {
                    "Cmd": "Click",
                    "DataOfCmd": wheel,
                    "Option": "false",
                    "TypeOfRemote": "ProcessMouseDevice",
                },
            }
            for _ in range(count)
        ]
        await self._send_payloads(payloads, delay=0.05)

    async def async_get_installed_apps(self, *, timeout: float = 5.0) -> list[dict[str, Any]]:
        """Query installed Samsung Store launcher apps (with numeric store appIds) via :8002."""
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            async with session.ws_connect(
                self._build_url(include_token=True),
                ssl=self._ssl_context(),
                timeout=self._ws_timeout(timeout),
            ) as ws:
                try:
                    connect_msg = await ws.receive_json(timeout=timeout)
                except TimeoutError:
                    raise WSRemoteAuthError(
                        f"WebSocket authorization handshake timed out on {self._host}:{self._port}"
                    ) from None
                if (
                    isinstance(connect_msg, dict)
                    and connect_msg.get("event") in _AUTH_REJECT_EVENTS
                ):
                    raise WSRemoteAuthError(
                        f"WebSocket authorization rejected by {self._host}:{self._port}"
                    ) from None
                self._capture_token(connect_msg)
                await ws.send_json(
                    {
                        "method": "ms.channel.emit",
                        "params": {"event": "ed.installedApp.get", "to": "host"},
                    }
                )
                for _ in range(4):
                    msg = await ws.receive_json(timeout=timeout)
                    if isinstance(msg, dict) and msg.get("event") == "ed.installedApp.get":
                        raw = msg.get("data", {}).get("data", [])
                        if isinstance(raw, list):
                            return [item for item in raw if isinstance(item, dict)]
                return []
        except WSRemoteAuthError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise WSRemoteError(
                f"WebSocket installed apps query failed for {self._host}:{self._port}"
            ) from None
        finally:
            if own_session:
                await session.close()

    async def async_open_browser_url(self, url: str) -> None:
        """Open a web URL inside Samsung Internet (org.tizen.browser)."""
        await self._send_payload(
            {
                "method": "ms.channel.emit",
                "params": {
                    "event": "ed.apps.launch",
                    "to": "host",
                    "data": {
                        "action_type": "NATIVE_LAUNCH",
                        "appId": "org.tizen.browser",
                        "metaTag": url,
                    },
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
