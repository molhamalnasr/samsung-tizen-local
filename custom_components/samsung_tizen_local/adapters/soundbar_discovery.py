"""Local LAN discovery and non-destructive classification for Samsung soundbars."""

from __future__ import annotations

import asyncio
import contextlib
import re
import socket
from typing import Any

import aiohttp

from ..models import DiscoveredSoundbar

SOUNDBAR_PROBE_PORTS = (1516, 1515, 8001, 8002, 8008, 8080, 10001, 56001, 55001)
SSDP_ADDR = ("239.255.255.250", 1900)
_SPK_NAME_RE = re.compile(r"<spkname>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</spkname>", re.IGNORECASE)
_SOUNDBAR_MODEL_TOKENS = ("AISPK", "SOUNDBAR", "MT8532")


def is_samsung_soundbar_rest_info(info: dict[str, Any] | None) -> bool:
    """Return True if `:8001/api/v2/` metadata identifies a Samsung soundbar."""
    if not isinstance(info, dict):
        return False
    device = info.get("device") if isinstance(info.get("device"), dict) else info

    model_number = str(device.get("ModelNumber") or "").strip().upper()
    if model_number.startswith("HW-"):
        return True

    model_code = str(device.get("model") or "").strip().upper()
    if any(token in model_code for token in _SOUNDBAR_MODEL_TOKENS):
        return True

    friendly = str(device.get("name") or info.get("name") or "").lower()
    return "soundbar" in friendly


def classify_soundbar_protocol(
    open_ports: list[int], is_tizen_soundbar: bool, has_cast: bool
) -> str:
    """Classify the best available local control transport for a soundbar."""
    port_set = set(open_ports)
    if 1516 in port_set:
        return "ip_control_1516"
    if 56001 in port_set or 55001 in port_set:
        return "wam_56001"
    if is_tizen_soundbar and (8001 in port_set or 8002 in port_set):
        return "tizen_msf"
    if has_cast:
        return "cast_upnp"
    return "unknown"


async def _check_tcp_port(host: str, port: int, timeout: float) -> bool:
    try:
        conn = asyncio.open_connection(host, port)
        _, writer = await asyncio.wait_for(conn, timeout=timeout)
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        return True
    except (OSError, TimeoutError):
        return False


async def _fetch_json(
    session: aiohttp.ClientSession, url: str, timeout: float
) -> dict[str, Any] | None:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status != 200:
                return None
            data = await resp.json(content_type=None)
            return data if isinstance(data, dict) else None
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return None


async def _fetch_wam_name(
    session: aiohttp.ClientSession, host: str, port: int, timeout: float
) -> str | None:
    url = f"http://{host}:{port}/UIC?cmd=%3Cname%3EGetSpkName%3C/name%3E"
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
            if resp.status != 200:
                return None
            body = await resp.text(errors="replace")
            match = _SPK_NAME_RE.search(body)
            return match.group(1).strip() if match else None
    except (aiohttp.ClientError, TimeoutError):
        return None


