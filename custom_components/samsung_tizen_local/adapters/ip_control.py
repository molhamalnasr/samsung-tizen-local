"""Samsung Consumer IP Control (JSON-RPC 2.0 over HTTPS :1515 / :1516) client."""

from __future__ import annotations

import asyncio
import http.client
import json
import ssl
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import Any

from ..const import DEFAULT_IP_CONTROL_PORT_2020PLUS, SPEAKER_SELECT_OPTIONS

JSONRPC_VERSION = "2.0"
CMD_TIMEOUT = 5.0
PAIR_TIMEOUT = 35.0
SLOW_FAILURE_SECONDS = 1.0
UNREACHABLE_BACKOFF_SECONDS = 10.0
LIST_RESULT_KEY = "_list_result"

ERROR_UNKNOWN = -32000
ERROR_NOT_SUPPORTED_MODEL = -32001
ERROR_FAILED = -32002
ERROR_INVALID_OP = -32003
ERROR_UNAUTHORIZED = -32010
ERROR_METHOD_NOT_FOUND = -32601
ERROR_PARSE_STALE_TOKEN = -32700

_PRIORITY_REQUEST: ContextVar[bool] = ContextVar("stl_ip_priority_request", default=False)


class IPControlError(Exception):
    """Base error for Samsung IP Control failures."""

    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class IPControlAuthError(IPControlError):
    """Missing, rejected, or stale AccessToken."""


class IPControlUnsupportedError(IPControlError):
    """Method unsupported on this TV model (-32001) or current state (-32601)."""

    def __init__(self, message: str, *, code: int | None = None, permanent: bool = False) -> None:
        super().__init__(message, code=code)
        self.permanent = permanent


class IPControlModeLockedError(IPControlError):
    """Operation rejected in current TV/mode state (-32002 / -32003)."""


class IPControlTransportError(IPControlError):
    """Network or TLS transport error reaching the TV."""


def resolve_speaker_select_option(value: str, external_devices: dict[str, str]) -> str:
    """Resolve raw speakerSelect values/IDs into a normalized public display name."""
    for name, device_id in external_devices.items():
        if value == device_id:
            return name
    public_options = {option.casefold(): option for option in SPEAKER_SELECT_OPTIONS}
    return public_options.get(value.casefold(), value)


@contextmanager
def priority_requests() -> Iterator[None]:
    """Mark operations in this block so they jump ahead of background polls."""
    token = _PRIORITY_REQUEST.set(True)
    try:
        yield
    finally:
        _PRIORITY_REQUEST.reset(token)


class _HostGate:
    """Two-class priority gate serializing requests per TV host."""

    def __init__(self) -> None:
        self._busy = False
        self._waiters: list[tuple[int, int, asyncio.Future[None]]] = []
        self._arrivals = 0

    @asynccontextmanager
    async def acquire(self, *, priority: bool = False) -> AsyncIterator[None]:
        if self._busy:
            self._arrivals += 1
            waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            entry = (0 if priority else 1, self._arrivals, waiter)
            self._waiters.append(entry)
            try:
                await waiter
            except asyncio.CancelledError:
                if entry in self._waiters:
                    self._waiters.remove(entry)
                elif waiter.done() and not waiter.cancelled():
                    self._wake_next()
                raise
        else:
            self._busy = True
        try:
            yield
        finally:
            self._wake_next()

    def _wake_next(self) -> None:
        while self._waiters:
            self._waiters.sort(key=lambda entry: (entry[0], entry[1]))
            waiter = self._waiters.pop(0)[2]
            if not waiter.done():
                waiter.set_result(None)
                return
        self._busy = False


_HOST_LOCKS: dict[tuple[int, str], _HostGate] = {}
_UNREACHABLE_UNTIL: dict[tuple[str, int], float] = {}


def _get_host_gate(host: str) -> _HostGate:
    loop_id = id(asyncio.get_running_loop())
    key = (loop_id, host)
    gate = _HOST_LOCKS.get(key)
    if gate is None:
        gate = _HostGate()
        _HOST_LOCKS[key] = gate
    return gate


def _build_ssl_context(legacy_seclevel: bool) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if legacy_seclevel:
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    return ctx


