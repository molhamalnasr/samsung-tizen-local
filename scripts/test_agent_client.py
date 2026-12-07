#!/usr/bin/env python3
"""CLI client to verify the On-TV Samsung Tizen Local Agent (:8765)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _bootstrap  # noqa: E402

_bootstrap.install_adapter_namespace()

from custom_components.samsung_tizen_local.adapters.tizen_agent import (  # noqa: E402
    TizenAgentClient,
)


async def run_client(args: argparse.Namespace) -> int:
    def on_event(ev: dict) -> None:
        print(f"[EVENT] {json.dumps(ev)}")

    client = TizenAgentClient(
        host=args.host,
        port=args.port,
        token=args.token,
        on_event=on_event,
    )
    try:
        health = await client.async_get_health()
        print("Health:", json.dumps(health, indent=2))

        state = await client.async_get_state()
        print("State:", json.dumps(state, indent=2))

        if args.listen_seconds > 0:
            await client.async_start()
            await asyncio.sleep(1.0)
            if client.connected:
                caps = await client.async_call("probe_capabilities")
                print("RPC probe_capabilities:", json.dumps(caps, indent=2))
                apps = await client.async_call("list_apps")
                print(f"RPC list_apps: {len(apps.get('apps', []))} apps")
            print(f"Listening for live WS events for {args.listen_seconds}s...")
            await asyncio.sleep(args.listen_seconds)
    finally:
        await client.async_stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Test On-TV Agent HTTP & WS endpoints")
    parser.add_argument("--host", required=True, help="TV IP address")
    parser.add_argument("--port", type=int, default=8765, help="Agent port (default 8765)")
    parser.add_argument("--token", required=True, help="Bearer token from config.local.json")
    parser.add_argument(
        "--listen-seconds", type=int, default=10, help="WS listen window in seconds"
    )
    args = parser.parse_args(argv)
    return asyncio.run(run_client(args))


if __name__ == "__main__":
    raise SystemExit(main())
