"""Wake-on-LAN UDP magic packet adapter."""

from __future__ import annotations

import asyncio
import re
import socket

_MAC_CLEAN_RE = re.compile(r"[^0-9a-fA-F]")


def build_magic_packet(mac_address: str) -> bytes:
    """Build a 102-byte Wake-on-LAN magic packet."""
    hex_mac = _MAC_CLEAN_RE.sub("", mac_address)
    if len(hex_mac) != 12:
        raise ValueError(f"Invalid MAC address: {mac_address!r}")
    mac_bytes = bytes.fromhex(hex_mac)
    return b"\xff" * 6 + mac_bytes * 16


def send_wol_sync(mac_address: str, broadcast_ip: str = "255.255.255.255", port: int = 9) -> None:
    """Send a UDP Wake-on-LAN packet using stdlib sockets."""
    packet = build_magic_packet(mac_address)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (broadcast_ip, port))
    finally:
        sock.close()


async def async_send_wol(
    mac_address: str,
    broadcast_ip: str = "255.255.255.255",
    port: int = 9,
) -> None:
    """Asynchronously send a Wake-on-LAN packet."""
    await asyncio.to_thread(send_wol_sync, mac_address, broadcast_ip, port)
