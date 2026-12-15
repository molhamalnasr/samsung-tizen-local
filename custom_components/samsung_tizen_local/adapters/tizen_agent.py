"""Client for our On-TV Samsung Tizen Local Agent (:8765 HTTP + WebSocket)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from collections.abc import Callable
from typing import Any

import aiohttp

from ..const import (
    AGENT_RECONNECT_MAX_SECONDS,
    AGENT_RECONNECT_MIN_SECONDS,
    AGENT_RECONNECT_ON_MAX_SECONDS,
    AGENT_WS_HEARTBEAT_SECONDS,
    DEFAULT_AGENT_PORT,
)
from ..models import AppInfo


class TizenAgentError(Exception):
    """Base error communicating with the On-TV Tizen Agent."""


class TizenAgentAuthError(TizenAgentError):
    """Bearer token rejected (401)."""


class TizenAgentPairError(TizenAgentError):
    """TV pairing handshake rejected (403 / invalid code / inactive window)."""

    def __init__(self, message: str, *, reason: str = "pairing_not_active") -> None:
        super().__init__(message)
        self.reason = reason


async def async_pair_with_code(
    host: str,
    code: str,
    *,
    port: int = DEFAULT_AGENT_PORT,
    session: aiohttp.ClientSession | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Exchange a 6-digit TV Pair Mode code on POST /pair for a Bearer token."""
    clean_code = "".join(ch for ch in code.strip() if ch.isdigit())
    if len(clean_code) != 6:
        raise TizenAgentPairError("Pairing code must be 6 digits", reason="invalid_pairing_code")

    own_session = session is None
    client_session = session or aiohttp.ClientSession()
    url = f"http://{host}:{port}/pair"
    try:
        async with client_session.post(
            url,
            json={"code": clean_code},
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            try:
                data = await resp.json(content_type=None)
            except (ValueError, aiohttp.ContentTypeError):
                data = {}
            if resp.status == 403:
                reason = (
                    str(data.get("error") or "pairing_not_active")
                    if isinstance(data, dict)
                    else "pairing_not_active"
                )
                if reason not in ("invalid_pairing_code", "pairing_not_active"):
                    reason = "pairing_not_active"
                raise TizenAgentPairError(
                    f"TV rejected pairing ({reason})",
                    reason=reason,
                )
            if resp.status >= 400:
                raise TizenAgentError(f"HTTP {resp.status} from {url}")
            if not isinstance(data, dict) or not data.get("token"):
                raise TizenAgentError(f"Invalid pairing response from {url}")
            return data
    except TizenAgentError:
        raise
    except (aiohttp.ClientError, TimeoutError, OSError) as exc:
        raise TizenAgentError(f"Agent pairing request failed: {exc}") from exc
    finally:
        if own_session:
            await client_session.close()


class TizenAgentClient:
    """Async HTTP + persistent WebSocket push/RPC client for :8765."""

    def __init__(
        self,
        host: str,
        *,
        port: int = DEFAULT_AGENT_PORT,
        token: str,
        on_event: Callable[[dict[str, Any]], Any] | None = None,
        on_connection_change: Callable[[bool], Any] | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._token = token
        self._on_event = on_event
        self._on_connection_change = on_connection_change
        self._external_session = session
        self._own_session: aiohttp.ClientSession | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._task: asyncio.Task[None] | None = None
        self._stopping = False
        self._connected = False
        self._tv_awake = False
        self._wake_event = asyncio.Event()
        self._pending_rpc: dict[str, asyncio.Future[dict[str, Any]]] = {}

    @property
    def connected(self) -> bool:
        return self._connected

    def set_tv_awake(self, awake: bool) -> None:
        """Inform the reconnect loop whether the TV is awake to bound backoff."""
        self._tv_awake = awake

    def trigger_reconnect(self) -> None:
        """Wake the reconnect backoff immediately (e.g. after WoL or :8001 power on)."""
        self._wake_event.set()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._external_session is not None:
            return self._external_session
        if self._own_session is None or self._own_session.closed:
            self._own_session = aiohttp.ClientSession()
        return self._own_session

    async def _http_get_json(self, path: str, *, timeout: float = 3.0) -> dict[str, Any]:
        session = await self._get_session()
        url = f"http://{self._host}:{self._port}{path}"
        try:
            async with session.get(
                url,
                headers=self._headers(),
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                if resp.status == 401:
                    raise TizenAgentAuthError("Invalid Bearer token for On-TV Agent")
                if resp.status >= 400:
                    raise TizenAgentError(f"HTTP {resp.status} from {url}")
                data = await resp.json(content_type=None)
                if not isinstance(data, dict):
                    raise TizenAgentError(f"Unexpected payload from {url}")
                return data
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise TizenAgentError(f"Agent HTTP GET {path} failed: {exc}") from exc

    async def async_get_health(self) -> dict[str, Any]:
        return await self._http_get_json("/health")

    async def async_get_state(self) -> dict[str, Any]:
        return await self._http_get_json("/state")

    async def async_unpair(self, *, timeout: float = 3.0) -> bool:
        """Ask the On-TV Agent to clear its stored pairing and return to loopback-only mode."""
        session = await self._get_session()
        url = f"http://{self._host}:{self._port}/unpair"
        try:
            async with session.post(
                url,
                headers=self._headers(),
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                if resp.status == 401:
                    raise TizenAgentAuthError("Invalid Bearer token for On-TV Agent")
                if resp.status >= 400:
                    raise TizenAgentError(f"HTTP {resp.status} from {url}")
                return True
        except TizenAgentError:
            raise
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            raise TizenAgentError(f"Agent HTTP POST /unpair failed: {exc}") from exc

    async def async_start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self._run_loop())

    async def async_stop(self) -> None:
        self._stopping = True
        self._wake_event.set()
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        self._ws = None
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self._fail_pending_rpcs("Agent client stopped")
        self._set_connected(False)
        if self._own_session is not None and not self._own_session.closed:
            await self._own_session.close()
            self._own_session = None

    def _set_connected(self, value: bool) -> None:
        if self._connected == value:
            return
        self._connected = value
        if self._on_connection_change is not None:
            res = self._on_connection_change(value)
            if asyncio.iscoroutine(res):
                asyncio.create_task(res)

    def _fail_pending_rpcs(self, reason: str) -> None:
        for req_id, fut in list(self._pending_rpc.items()):
            if not fut.done():
                fut.set_exception(TizenAgentError(reason))
            self._pending_rpc.pop(req_id, None)

    async def _run_loop(self) -> None:
        backoff = AGENT_RECONNECT_MIN_SECONDS
        ws_url = f"ws://{self._host}:{self._port}/ws"
        while not self._stopping:
            try:
                session = await self._get_session()
                ws_timeout = (
                    aiohttp.ClientWSTimeout(ws_close=10.0)
                    if hasattr(aiohttp, "ClientWSTimeout")
                    else 10.0
                )
                async with session.ws_connect(
                    ws_url,
                    headers=self._headers(),
                    heartbeat=AGENT_WS_HEARTBEAT_SECONDS,
                    timeout=ws_timeout,
                ) as ws:
                    self._ws = ws
                    self._set_connected(True)
                    backoff = AGENT_RECONNECT_MIN_SECONDS
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            await self._handle_text(msg.data)
                        elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                            break
            except asyncio.CancelledError:
                raise
            except aiohttp.WSServerHandshakeError as exc:
                if exc.status == 401:
                    self._set_connected(False)
                    self._fail_pending_rpcs("Unauthorized (401)")
                    await asyncio.sleep(AGENT_RECONNECT_MAX_SECONDS)
                    continue
            except (aiohttp.ClientError, TimeoutError, OSError):
                pass
            finally:
                self._ws = None
                self._set_connected(False)
                self._fail_pending_rpcs("Agent WebSocket disconnected")

            if self._stopping:
                break
            max_backoff = (
                AGENT_RECONNECT_ON_MAX_SECONDS if self._tv_awake else AGENT_RECONNECT_MAX_SECONDS
            )
            sleep_for = min(backoff, max_backoff)
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=sleep_for)
                backoff = AGENT_RECONNECT_MIN_SECONDS
            except TimeoutError:
                backoff = min(backoff * 2.0, max_backoff)

    async def _handle_text(self, raw_text: str) -> None:
        try:
            payload = json.loads(raw_text)
        except ValueError:
            return
        if not isinstance(payload, dict):
            return

        if payload.get("type") == "rpc_result":
            req_id = payload.get("id")
            fut = self._pending_rpc.pop(str(req_id), None) if req_id is not None else None
            if fut is not None and not fut.done():
                if payload.get("ok"):
                    fut.set_result(payload.get("result") or {})
                else:
                    fut.set_exception(TizenAgentError(str(payload.get("error") or "RPC failed")))
            return

        if self._on_event is not None:
            res = self._on_event(payload)
            if asyncio.iscoroutine(res):
                await res

    async def async_call(
        self,
        cmd: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = 5.0,
    ) -> dict[str, Any]:
        """Send an RPC command over the active WebSocket connection."""
        if self._ws is None or self._ws.closed:
            raise TizenAgentError("On-TV Agent WebSocket is not connected")
        req_id = uuid.uuid4().hex[:12]
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending_rpc[req_id] = fut
        try:
            await self._ws.send_json({"id": req_id, "cmd": cmd, "params": params or {}})
            return await asyncio.wait_for(fut, timeout=timeout)
        except TimeoutError as exc:
            self._pending_rpc.pop(req_id, None)
            raise TizenAgentError(f"RPC '{cmd}' timed out") from exc
        except (aiohttp.ClientError, OSError) as exc:
            self._pending_rpc.pop(req_id, None)
            raise TizenAgentError(f"RPC '{cmd}' failed: {exc}") from exc

    async def async_list_apps(self) -> list[AppInfo]:
        res = await self.async_call("list_apps")
        return [AppInfo.from_dict(item) for item in res.get("apps", []) if isinstance(item, dict)]

    async def async_launch_app(
        self,
        app_id: str,
        *,
        app_control_data: list[dict[str, Any]] | None = None,
        uri: str | None = None,
        operation: str | None = None,
    ) -> None:
        params: dict[str, Any] = {"app_id": app_id}
        if app_control_data:
            params["app_control_data"] = app_control_data
        if uri:
            params["uri"] = uri
        if operation:
            params["operation"] = operation
        await self.async_call("launch_app", params)

    async def async_probe_interrupts(self) -> dict[str, Any]:
        """Inspect /proc/interrupts playback telemetry from the On-TV Agent."""
        return await self.async_call("probe_interrupts")

    async def async_set_store_apps(self, apps: list[dict[str, Any]]) -> int:
        """Push Samsung Store numeric appId mappings (from :8002) to the On-TV Agent."""
        res = await self.async_call("set_store_apps", {"apps": apps})
        return int(res.get("mapped") or 0)

    async def async_kill_app(self, app_id: str) -> int:
        res = await self.async_call("kill_app", {"app_id": app_id})
        return int(res.get("killed_contexts") or 0)

    async def async_show_display(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Show a full-screen alert message or live camera grid in the On-TV Agent UI."""
        return await self.async_call("show_display", payload, timeout=8.0)

    async def async_update_display(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Live-update an active alert message or camera caption in place."""
        return await self.async_call("update_display", payload, timeout=5.0)

    async def async_clear_display(self, *, reason: str = "cleared") -> dict[str, Any]:
        """Dismiss any active alert message or camera view on the TV."""
        return await self.async_call("clear_display", {"reason": reason}, timeout=5.0)