async def async_probe_soundbar_host(
    host: str,
    *,
    session: aiohttp.ClientSession | None = None,
    timeout: float = 2.0,
    port_overrides: dict[int, int] | None = None,
) -> DiscoveredSoundbar | None:
    """Probe a candidate host passively to determine if it is a Samsung soundbar."""
    port_map = {p: (port_overrides or {}).get(p, p) for p in SOUNDBAR_PROBE_PORTS}
    checks = await asyncio.gather(
        *(_check_tcp_port(host, actual, timeout) for actual in port_map.values())
    )
    open_ports = [
        logical for logical, is_open in zip(port_map.keys(), checks, strict=True) if is_open
    ]
    if not open_ports:
        return None

    own_session = session is None
    client = session or aiohttp.ClientSession()
    try:
        rest_info: dict[str, Any] | None = None
        if 8001 in open_ports:
            rest_info = await _fetch_json(
                client, f"http://{host}:{port_map[8001]}/api/v2/", timeout
            )

        eureka: dict[str, Any] | None = None
        if 8008 in open_ports:
            eureka = await _fetch_json(
                client, f"http://{host}:{port_map[8008]}/setup/eureka_info", timeout
            )

        wam_name: str | None = None
        for wam_port in (56001, 55001):
            if wam_port in open_ports:
                wam_name = await _fetch_wam_name(client, host, port_map[wam_port], timeout)
                if wam_name:
                    break
    finally:
        if own_session:
            await client.close()

    is_tizen_sb = is_samsung_soundbar_rest_info(rest_info)
    has_cast = isinstance(eureka, dict)
    is_cast_sb = has_cast and "soundbar" in str(eureka.get("name") or "").lower()
    if not (is_tizen_sb or wam_name or is_cast_sb):
        return None

    device = (
        rest_info.get("device")
        if isinstance(rest_info, dict) and isinstance(rest_info.get("device"), dict)
        else {}
    )
    name = str(
        device.get("name")
        or (rest_info or {}).get("name")
        or wam_name
        or (eureka or {}).get("name")
        or "Samsung Soundbar"
    )
    return DiscoveredSoundbar(
        host=host,
        name=name,
        model=str(device.get("model") or ""),
        model_number=str(device.get("ModelNumber") or ""),
        mac=str(device.get("wifiMac") or (eureka or {}).get("mac_address") or ""),
        firmware=str(device.get("firmwareVersion") or ""),
        power_state=str(device.get("PowerState") or "unknown").lower(),
        udn=str(device.get("duid") or device.get("udn") or (rest_info or {}).get("id") or ""),
        protocol=classify_soundbar_protocol(open_ports, is_tizen_sb, has_cast),
        open_ports=open_ports,
    )


def _ssdp_msearch_sync(timeout: float) -> list[str]:
    msg = (
        "M-SEARCH * HTTP/1.1\r\n"
        f"HOST: {SSDP_ADDR[0]}:{SSDP_ADDR[1]}\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 2\r\n"
        "ST: ssdp:all\r\n\r\n"
    ).encode("ascii")
    candidates: set[str] = set()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(0.4)
        sock.sendto(msg, SSDP_ADDR)
        loop_deadline = timeout
        elapsed = 0.0
        while elapsed < loop_deadline:
            try:
                data, (sender_ip, _) = sock.recvfrom(4096)
            except TimeoutError:
                elapsed += 0.4
                continue
            except OSError:
                break
            text = data.decode("utf-8", errors="ignore").lower()
            if any(marker in text for marker in ("samsung", "mediarenderer", "dial")):
                candidates.add(sender_ip)
    finally:
        sock.close()
    return sorted(candidates)


async def async_discover_ssdp_soundbars(timeout: float = 2.5) -> list[str]:
    """Discover candidate Samsung/MediaRenderer hosts on the local L2 subnet via SSDP."""
    return await asyncio.to_thread(_ssdp_msearch_sync, timeout)


async def async_discover_soundbars(
    known_hosts: list[str] | None = None,
    *,
    session: aiohttp.ClientSession | None = None,
    ssdp_timeout: float = 2.5,
) -> list[DiscoveredSoundbar]:
    """Merge SSDP discovery and explicit hosts, returning verified Samsung soundbars."""
    candidates: set[str] = set()
    if ssdp_timeout > 0:
        with contextlib.suppress(OSError):
            candidates.update(await async_discover_ssdp_soundbars(timeout=ssdp_timeout))
    for host in known_hosts or ():
        clean = host.strip()
        if clean:
            candidates.add(clean)
    if not candidates:
        return []

    own_session = session is None
    client = session or aiohttp.ClientSession()
    try:
        results = await asyncio.gather(
            *(async_probe_soundbar_host(host, session=client) for host in sorted(candidates))
        )
    finally:
        if own_session:
            await client.close()

    by_host: dict[str, DiscoveredSoundbar] = {}
    for item in results:
        if item is not None:
            by_host[item.host] = item
    return [by_host[h] for h in sorted(by_host)]
