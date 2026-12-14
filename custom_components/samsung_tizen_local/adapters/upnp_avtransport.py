"""UPnP AVTransport (:9197) SOAP adapter for local media and TTS casting."""

from __future__ import annotations

import contextlib
import mimetypes
import re
from xml.sax.saxutils import escape

import aiohttp

from ..const import DEFAULT_UPNP_PORT

_AVT_SERVICE = "urn:schemas-upnp-org:service:AVTransport:1"
_TRANSPORT_STATE_RE = re.compile(r"<CurrentTransportState>([^<]+)</CurrentTransportState>")


class UpnpAVTransportError(Exception):
    """Error sending UPnP AVTransport commands to the Samsung TV."""


def resolve_mime_and_upnp_class(media_type: str, url: str) -> tuple[str, str]:
    """Return (mime_type, upnp_class) suitable for Samsung DLNA DIDL-Lite."""
    norm = (media_type or "").strip().lower()
    mime = norm if "/" in norm else ""
    if not mime:
        guessed, _ = mimetypes.guess_type(url.split("?", 1)[0])
        if guessed:
            mime = guessed.lower()

    if mime.startswith("image/") or norm == "image":
        return (mime or "image/jpeg", "object.item.imageItem.photo")
    if mime.startswith("video/") or norm in ("video", "movie", "tvshow", "episode"):
        return (mime or "video/mp4", "object.item.videoItem")
    return (mime or "audio/mpeg", "object.item.audioItem.musicTrack")


def build_didl_lite(url: str, *, mime_type: str = "", title: str = "Home Assistant") -> str:
    """Build a minimal DIDL-Lite XML payload accepted by Samsung Tizen DMR."""
    mime, upnp_class = resolve_mime_and_upnp_class(mime_type, url)
    safe_title = escape(title or "Home Assistant")
    safe_url = escape(url, {'"': "&quot;"})
    safe_proto = escape(f"http-get:*:{mime}:*", {'"': "&quot;"})
    return (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
        '<item id="0" parentID="-1" restricted="1">'
        f"<dc:title>{safe_title}</dc:title>"
        f"<upnp:class>{upnp_class}</upnp:class>"
        f'<res protocolInfo="{safe_proto}">{safe_url}</res>'
        "</item>"
        "</DIDL-Lite>"
    )


class UpnpAVTransportClient:
    """Async SOAP client for Samsung UPnP AVTransport:1 (:9197)."""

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

    async def _soap_call(self, action: str, inner_xml: str, *, timeout: float = 5.0) -> str:
        url = f"http://{self._host}:{self._port}/upnp/control/AVTransport1"
        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
            f"<s:Body>{inner_xml}</s:Body></s:Envelope>"
        )
        headers = {
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPACTION": f'"{_AVT_SERVICE}#{action}"',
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
                    raise UpnpAVTransportError(
                        f"UPnP AVTransport {action} failed HTTP {resp.status}"
                    )
                return text
        except UpnpAVTransportError:
            raise
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            raise UpnpAVTransportError(f"UPnP AVTransport {action} transport error: {exc}") from exc
        finally:
            if own_session:
                await session.close()

    async def async_set_av_transport_uri(
        self,
        url: str,
        *,
        mime_type: str = "",
        title: str = "Home Assistant",
    ) -> None:
        didl = build_didl_lite(url, mime_type=mime_type, title=title)
        safe_uri = escape(url)
        safe_meta = escape(didl)
        xml = (
            f'<u:SetAVTransportURI xmlns:u="{_AVT_SERVICE}">'
            "<InstanceID>0</InstanceID>"
            f"<CurrentURI>{safe_uri}</CurrentURI>"
            f"<CurrentURIMetaData>{safe_meta}</CurrentURIMetaData>"
            "</u:SetAVTransportURI>"
        )
        await self._soap_call("SetAVTransportURI", xml)

    async def async_play(self) -> None:
        xml = (
            f'<u:Play xmlns:u="{_AVT_SERVICE}"><InstanceID>0</InstanceID><Speed>1</Speed></u:Play>'
        )
        await self._soap_call("Play", xml)

    async def async_stop(self) -> None:
        xml = f'<u:Stop xmlns:u="{_AVT_SERVICE}"><InstanceID>0</InstanceID></u:Stop>'
        await self._soap_call("Stop", xml)

    async def async_get_transport_state(self) -> str:
        xml = (
            f'<u:GetTransportInfo xmlns:u="{_AVT_SERVICE}">'
            "<InstanceID>0</InstanceID>"
            "</u:GetTransportInfo>"
        )
        resp = await self._soap_call("GetTransportInfo", xml)
        match = _TRANSPORT_STATE_RE.search(resp)
        return match.group(1).strip().upper() if match else "UNKNOWN"

    async def async_play_url(
        self,
        url: str,
        *,
        mime_type: str = "",
        title: str = "Home Assistant",
        autoplay: bool = True,
    ) -> None:
        """Queue and optionally start playback of a local HTTP media/TTS URL."""
        with contextlib.suppress(UpnpAVTransportError):
            await self.async_stop()
        await self.async_set_av_transport_uri(url, mime_type=mime_type, title=title)
        if autoplay:
            await self.async_play()