def _is_weak_dh_error(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return "dh key too small" in msg or "dh_key_too_small" in msg or "handshake" in msg


class SamsungIPControlClient:
    """Async client for Samsung Consumer IP Control JSON-RPC 2.0 (:1515 / :1516)."""

    def __init__(
        self,
        host: str,
        *,
        port: int = DEFAULT_IP_CONTROL_PORT_2020PLUS,
        token: str | None = None,
        tls_legacy_fallback: bool = True,
    ) -> None:
        self._host = host
        self._port = port
        self._token = token
        self._tls_legacy_fallback = tls_legacy_fallback
        self._use_legacy_tls = False
        self._ctx_default: ssl.SSLContext | None = None
        self._ctx_legacy: ssl.SSLContext | None = None

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @property
    def token(self) -> str | None:
        return self._token

    def set_token(self, token: str | None) -> None:
        self._token = token

    def clear_unreachable_backoff(self) -> None:
        """Clear any temporary slow-failure backoff so IP Control can retry at once."""
        _UNREACHABLE_UNTIL.pop((self._host, self._port), None)

    async def async_pair(self, *, timeout: float = PAIR_TIMEOUT) -> str:
        """Trigger createAccessToken (TV displays Allow popup) and store token."""
        with priority_requests():
            result = await self._async_request(
                "createAccessToken", params=None, include_token=False, timeout=timeout
            )
        token = result.get("AccessToken")
        if not isinstance(token, str) or not token:
            raise IPControlError(f"Missing AccessToken in response: {result!r}")
        self._token = token
        return token

    async def async_get_power_state(self, *, timeout: float = CMD_TIMEOUT) -> str:
        result = await self._async_request("powerControl", timeout=timeout)
        return str(result.get("power") or "unknown")

    async def async_power_on(self) -> str:
        with priority_requests():
            result = await self._async_request("powerControl", {"power": "powerOn"})
        return str(result.get("power") or "unknown")

    async def async_power_off(self) -> str:
        with priority_requests():
            result = await self._async_request("powerControl", {"power": "powerOff"})
        return str(result.get("power") or "unknown")

    async def async_reboot(self) -> str:
        with priority_requests():
            result = await self._async_request("powerControl", {"power": "reboot"})
        return str(result.get("power") or "unknown")

    async def async_get_tv_states(self, *, timeout: float = CMD_TIMEOUT) -> dict[str, Any]:
        return await self._async_request("getTVStates", timeout=timeout)

    async def async_get_volume(self) -> int:
        result = await self._async_request("directVolumeControl")
        return self._parse_volume(result)

    async def async_set_volume(self, volume: int) -> int:
        level = int(volume)
        if not 0 <= level <= 100:
            raise IPControlError(f"Volume must be 0..100, got {level}")
        with priority_requests():
            result = await self._async_request("directVolumeControl", {"volume": level})
        return self._parse_volume(result, fallback=level)

    async def async_volume_up(self) -> None:
        with priority_requests():
            await self._async_request("volumeUpDnControl", {"control": "volumeUp"})

    async def async_volume_down(self) -> None:
        with priority_requests():
            await self._async_request("volumeUpDnControl", {"control": "volumeDn"})

    async def async_get_mute(self) -> bool:
        result = await self._async_request("muteControl")
        val = result.get("mute")
        if val not in ("muteOn", "muteOff"):
            raise IPControlError(f"Unexpected mute response: {result!r}")
        return val == "muteOn"

    async def async_set_mute(self, mute: bool) -> bool:
        target = "muteOn" if mute else "muteOff"
        with priority_requests():
            result = await self._async_request("muteControl", {"mute": target})
        val = result.get("mute", target)
        if val not in ("muteOn", "muteOff"):
            raise IPControlError(f"Unexpected mute response: {result!r}")
        return val == "muteOn"

    async def async_set_input_source(self, source: str) -> str:
        with priority_requests():
            result = await self._async_request("inputSourceControl", {"inputSource": source})
        return str(result.get("inputSource") or source)

    async def async_send_key(self, remote_key: str) -> None:
        with priority_requests():
            await self._async_request("remoteKeyControl", {"remoteKey": remote_key})

    async def async_get_speaker_select(self) -> str:
        """Return active audio output ('Internal', 'AudioOut/Optical', device ID, etc.)."""
        result = await self._async_request("speakerSelectControl")
        value = result.get("speakerSelect")
        if not isinstance(value, str) or not value:
            states = await self.async_get_tv_states()
            value = states.get("speakerSelect")
        if not isinstance(value, str) or not value:
            raise IPControlError(
                f"No speakerSelect in speakerSelectControl or getTVStates: {result!r}"
            )
        return value

    async def async_set_speaker_select(self, value: str) -> str:
        """Switch TV audio output to a public speakerSelectControl target."""
        if value not in SPEAKER_SELECT_OPTIONS:
            raise IPControlError(
                f"speakerSelect must be one of {', '.join(SPEAKER_SELECT_OPTIONS)}"
            )
        with priority_requests():
            result = await self._async_request("speakerSelectControl", {"speakerSelect": value})
        return str(result.get("speakerSelect") or value)

    async def async_get_external_speakers(self) -> list[dict[str, str]]:
        """Return currently reachable external audio devices as [{deviceName, deviceId}]."""
        result = await self._async_request("externalSpeakerControl")
        devices = result.get(LIST_RESULT_KEY, [])
        if not isinstance(devices, list):
            return []
        return [
            {
                "deviceName": str(dev["deviceName"]),
                "deviceId": str(dev["deviceId"]),
            }
            for dev in devices
            if isinstance(dev, dict) and dev.get("deviceName") and dev.get("deviceId")
        ]

    async def async_set_external_speaker(self, name: str, device_id: str) -> None:
        """Route TV audio to a specific external device returned by externalSpeakerControl."""
        with priority_requests():
            await self._async_request(
                "externalSpeakerControl",
                {"deviceName": name, "deviceId": device_id},
            )

    async def async_get_picture_mode(self) -> str:
        """Return the current picture mode via pictureModeControl."""
        result = await self._async_request("pictureModeControl")
        return self._parse_str_field(result, "pictureMode", "pictureModeControl")

    async def async_set_picture_mode(self, mode: str) -> str:
        """Set the TV picture mode via pictureModeControl."""
        with priority_requests():
            result = await self._async_request("pictureModeControl", {"pictureMode": mode})
        return str(result.get("pictureMode") or mode)

    async def async_get_sound_mode(self) -> str:
        """Return the current sound mode via soundModeControl."""
        result = await self._async_request("soundModeControl")
        return self._parse_str_field(result, "soundMode", "soundModeControl")

    async def async_set_sound_mode(self, mode: str) -> str:
        """Set the TV sound mode via soundModeControl."""
        with priority_requests():
            result = await self._async_request("soundModeControl", {"soundMode": mode})
        return str(result.get("soundMode") or mode)

    async def async_get_video_states(self) -> dict[str, Any]:
        """Return the TV's read-only picture-level snapshot (contrast, sharpness, etc.)."""
        return await self._async_request("getVideoStates")

    async def async_get_device_information(self) -> dict[str, str]:
        """Return the TV's model, firmware version, and serial number."""
        result = await self._async_request("getDeviceInformation")
        model_id = result.get("modelID")
        if not isinstance(model_id, str):
            raise IPControlError(f"No modelID in getDeviceInformation response: {result!r}")
        return {
            "modelID": model_id,
            "FWVersion": str(result.get("FWVersion", "")),
            "serialNumber": str(result.get("serialNumber", "")),
        }

    def _parse_str_field(self, result: dict[str, Any], field: str, method: str) -> str:
        value = result.get(field)
        if not isinstance(value, str) or not value:
            raise IPControlError(f"Missing {field} in {method} response: {result!r}")
        return value

    def _parse_volume(self, result: dict[str, Any], *, fallback: int | None = None) -> int:
        raw = result.get("volume", fallback)
        try:
            level = int(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise IPControlError(f"Invalid volume response: {result!r}") from exc
        if not 0 <= level <= 100:
            raise IPControlError(f"Volume out of range: {level}")
        return level

    async def _async_request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        include_token: bool = True,
        timeout: float = CMD_TIMEOUT,
    ) -> dict[str, Any]:
        gate = _get_host_gate(self._host)
        priority = _PRIORITY_REQUEST.get()
        breaker_applies = params is None and include_token and not priority

        async with gate.acquire(priority=priority):
            if breaker_applies:
                self._check_circuit_breaker()
            started = time.monotonic()
            try:
                result = await asyncio.to_thread(
                    self._sync_request, method, params, include_token, timeout
                )
            except IPControlTransportError:
                if include_token and (time.monotonic() - started) >= SLOW_FAILURE_SECONDS:
                    _UNREACHABLE_UNTIL[(self._host, self._port)] = (
                        time.monotonic() + UNREACHABLE_BACKOFF_SECONDS
                    )
                raise
            except IPControlError:
                _UNREACHABLE_UNTIL.pop((self._host, self._port), None)
                raise
            _UNREACHABLE_UNTIL.pop((self._host, self._port), None)
            return result

    def _check_circuit_breaker(self) -> None:
        until = _UNREACHABLE_UNTIL.get((self._host, self._port))
        if until is not None and time.monotonic() < until:
            raise IPControlTransportError(
                f"IP Control {self._host}:{self._port} temporarily backed off after slow timeout"
            )

    def _get_ssl_context(self, legacy: bool) -> ssl.SSLContext:
        if legacy:
            if self._ctx_legacy is None:
                self._ctx_legacy = _build_ssl_context(True)
            return self._ctx_legacy
        if self._ctx_default is None:
            self._ctx_default = _build_ssl_context(False)
        return self._ctx_default

    def _sync_request(
        self,
        method: str,
        params: dict[str, Any] | None,
        include_token: bool,
        timeout: float,
    ) -> dict[str, Any]:
        if include_token and not self._token:
            raise IPControlAuthError("IP Control AccessToken is not configured")

        payload_dict: dict[str, Any] = {
            "jsonrpc": JSONRPC_VERSION,
            "id": 1,
            "method": method,
        }
        if include_token:
            req_params = dict(params or {})
            req_params["AccessToken"] = self._token
            payload_dict["params"] = req_params
        elif params is not None:
            payload_dict["params"] = params

        body = json.dumps(payload_dict)
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

        try:
            raw_text = self._post_once(body, headers, timeout, self._use_legacy_tls)
        except ssl.SSLError as exc:
            if self._tls_legacy_fallback and not self._use_legacy_tls and _is_weak_dh_error(exc):
                self._use_legacy_tls = True
                try:
                    raw_text = self._post_once(body, headers, timeout, True)
                except (OSError, ssl.SSLError, http.client.HTTPException) as exc2:
                    raise IPControlTransportError(f"TLS/HTTP failure: {exc2}") from exc2
            else:
                raise IPControlTransportError(f"TLS failure: {exc}") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise IPControlTransportError(f"Transport failure: {exc}") from exc

        try:
            parsed = json.loads(raw_text)
        except ValueError as exc:
            raise IPControlError(f"Invalid JSON from IP Control: {raw_text!r}") from exc

        if not isinstance(parsed, dict):
            raise IPControlError(f"Unexpected JSON-RPC payload type: {type(parsed).__name__}")

        if "error" in parsed or ("code" in parsed and "result" not in parsed):
            err = parsed.get("error") if isinstance(parsed.get("error"), dict) else parsed
            code = err.get("code")
            msg = str(err.get("message") or "Unknown IP Control error")
            if code == ERROR_UNAUTHORIZED or (code == ERROR_PARSE_STALE_TOKEN and include_token):
                raise IPControlAuthError(msg, code=code)
            if code == ERROR_NOT_SUPPORTED_MODEL:
                raise IPControlUnsupportedError(msg, code=code, permanent=True)
            if code == ERROR_METHOD_NOT_FOUND:
                raise IPControlUnsupportedError(msg, code=code, permanent=False)
            if code in (ERROR_FAILED, ERROR_INVALID_OP):
                raise IPControlModeLockedError(msg, code=code)
            raise IPControlError(msg, code=code)

        result = parsed.get("result")
        if isinstance(result, dict):
            return result
        if isinstance(result, list):
            return {"_list_result": result}
        if result is None:
            return {}
        return {"value": result}

    def _post_once(
        self,
        body: str,
        headers: dict[str, str],
        timeout: float,
        legacy_tls: bool,
    ) -> str:
        conn = http.client.HTTPSConnection(
            self._host,
            self._port,
            timeout=timeout,
            context=self._get_ssl_context(legacy_tls),
        )
        try:
            conn.request("POST", "/", body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read().decode("utf-8", errors="replace")
            if resp.status >= 400:
                raise IPControlError(f"HTTP {resp.status} {resp.reason}: {data}")
            return data
        finally:
            conn.close()
