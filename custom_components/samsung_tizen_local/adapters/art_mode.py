"""Samsung The Frame Art Mode adapter over wss://:8002 (com.samsung.art-app).

Zero external dependencies: uses aiohttp WebSockets plus a raw D2D socket
(without TLS SNI, matching Samsung's Frame firmware) for artwork uploads.
Never includes the pairing token in raised error messages.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import random
import re
import socket
import ssl
import time
import uuid
from collections.abc import Callable, Sequence
from typing import Any

import aiohttp

from ..const import DEFAULT_WS_PORT

ART_CHANNEL = "com.samsung.art-app"
_MS_CHANNEL_CONNECT = "ms.channel.connect"
_MS_CHANNEL_READY = "ms.channel.ready"
_D2D_MESSAGE = "d2d_service_message"

_READY_TIMEOUT = 10.0
_REQUEST_TIMEOUT = 10.0
_UPLOAD_TIMEOUT = 90.0
MAX_ART_UPLOAD_BYTES = 25 * 1024 * 1024

CONTENT_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
MATTE_ID_RE = re.compile(r"^(none|[a-z0-9]{1,24}_[a-z0-9]{1,24})$")
_MAGIC_TYPES: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
)
_LIST_FIELDS = ("content_id", "category_id", "width", "height", "image_date", "matte_id")


class ArtModeError(Exception):
    """Error communicating with Samsung The Frame Art Mode channel."""


def detect_image_type(data: bytes) -> str | None:
    """Return `'jpg'` or `'png'` from image magic bytes, else None."""
    for magic, kind in _MAGIC_TYPES:
        if data.startswith(magic):
            return kind
    return None


def _open_d2d_socket(info: dict[str, Any], timeout: float) -> socket.socket:
    """Connect to the TV's one-shot D2D upload socket (blocking, no TLS SNI)."""
    raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    raw.settimeout(timeout)
    sock: socket.socket = raw
    if info.get("secured"):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        sock = ctx.wrap_socket(raw)
    try:
        sock.connect((str(info["ip"]), int(info["port"])))
    except OSError:
        sock.close()
        raise
    return sock


