"""UPnP RenderingControl (:9197) SOAP fallback adapter for volume and mute."""

from __future__ import annotations

import re

import aiohttp

from ..const import DEFAULT_UPNP_PORT

_VOLUME_RE = re.compile(r"<CurrentVolume>(\d+)</CurrentVolume>")
_MUTE_RE = re.compile(r"<CurrentMute>(\d+|true|false)</CurrentMute>", re.IGNORECASE)


class UpnpVolumeError(Exception):
    """Error querying or setting UPnP RenderingControl volume."""


class UpnpVolumeClient:
    """Async SOAP client for Samsung UPnP RenderingControl (:9197)."""

    def __init__(
        self,
        host: str,
        *,
        port: int = DEFAULT_UPNP_PORT,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._external_session = session

    async def _soap_call(self, action: str, inner_xml: str, *, timeout: float = 3.0) -> str:
        url = f"http://{self._host}:{self._port}/upnp/control/RenderingControl1"
        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
            f"<s:Body>{inner_xml}</s:Body></s:Envelope>"
        )
        headers = {
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPACTION": f'"urn:schemas-upnp-org:service:RenderingControl:1#{action}"',
        }
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            async with session.post(
                url,
                data=envelope.encode("utf-8"),
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise UpnpVolumeError(f"UPnP {action} failed HTTP {resp.status}: {text}")
                return text
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise UpnpVolumeError(f"UPnP {action} transport error: {exc}") from exc
        finally:
            if own_session:
                await session.close()

    async def async_get_volume(self) -> int:
        xml = (
            '<u:GetVolume xmlns:u="urn:schemas-upnp-org:service:RenderingControl:1">'
            "<InstanceID>0</InstanceID><Channel>Master</Channel></u:GetVolume>"
        )
        resp = await self._soap_call("GetVolume", xml)
        match = _VOLUME_RE.search(resp)
        if not match:
            raise UpnpVolumeError(f"CurrentVolume missing in response: {resp!r}")
        return max(0, min(100, int(match.group(1))))

    async def async_set_volume(self, volume: int) -> int:
        level = max(0, min(100, int(volume)))
        xml = (
            '<u:SetVolume xmlns:u="urn:schemas-upnp-org:service:RenderingControl:1">'
            f"<InstanceID>0</InstanceID><Channel>Master</Channel><DesiredVolume>{level}</DesiredVolume>"
            "</u:SetVolume>"
        )
        await self._soap_call("SetVolume", xml)
        return level

    async def async_get_mute(self) -> bool:
        xml = (
            '<u:GetMute xmlns:u="urn:schemas-upnp-org:service:RenderingControl:1">'
            "<InstanceID>0</InstanceID><Channel>Master</Channel></u:GetMute>"
        )
        resp = await self._soap_call("GetMute", xml)
        match = _MUTE_RE.search(resp)
        if not match:
            raise UpnpVolumeError(f"CurrentMute missing in response: {resp!r}")
        val = match.group(1).lower()
        return val in ("1", "true")

    async def async_set_mute(self, mute: bool) -> bool:
        target = 1 if mute else 0
        xml = (
            '<u:SetMute xmlns:u="urn:schemas-upnp-org:service:RenderingControl:1">'
            f"<InstanceID>0</InstanceID><Channel>Master</Channel><DesiredMute>{target}</DesiredMute>"
            "</u:SetMute>"
        )
        await self._soap_call("SetMute", xml)
        return mute
