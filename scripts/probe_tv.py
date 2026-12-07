#!/usr/bin/env python3
"""Read-only Samsung TV probe and explicit opt-in interactive pairing CLI."""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _bootstrap  # noqa: E402

_bootstrap.install_adapter_namespace()

from custom_components.samsung_tizen_local.adapters.ip_control import (  # noqa: E402
    SamsungIPControlClient,
)
from custom_components.samsung_tizen_local.adapters.ws_remote import (  # noqa: E402
    SamsungWSRemoteClient,
)
from custom_components.samsung_tizen_local.profiles import detect_profile  # noqa: E402


def check_ports(host: str, ports: list[int]) -> dict[int, bool]:
    results: dict[int, bool] = {}
    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1.5)
        try:
            results[port] = sock.connect_ex((host, port)) == 0
        finally:
            sock.close()
    return results


def fetch_rest_info(host: str) -> dict[str, object] | None:
    try:
        with urllib.request.urlopen(f"http://{host}:8001/api/v2/", timeout=3.0) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return None


async def run_probe(args: argparse.Namespace) -> int:
    ports = [8001, 8002, 1515, 1516, 9197, 8765, 26101, 26201]
    port_status = check_ports(args.host, ports)
    rest_info = fetch_rest_info(args.host)
    profile = detect_profile(rest_info)

    summary: dict[str, object] = {
        "host": args.host,
        "ports": {str(k): ("open" if v else "closed") for k, v in port_status.items()},
        "detected_profile": profile.profile_id,
        "recommended_ip_control_port": profile.ip_control_port,
        "rest_device": (rest_info or {}).get("device") if rest_info else None,
    }

    if args.pair_ip_control or args.probe_settings:
        ipc_port = args.ip_port or (1515 if port_status.get(1515) else 1516)
        client = SamsungIPControlClient(args.host, port=ipc_port, token=args.ip_token)
        if args.pair_ip_control and not args.ip_token:
            print(
                f"Requesting IP Control AccessToken on {args.host}:{ipc_port}"
                " — accept the prompt on TV..."
            )
            token = await client.async_pair()
            summary["ip_control_paired_port"] = ipc_port
            summary["ip_control_token_preview"] = f"{token[:6]}...({len(token)} chars)"

        probes: dict[str, Any] = {
            "power": client.async_get_power_state,
            "tv_states": client.async_get_tv_states,
            "volume": client.async_get_volume,
            "mute": client.async_get_mute,
        }
        if args.probe_settings:
            probes.update(
                {
                    "speaker_select": client.async_get_speaker_select,
                    "external_speakers": client.async_get_external_speakers,
                    "picture_mode": client.async_get_picture_mode,
                    "sound_mode": client.async_get_sound_mode,
                    "video_states": client.async_get_video_states,
                    "device_information": client.async_get_device_information,
                }
            )
        for key, coro_fn in probes.items():
            try:
                summary[f"ip_control_{key}"] = await coro_fn()
            except Exception as exc:  # noqa: BLE001
                summary[f"ip_control_{key}_error"] = repr(exc)

    if args.pair_ws:
        ws_client = SamsungWSRemoteClient(args.host, port=8002, name="SamsungTizenLocalProbe")
        print(f"Requesting WS Remote token on wss://{args.host}:8002 — accept the prompt on TV...")
        ws_token = await ws_client.async_pair()
        summary["ws_token_preview"] = (
            f"{ws_token[:6]}...({len(ws_token)} chars)" if ws_token else "(none returned)"
        )

    print(json.dumps(summary, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Probe Samsung TV local interfaces")
    parser.add_argument("--host", required=True, help="TV IP address (e.g. 192.168.1.100)")
    parser.add_argument(
        "--ip-port", type=int, default=None, help="Override IP Control port (1515 or 1516)"
    )
    parser.add_argument(
        "--ip-token",
        default=None,
        help="Existing IP Control AccessToken (avoids re-pairing when probing settings)",
    )
    parser.add_argument(
        "--probe-settings",
        action="store_true",
        help=(
            "Probe speakerSelectControl, externalSpeakerControl, soundModeControl,"
            " pictureModeControl"
        ),
    )
    parser.add_argument(
        "--pair-ip-control",
        action="store_true",
        help="Trigger interactive IP Control createAccessToken pairing on TV",
    )
    parser.add_argument(
        "--pair-ws",
        action="store_true",
        help="Trigger interactive WS :8002 pairing on TV",
    )
    args = parser.parse_args(argv)
    return asyncio.run(run_probe(args))


if __name__ == "__main__":
    raise SystemExit(main())