class SamsungFrameArtClient:
    """Async client for wss://<host>:8002/api/v2/channels/com.samsung.art-app."""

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

    def _build_url(self) -> str:
        encoded_name = base64.b64encode(self._name.encode("utf-8")).decode("ascii")
        url = f"wss://{self._host}:{self._port}/api/v2/channels/{ART_CHANNEL}?name={encoded_name}"
        if self._token:
            url += f"&token={self._token}"
        return url

    @staticmethod
    def _ssl_context() -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    @staticmethod
    def _ws_timeout(seconds: float) -> Any:
        if hasattr(aiohttp, "ClientWSTimeout"):
            return aiohttp.ClientWSTimeout(ws_close=seconds)
        return seconds

    def _capture_token(self, frame: dict[str, Any]) -> None:
        data = frame.get("data")
        token = data.get("token") if isinstance(data, dict) else None
        if isinstance(token, str) and token:
            self._token = token
            if self._on_token is not None:
                self._on_token(token)

    async def _recv_json_frame(self, ws: aiohttp.ClientWebSocketResponse) -> dict[str, Any]:
        incoming = await ws.receive()
        if incoming.type in (
            aiohttp.WSMsgType.CLOSE,
            aiohttp.WSMsgType.CLOSING,
            aiohttp.WSMsgType.CLOSED,
            aiohttp.WSMsgType.ERROR,
        ):
            raise ArtModeError(f"Art Mode channel closed on {self._host}:{self._port}")
        if incoming.type != aiohttp.WSMsgType.TEXT:
            return {}
        try:
            frame = json.loads(incoming.data)
        except (ValueError, TypeError):
            return {}
        return frame if isinstance(frame, dict) else {}

    async def _wait_ready(
        self, ws: aiohttp.ClientWebSocketResponse, *, timeout: float = _READY_TIMEOUT
    ) -> None:
        try:
            async with asyncio.timeout(timeout):
                while True:
                    frame = await self._recv_json_frame(ws)
                    event = frame.get("event")
                    if event == _MS_CHANNEL_READY:
                        return
                    if event == _MS_CHANNEL_CONNECT:
                        self._capture_token(frame)
        except TimeoutError:
            raise ArtModeError(
                f"Art Mode app on {self._host}:{self._port} did not become ready"
            ) from None

    async def _emit(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        request: str,
        req_id: str,
        **params: Any,
    ) -> None:
        payload: dict[str, Any] = {
            "request": request,
            "id": req_id,
            "request_id": req_id,
        }
        for key, value in params.items():
            if value is not None:
                payload[key] = value
        await ws.send_json(
            {
                "method": "ms.channel.emit",
                "params": {
                    "event": "art_app_request",
                    "to": "host",
                    "data": json.dumps(payload),
                },
            }
        )

    async def _read_reply(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        req_id: str,
        request_name: str,
        *,
        timeout: float = _REQUEST_TIMEOUT,
    ) -> dict[str, Any]:
        try:
            async with asyncio.timeout(timeout):
                while True:
                    frame = await self._recv_json_frame(ws)
                    if frame.get("event") != _D2D_MESSAGE:
                        continue
                    raw = frame.get("data")
                    if not isinstance(raw, str):
                        continue
                    try:
                        reply = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(reply, dict):
                        continue
                    if reply.get("request_id", reply.get("id")) != req_id:
                        continue
                    if reply.get("event") == "error":
                        code = reply.get("error_code", "unknown")
                        raise ArtModeError(
                            f"Art Mode request '{request_name}' failed on {self._host} ({code})"
                        )
                    return reply
        except TimeoutError:
            raise ArtModeError(
                f"Timed out waiting for Art Mode '{request_name}' reply from {self._host}"
            ) from None

    async def _wait_event(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        event_name: str,
        *,
        req_id: str | None = None,
        timeout: float = _REQUEST_TIMEOUT,
    ) -> dict[str, Any]:
        try:
            async with asyncio.timeout(timeout):
                while True:
                    frame = await self._recv_json_frame(ws)
                    payload = frame
                    if frame.get("event") == _D2D_MESSAGE:
                        raw = frame.get("data")
                        if not isinstance(raw, str):
                            continue
                        try:
                            decoded = json.loads(raw)
                        except ValueError:
                            continue
                        if not isinstance(decoded, dict):
                            continue
                        payload = decoded
                    if payload.get("event") == "error":
                        code = payload.get("error_code", "unknown")
                        raise ArtModeError(
                            f"Art Mode event '{event_name}' failed on {self._host} ({code})"
                        )
                    if payload.get("event") != event_name:
                        continue
                    pr = payload.get("request_id", payload.get("id"))
                    if req_id is None or pr is None or pr == req_id:
                        return payload
        except TimeoutError:
            raise ArtModeError(
                f"Timed out waiting for Art Mode '{event_name}' event from {self._host}"
            ) from None

    async def _with_channel(
        self,
        callback: Callable[[aiohttp.ClientWebSocketResponse], Any],
        *,
        timeout: float = _REQUEST_TIMEOUT,
    ) -> Any:
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            async with session.ws_connect(
                self._build_url(),
                ssl=self._ssl_context(),
                timeout=self._ws_timeout(timeout),
            ) as ws:
                await self._wait_ready(ws, timeout=min(timeout, _READY_TIMEOUT))
                return await callback(ws)
        except ArtModeError:
            raise
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
            raise ArtModeError(
                f"Art Mode communication failed for {self._host}:{self._port}"
            ) from None
        finally:
            if own_session:
                await session.close()

    # -- High-level Frame Art Mode operations --------------------------------

    async def async_get_art_mode(self, *, timeout: float = _REQUEST_TIMEOUT) -> bool:
        """Return True if Samsung The Frame Art Mode is currently active."""

        async def _op(ws: aiohttp.ClientWebSocketResponse) -> bool:
            req_id = str(uuid.uuid4())
            await self._emit(ws, "get_artmode_status", req_id)
            reply = await self._read_reply(ws, req_id, "get_artmode_status", timeout=timeout)
            return str(reply.get("value", "")).lower() == "on"

        return bool(await self._with_channel(_op, timeout=timeout))

    async def async_set_art_mode(self, on: bool, *, timeout: float = _REQUEST_TIMEOUT) -> None:
        """Turn Samsung The Frame Art Mode on or off."""

        async def _op(ws: aiohttp.ClientWebSocketResponse) -> None:
            req_id = str(uuid.uuid4())
            await self._emit(ws, "set_artmode_status", req_id, value="on" if on else "off")

        await self._with_channel(_op, timeout=timeout)

    async def async_get_current_artwork(self, *, timeout: float = _REQUEST_TIMEOUT) -> str | None:
        """Return the currently displayed artwork `content_id`, if any."""

        async def _op(ws: aiohttp.ClientWebSocketResponse) -> str | None:
            req_id = str(uuid.uuid4())
            await self._emit(ws, "get_current_artwork", req_id)
            reply = await self._read_reply(ws, req_id, "get_current_artwork", timeout=timeout)
            cid = reply.get("content_id")
            return str(cid) if isinstance(cid, str) and cid else None

        return await self._with_channel(_op, timeout=timeout)

    async def async_get_status_and_current(
        self, *, timeout: float = _REQUEST_TIMEOUT
    ) -> tuple[bool, str | None]:
        """Fetch Art Mode on/off state and current artwork ID in one WS connection."""

        async def _op(ws: aiohttp.ClientWebSocketResponse) -> tuple[bool, str | None]:
            req1 = str(uuid.uuid4())
            await self._emit(ws, "get_artmode_status", req1)
            r1 = await self._read_reply(ws, req1, "get_artmode_status", timeout=timeout)
            art_on = str(r1.get("value", "")).lower() == "on"
            current_id: str | None = None
            with contextlib.suppress(ArtModeError):
                req2 = str(uuid.uuid4())
                await self._emit(ws, "get_current_artwork", req2)
                r2 = await self._read_reply(ws, req2, "get_current_artwork", timeout=timeout)
                cid = r2.get("content_id")
                if isinstance(cid, str) and cid:
                    current_id = cid
            return art_on, current_id

        return await self._with_channel(_op, timeout=timeout)

    async def async_list_art(
        self,
        *,
        category: str | None = None,
        timeout: float = _REQUEST_TIMEOUT,
    ) -> list[dict[str, Any]]:
        """List stored artworks on the Frame TV (deduplicated by `content_id`)."""

        async def _op(ws: aiohttp.ClientWebSocketResponse) -> list[dict[str, Any]]:
            req_id = str(uuid.uuid4())
            await self._emit(ws, "get_content_list", req_id, category=category)
            reply = await self._read_reply(ws, req_id, "get_content_list", timeout=timeout)
            raw = reply.get("content_list")
            items = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(items, list):
                return []
            out: list[dict[str, Any]] = []
            seen: set[str] = set()
            for item in items:
                if not isinstance(item, dict):
                    continue
                cid = item.get("content_id")
                if not isinstance(cid, str) or not CONTENT_ID_RE.match(cid) or cid in seen:
                    continue
                if category and item.get("category_id") != category:
                    continue
                seen.add(cid)
                out.append({k: item[k] for k in _LIST_FIELDS if k in item})
            return out

        return list(await self._with_channel(_op, timeout=timeout))

    async def async_select_art(
        self,
        content_id: str,
        *,
        show: bool = True,
        matte_id: str | None = None,
        timeout: float = _REQUEST_TIMEOUT,
    ) -> None:
        """Select artwork `content_id` (optionally changing its matte border)."""
        if not CONTENT_ID_RE.match(content_id):
            raise ArtModeError(f"Invalid artwork content_id: {content_id!r}")
        if matte_id is not None and not MATTE_ID_RE.match(matte_id):
            raise ArtModeError(f"Invalid matte_id: {matte_id!r}")

        async def _op(ws: aiohttp.ClientWebSocketResponse) -> None:
            if matte_id is not None:
                req_matte = str(uuid.uuid4())
                await self._emit(
                    ws, "change_matte", req_matte, content_id=content_id, matte_id=matte_id
                )
                await self._read_reply(ws, req_matte, "change_matte", timeout=timeout)
            req_sel = str(uuid.uuid4())
            await self._emit(ws, "select_image", req_sel, content_id=content_id, show=show)
            await self._read_reply(ws, req_sel, "select_image", timeout=timeout)

        await self._with_channel(_op, timeout=timeout)

    async def async_upload_art(
        self,
        image: bytes,
        *,
        file_type: str | None = None,
        matte_id: str = "none",
        portrait_matte_id: str = "none",
        show: bool = True,
        date: str | None = None,
        timeout: float = _REQUEST_TIMEOUT,
    ) -> str | None:
        """Upload a JPEG or PNG image to My Photos on The Frame and return its `content_id`."""
        if not image or len(image) > MAX_ART_UPLOAD_BYTES:
            raise ArtModeError("Artwork image must be between 1 byte and 25 MB")
        detected = detect_image_type(image)
        resolved_type = (file_type or detected or "").lower()
        if resolved_type == "jpeg":
            resolved_type = "jpg"
        if resolved_type not in ("jpg", "png"):
            raise ArtModeError("Only JPEG and PNG artwork images are supported")
        if not MATTE_ID_RE.match(matte_id):
            raise ArtModeError(f"Invalid matte_id: {matte_id!r}")
        if not MATTE_ID_RE.match(portrait_matte_id):
            raise ArtModeError(f"Invalid portrait_matte_id: {portrait_matte_id!r}")

        image_date = date or time.strftime("%Y:%m:%d %H:%M:%S")

        async def _op(ws: aiohttp.ClientWebSocketResponse) -> str | None:
            req_id = str(uuid.uuid4())
            await self._emit(
                ws,
                "send_image",
                req_id,
                file_type=resolved_type,
                conn_info={
                    "d2d_mode": "socket",
                    "connection_id": random.randrange(4 * 1024 * 1024 * 1024),  # noqa: S311
                    "id": req_id,
                },
                image_date=image_date,
                matte_id=matte_id,
                portrait_matte_id=portrait_matte_id,
                file_size=len(image),
            )
            ready = await self._wait_event(ws, "ready_to_use", req_id=req_id, timeout=timeout)
            raw_info = ready.get("conn_info")
            info = json.loads(raw_info) if isinstance(raw_info, str) else raw_info
            if not isinstance(info, dict) or "ip" not in info or "port" not in info:
                raise ArtModeError(f"Art Mode app on {self._host} returned no upload socket")

            header = json.dumps(
                {
                    "num": 0,
                    "total": 1,
                    "fileLength": len(image),
                    "fileName": "samsung_tizen_local",
                    "fileType": resolved_type,
                    "secKey": info.get("key", ""),
                    "version": "0.0.1",
                }
            ).encode("utf-8")

            def _push() -> None:
                sock = _open_d2d_socket(info, timeout)
                try:
                    sock.sendall(len(header).to_bytes(4, "big"))
                    sock.sendall(header)
                    sock.sendall(image)
                finally:
                    with contextlib.suppress(OSError):
                        sock.close()

            try:
                await asyncio.to_thread(_push)
            except OSError:
                raise ArtModeError(
                    f"Failed uploading artwork bytes to {self._host} D2D socket"
                ) from None

            added = await self._wait_event(ws, "image_added", req_id=None, timeout=_UPLOAD_TIMEOUT)
            content_id = added.get("content_id")
            cid = str(content_id) if isinstance(content_id, str) and content_id else None
            if show and cid:
                req_sel = str(uuid.uuid4())
                await self._emit(ws, "select_image", req_sel, content_id=cid, show=True)
                with contextlib.suppress(ArtModeError):
                    await self._read_reply(ws, req_sel, "select_image", timeout=timeout)
            return cid

        return await self._with_channel(_op, timeout=max(timeout, _UPLOAD_TIMEOUT))

    async def async_delete_art(
        self,
        content_ids: Sequence[str],
        *,
        timeout: float = _REQUEST_TIMEOUT,
    ) -> None:
        """Delete one or more uploaded artworks from The Frame."""
        valid = [cid for cid in content_ids if CONTENT_ID_RE.match(cid)]
        if not valid:
            raise ArtModeError("At least one valid artwork content_id is required")

        async def _op(ws: aiohttp.ClientWebSocketResponse) -> None:
            req_id = str(uuid.uuid4())
            await self._emit(
                ws,
                "delete_image_list",
                req_id,
                content_id_list=[{"content_id": cid} for cid in valid],
            )
            await self._read_reply(ws, req_id, "delete_image_list", timeout=timeout)

        await self._with_channel(_op, timeout=timeout)
