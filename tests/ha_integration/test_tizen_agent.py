"""Tests for TizenAgentClient against an aiohttp HTTP/WS mock of :8765."""

from __future__ import annotations

import asyncio
import json

import pytest
from aiohttp import WSMsgType, web

from custom_components.samsung_tizen_local.adapters.tizen_agent import (
    TizenAgentAuthError,
    TizenAgentClient,
    TizenAgentPairError,
    async_pair_with_code,
)


@pytest.mark.asyncio
async def test_tizen_agent_http_ws_push_and_rpc() -> None:
    valid_token = "a" * 64
    events_received: list[dict] = []
    ws_clients: list[web.WebSocketResponse] = []

    def check_auth(request: web.Request) -> bool:
        return request.headers.get("Authorization") == f"Bearer {valid_token}"

    async def handle_health(request: web.Request) -> web.Response:
        if not check_auth(request):
            return web.json_response({"ok": False}, status=401)
        return web.json_response({"ok": True, "v": 1, "node": "v4.4.3"})

    async def handle_state(request: web.Request) -> web.Response:
        if not check_auth(request):
            return web.json_response({"ok": False}, status=401)
        return web.json_response({"ok": True, "v": 1, "power": "on", "foreground_app": None})

    async def handle_ws(request: web.Request) -> web.WebSocketResponse:
        if not check_auth(request):
            raise web.HTTPUnauthorized()
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        ws_clients.append(ws)
        await ws.send_json(
            {
                "v": 1,
                "type": "state_snapshot",
                "power": "on",
                "foreground_app": {"id": "11101200001", "name": "Netflix"},
                "running_apps": [],
            }
        )
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                req = json.loads(msg.data)
                if req.get("cmd") == "list_apps":
                    await ws.send_json(
                        {
                            "v": 1,
                            "type": "rpc_result",
                            "id": req["id"],
                            "ok": True,
                            "result": {
                                "apps": [
                                    {"id": "xvvl3S1TT1.TizenTubeStandalone", "name": "TizenTube"}
                                ]
                            },
                        }
                    )
                elif req.get("cmd") == "kill_app":
                    await ws.send_json(
                        {
                            "v": 1,
                            "type": "rpc_result",
                            "id": req["id"],
                            "ok": True,
                            "result": {"killed_contexts": 1},
                        }
                    )
        return ws

    app = web.Application()
    app.router.add_get("/health", handle_health)
    app.router.add_get("/state", handle_state)
    app.router.add_get("/ws", handle_ws)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    try:
        bad_client = TizenAgentClient("127.0.0.1", port=port, token="bad_token")
        with pytest.raises(TizenAgentAuthError):
            await bad_client.async_get_health()
        await bad_client.async_stop()

        client = TizenAgentClient(
            "127.0.0.1",
            port=port,
            token=valid_token,
            on_event=lambda ev: events_received.append(ev),
        )
        health = await client.async_get_health()
        assert health["ok"] is True

        await client.async_start()
        for _ in range(40):
            if client.connected and events_received:
                break
            await asyncio.sleep(0.05)

        assert client.connected is True
        assert events_received[0]["type"] == "state_snapshot"
        assert events_received[0]["foreground_app"]["name"] == "Netflix"

        apps = await client.async_list_apps()
        assert len(apps) == 1
        assert apps[0].app_id == "xvvl3S1TT1.TizenTubeStandalone"

        killed = await client.async_kill_app("11101200001")
        assert killed == 1

        # Simulate push event from TV
        await ws_clients[0].send_json(
            {
                "v": 1,
                "type": "app_changed",
                "foreground_app": {"id": "xvvl3S1TT1.TizenTubeStandalone", "name": "TizenTube"},
                "running_apps": [],
            }
        )
        await asyncio.sleep(0.05)
        assert events_received[-1]["foreground_app"]["name"] == "TizenTube"

        await client.async_stop()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_tizen_agent_trigger_reconnect_wakes_backoff() -> None:
    valid_token = "b" * 64

    async def handle_ws(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"v": 1, "type": "state_snapshot", "power": "on", "running_apps": []})
        async for _ in ws:
            pass
        return ws

    app = web.Application()
    app.router.add_get("/ws", handle_ws)
    runner = web.AppRunner(app)
    await runner.setup()

    # Reserve an unused ephemeral port so initial connect fails and enters backoff
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    client = TizenAgentClient("127.0.0.1", port=port, token=valid_token)
    try:
        await client.async_start()
        # Allow first connection attempt to fail and enter the 30s (off-state) backoff wait
        await asyncio.sleep(0.15)
        assert client.connected is False

        site = web.TCPSite(runner, "127.0.0.1", port)
        await site.start()

        # trigger_reconnect() must wake backoff immediately without waiting 30s
        client.set_tv_awake(True)
        client.trigger_reconnect()
        for _ in range(30):
            if client.connected:
                break
            await asyncio.sleep(0.05)

        assert client.connected is True
    finally:
        await client.async_stop()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_tizen_agent_pair_with_code() -> None:
    issued_token = "c" * 64
    active = {"enabled": True, "code": "482917"}

    async def handle_pair(request: web.Request) -> web.Response:
        if not active["enabled"]:
            return web.json_response({"ok": False, "error": "pairing_not_active"}, status=403)
        body = await request.json()
        if str(body.get("code")) != active["code"]:
            return web.json_response({"ok": False, "error": "invalid_pairing_code"}, status=403)
        return web.json_response(
            {"ok": True, "token": issued_token, "allowed_ip": "127.0.0.1", "port": 8765}
        )

    app = web.Application()
    app.router.add_post("/pair", handle_pair)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    try:
        with pytest.raises(TizenAgentPairError) as exc_bad_fmt:
            await async_pair_with_code("127.0.0.1", "123", port=port)
        assert exc_bad_fmt.value.reason == "invalid_pairing_code"

        with pytest.raises(TizenAgentPairError) as exc_wrong:
            await async_pair_with_code("127.0.0.1", "999999", port=port)
        assert exc_wrong.value.reason == "invalid_pairing_code"

        res = await async_pair_with_code("127.0.0.1", "482 917", port=port)
        assert res["token"] == issued_token

        active["enabled"] = False
        with pytest.raises(TizenAgentPairError) as exc_inactive:
            await async_pair_with_code("127.0.0.1", "482917", port=port)
        assert exc_inactive.value.reason == "pairing_not_active"
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_tizen_agent_unpair() -> None:
    valid_token = "d" * 64
    unpaired = {"called": False}

    async def handle_unpair(request: web.Request) -> web.Response:
        if request.headers.get("Authorization") != f"Bearer {valid_token}":
            return web.json_response({"ok": False, "error": "Unauthorized"}, status=401)
        unpaired["called"] = True
        return web.json_response({"ok": True, "paired": False})

    app = web.Application()
    app.router.add_post("/unpair", handle_unpair)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    bad_client = TizenAgentClient("127.0.0.1", port=port, token="wrong")
    good_client = TizenAgentClient("127.0.0.1", port=port, token=valid_token)
    try:
        with pytest.raises(TizenAgentAuthError):
            await bad_client.async_unpair()
        assert unpaired["called"] is False

        assert await good_client.async_unpair() is True
        assert unpaired["called"] is True
    finally:
        await bad_client.async_stop()
        await good_client.async_stop()
        await runner.cleanup()
