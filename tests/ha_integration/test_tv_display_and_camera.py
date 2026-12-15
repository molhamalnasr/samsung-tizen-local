"""Tests for on-TV full-screen alerts, live camera proxy/viewer, and notify entity."""

from __future__ import annotations

import asyncio
import types
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.samsung_tizen_local.camera_proxy import (
    CameraProxyStore,
    _CameraSnapshotView,
    async_setup_camera_proxy,
    get_camera_proxy_store,
)
from custom_components.samsung_tizen_local.const import DEFAULT_AGENT_APP_ID
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.models import AppInfo, PowerState, TVState
from custom_components.samsung_tizen_local.notify import SamsungTizenNotifyEntity
from custom_components.samsung_tizen_local.profiles import get_profile


class _FakeAgentClient:
    def __init__(self, connected: bool = True) -> None:
        self.connected = connected
        self.shown: list[dict[str, Any]] = []
        self.updated: list[dict[str, Any]] = []
        self.cleared: list[str] = []
        self.launched: list[str] = []

    async def async_show_display(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.shown.append(payload)
        return {"display": payload, "launched_ui": True}

    async def async_update_display(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.updated.append(payload)
        return {"updated": True, "display": payload}

    async def async_clear_display(self, *, reason: str = "cleared") -> dict[str, Any]:
        self.cleared.append(reason)
        return {"display": {"active": False}}

    async def async_launch_app(self, app_id: str, **kwargs: Any) -> None:
        self.launched.append(app_id)


def _make_coordinator(
    hass: HomeAssistant, *, agent_connected: bool = True
) -> tuple[SamsungTizenCoordinator, _FakeAgentClient]:
    fake_agent = _FakeAgentClient(connected=agent_connected)
    entry = ConfigEntry(entry_id="entry_display", title="Living Room TV")
    coord = SamsungTizenCoordinator(
        hass,
        config_entry=entry,
        host="192.0.2.10",
        name="Living Room TV",
        mac="AA:BB:CC:DD:EE:FF",
        profile=get_profile("tizen_5_2019"),
        agent_client=fake_agent,  # type: ignore[arg-type]
    )
    coord.tv_state = TVState(
        power=PowerState.ON,
        input_source="HDMI1",
        daemon_connected=agent_connected,
        foreground_app=AppInfo(app_id="111299001912", name="YouTube"),
    )
    return coord, fake_agent


# ── Camera proxy store & snapshot view tests ──────────────────────────────


@pytest.mark.asyncio
async def test_camera_proxy_store_and_snapshot_view() -> None:
    hass = HomeAssistant()
    store = async_setup_camera_proxy(hass)
    # Idempotent registration
    assert async_setup_camera_proxy(hass) is store
    assert len(hass.http._views) == 2

    token = store.issue(entity_id="camera.front_door", entry_id="entry_1", ttl_seconds=120)
    meta = store.lookup(token)
    assert meta is not None
    assert meta.entity_id == "camera.front_door"

    view = _CameraSnapshotView(store)
    req = types.SimpleNamespace(app={"hass": hass})
    ok_resp = await view.get(req, token)  # type: ignore[arg-type]
    assert ok_resp.status == 200
    assert ok_resp.content_type == "image/jpeg"

    revoked = store.revoke_entry("entry_1")
    assert revoked == 1
    assert store.lookup(token) is None

    miss_resp = await view.get(req, token)  # type: ignore[arg-type]
    assert miss_resp.status == 404


def test_camera_proxy_store_clamps_ttl() -> None:
    store = CameraProxyStore()
    token = store.issue(entity_id="camera.porch", entry_id="e1", ttl_seconds=5)
    assert store.lookup(token) is not None


# ── Coordinator display, live update, camera grid & auto-restore tests ────


@pytest.mark.asyncio
async def test_show_update_and_dismiss_message_restores_previous_app() -> None:
    hass = HomeAssistant()
    coord, agent = _make_coordinator(hass)
    coord.async_launch_app = AsyncMock()  # type: ignore[method-assign]

    await coord.async_show_message(
        "Package arrived",
        title="Front Doorbell",
        severity="alert",
        duration=15,
        camera_entity_id="camera.front_door",
        message_id="doorbell",
        restore_source=True,
    )

    assert len(agent.shown) == 1
    shown = agent.shown[0]
    assert shown["mode"] == "message"
    assert shown["title"] == "Front Doorbell"
    assert shown["message"] == "Package arrived"
    assert shown["severity"] == "alert"
    assert shown["id"] == "doorbell"
    assert shown["ui_app_id"] == DEFAULT_AGENT_APP_ID
    assert "/api/samsung_tizen_local/camera_snapshot/" in shown["image_url"]

    # Live update in place without relaunching
    await coord.async_update_message(
        message="Courier left parcel by the gate",
        severity="success",
        message_id="doorbell",
    )
    assert len(agent.updated) == 1
    assert agent.updated[0]["message"] == "Courier left parcel by the gate"
    assert agent.updated[0]["severity"] == "success"

    # Simulate TV dismissing / expiring -> tokens revoked & YouTube relaunched
    coord._handle_agent_event({"type": "display_closed", "reason": "dismissed"})
    await asyncio.sleep(0.45)

    assert get_camera_proxy_store(hass).revoke_entry("entry_display") == 0
    coord.async_launch_app.assert_awaited_once_with("111299001912")


@pytest.mark.asyncio
async def test_play_camera_multi_camera_grid_and_direct_url() -> None:
    hass = HomeAssistant()
    hass.states = types.SimpleNamespace(
        get=lambda eid: types.SimpleNamespace(
            attributes={"friendly_name": eid.replace("camera.", "").title()}
        )
    )
    coord, agent = _make_coordinator(hass)

    await coord.async_play_camera(
        camera_entity_ids=["camera.front", "camera.back"],
        stream_url="http://192.0.2.20:8080/mjpeg",
        caption="Motion detected",
        duration=25,
        refresh_interval=0.5,
    )

    assert len(agent.shown) == 1
    payload = agent.shown[0]
    assert payload["mode"] == "camera"
    assert payload["caption"] == "Motion detected"
    assert len(payload["cameras"]) == 3
    assert "/api/samsung_tizen_local/camera_stream/" in payload["cameras"][0]["stream_url"]
    assert "/api/samsung_tizen_local/camera_snapshot/" in payload["cameras"][0]["snapshot_url"]
    assert payload["cameras"][0]["refresh_ms"] == 500
    assert payload["cameras"][2]["stream_url"] == "http://192.0.2.20:8080/mjpeg"

    await coord.async_dismiss_display()
    assert agent.cleared == ["dismissed"]


@pytest.mark.asyncio
async def test_display_requires_connected_agent_and_notify_entity_delegates() -> None:
    hass = HomeAssistant()
    coord_off, _ = _make_coordinator(hass, agent_connected=False)
    with pytest.raises(HomeAssistantError):
        await coord_off.async_show_message("Hello")

    coord_on, agent = _make_coordinator(hass, agent_connected=True)
    entry = ConfigEntry(entry_id="entry_notify", title="Living Room TV")
    entity = SamsungTizenNotifyEntity(coord_on, entry)
    assert entity.available is True

    await entity.async_send_message("Dinner is ready!", title="Kitchen")
    assert len(agent.shown) == 1
    assert agent.shown[0]["title"] == "Kitchen"
    assert agent.shown[0]["message"] == "Dinner is ready!"
