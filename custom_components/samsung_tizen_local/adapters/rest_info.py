"""Samsung TV local HTTP REST adapter (:8001/api/v2/)."""

from __future__ import annotations

from typing import Any

import aiohttp

from ..const import DEFAULT_REST_PORT
from ..models import PowerState


class SamsungRestInfoClient:
    """Reads device info / PowerState and optionally kick-starts apps via :8001."""

    def __init__(
        self,
        host: str,
        *,
        port: int = DEFAULT_REST_PORT,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._external_session = session

    async def async_get_device_info(self, *, timeout: float = 2.5) -> dict[str, Any] | None:
        """Fetch GET http://<host>:8001/api/v2/."""
        url = f"http://{self._host}:{self._port}/api/v2/"
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
                return data if isinstance(data, dict) else None
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return None
        finally:
            if own_session:
                await session.close()

    async def async_get_power_state(self, *, timeout: float = 2.5) -> PowerState:
        """Return normalized PowerState from :8001/api/v2/."""
        info = await self.async_get_device_info(timeout=timeout)
        if not info:
            return PowerState.OFF
        device = info.get("device") if isinstance(info.get("device"), dict) else {}
        raw = str(device.get("PowerState") or "").lower()
        if raw == "on":
            return PowerState.ON
        if raw == "standby":
            return PowerState.STANDBY
        return PowerState.ON

    async def async_kickstart_app(self, app_id: str, *, timeout: float = 3.0) -> bool:
        """Launch a Tizen app via POST http://<host>:8001/api/v2/applications/<app_id>.

        Some TVs open the app but answer late or never, so a reply timeout on an established
        connection counts as sent. Callers must not launch again in that case.
        """
        url = f"http://{self._host}:{self._port}/api/v2/applications/{app_id}"
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        client_timeout = aiohttp.ClientTimeout(
            total=None, connect=timeout, sock_connect=timeout, sock_read=timeout
        )
        try:
            async with session.post(url, timeout=client_timeout) as resp:
                return 200 <= resp.status < 300
        except aiohttp.ServerTimeoutError as exc:
            return isinstance(exc, aiohttp.SocketTimeoutError)
        except (aiohttp.ClientError, TimeoutError):
            return False
        finally:
            if own_session:
                await session.close()
