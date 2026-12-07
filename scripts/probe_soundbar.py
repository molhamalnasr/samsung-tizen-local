#!/usr/bin/env python3
"""Read-only Samsung soundbar discovery and local transport probe CLI."""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import sys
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
from custom_components.samsung_tizen_local.adapters.soundbar_discovery import (  # noqa: E402
    async_discover_soundbars,
    async_probe_soundbar_host,
)


async def run_probe(args: argparse.Namespace) -> int:
    """Run passive soundbar discovery and optional opt-in `:1516` pairing."""
    if args.discover:
        found = await async_discover_soundbars(known_hosts=args.host or None)
    else:
        found = []
        for host in args.host:
            sb = await async_probe_soundbar_host(host.strip())
            if sb is not None:
                found.append(sb)

    notes: list[str] = []
    for sb in found:
        if sb.power_state == "standby" and 1516 not in sb.open_ports:
            notes.append(
                f"{sb.model_number or sb.name} ({sb.host}) is currently in standby and "
                "port 1516 is closed; wake the soundbar and verify IP Control is enabled in "
                "SmartThings before pairing :1516."
            )

    payload: dict[str, Any] = {
        "discovered": [dataclasses.asdict(item) for item in found],
        "notes": notes,
    }

    if args.pair_ip_control and args.host:
        target_host = args.host[0].strip()
        matched = next((sb for sb in found if sb.host == target_host), None)
        if matched is None or 1516 not in matched.open_ports:
            payload["pair_error"] = (
                f"Port 1516 is not open on {target_host}; refusing pairing while inactive."
            )
        else:
            client = SamsungIPControlClient(target_host, port=1516)
            print(
                f"Requesting IP Control AccessToken on {target_host}:1516 "
                "— accept/confirm if prompted..."
            )
            token = await client.async_pair()
            payload["ip_control_paired_host"] = target_host
            payload["ip_control_token_preview"] = f"{token[:6]}...({len(token)} chars)"

    print(json.dumps(payload, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Discover and probe local Samsung soundbars")
    parser.add_argument(
        "--host",
        action="append",
        default=[],
        help="Soundbar IP address (repeatable, e.g. --host 192.168.1.101)",
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help="Also run local L2 SSDP discovery (requires same subnet as soundbar)",
    )
    parser.add_argument(
        "--pair-ip-control",
        action="store_true",
        help="Explicit opt-in: trigger createAccessToken on :1516 if open",
    )
    args = parser.parse_args(argv)
    if not args.discover and not args.host:
        parser.error("Provide at least one --host or pass --discover")
    return asyncio.run(run_probe(args))


if __name__ == "__main__":
    raise SystemExit(main())
