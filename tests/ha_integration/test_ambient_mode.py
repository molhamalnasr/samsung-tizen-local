"""Tests for real-time Ambient Mode detection, switch entity, and local Sleep After timer."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.models import AppInfo, PowerState
from custom_components.samsung_tizen_local.profiles import get_profile
from custom_components.samsung_tizen_local.select import TVAmbientSleepTimerSelect
from custom_components.samsung_tizen_local.sensor import ForegroundAppSensor
from custom_components.samsung_tizen_local.switch import SamsungTizenAmbientModeSwitch


def _make_coordinator(hass: HomeAssistant) -> SamsungTizenCoordinator:
    coord = SamsungTizenCoordinator(
        hass,
        host="192.0.2.10",
        name="Living Room TV",
        mac="AA:BB:CC:DD:EE:FF",
        profile=get_profile("tizen_5_2019"),
    )
    coord.tv_state.power = PowerState.ON
    coord.tv_state.daemon_connected = True
    return coord


@pytest.mark.asyncio
async def test_ambient_mode_live_detection_and_exit_clears_foreground() -> None:
    hass = HomeAssistant()
    coord = _make_coordinator(hass)
    entry = ConfigEntry(entry_id="amb_1", title="Living Room TV")
    fg_sensor = ForegroundAppSensor(coord, entry)
    amb_switch = SamsungTizenAmbientModeSwitch(coord, entry)

    # Ambient Mode starts: com.samsung.tv.ambientsetting appears in running_apps with fg=None
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": None,
            "running_apps": [
                {"id": "org.tizen.browser", "name": "Internet", "visible": None},
                {"id": "com.samsung.tv.ambientsetting", "name": "AmbientSetting", "visible": None},
            ],
        }
    )
    assert coord.tv_state.ambient_mode_on is True
    assert amb_switch.is_on is True
    assert fg_sensor.native_value == "Ambient Mode"
    assert fg_sensor.extra_state_attributes["app_id"] == "com.samsung.tv.ambientsetting"

    # Real visible foreground app takes priority over background ambient entry
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": {"id": "111299001912", "name": "YouTube", "visible": True},
            "running_apps": [
                {"id": "111299001912", "name": "YouTube", "visible": True},
                {"id": "com.samsung.tv.ambientsetting", "name": "AmbientSetting", "visible": None},
            ],
        }
    )
    assert coord.tv_state.ambient_mode_on is False
    assert fg_sensor.native_value == "YouTube"

    # Ambient Mode exits cleanly back to Live TV -> disappears from running_apps
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": None,
            "running_apps": [{"id": "org.tizen.browser", "name": "Internet", "visible": None}],
        }
    )
    assert coord.tv_state.ambient_mode_on is False
    assert amb_switch.is_on is False
    assert fg_sensor.native_value is None


@pytest.mark.asyncio
async def test_ambient_switch_and_local_sleep_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    hass = HomeAssistant()
    coord = _make_coordinator(hass)
    coord.async_send_key = AsyncMock()  # type: ignore[method-assign]
    coord.async_power_off = AsyncMock()  # type: ignore[method-assign]

    entry = ConfigEntry(entry_id="amb_2", title="Living Room TV")
    amb_switch = SamsungTizenAmbientModeSwitch(coord, entry)
    sleep_select = TVAmbientSleepTimerSelect(coord, entry)

    await amb_switch.async_turn_on()
    coord.async_send_key.assert_awaited_with("KEY_AMBIENT")
    assert amb_switch.is_on is True

    await amb_switch.async_turn_off()
    coord.async_send_key.assert_awaited_with("KEY_EXIT")
    assert amb_switch.is_on is False

    # Invalid option rejected cleanly
    with pytest.raises(HomeAssistantError):
        await sleep_select.async_select_option("99 hours")

    # Arm and cancel sleep timer
    await sleep_select.async_select_option("2 hours")
    assert sleep_select.current_option == "2 hours"
    assert "ends_at" in sleep_select.extra_state_attributes

    await sleep_select.async_select_option("Off")
    assert sleep_select.current_option == "Off"
    assert sleep_select.extra_state_attributes == {}

    # Shortened timer fires async_power_off cleanly
    monkeypatch.setattr(
        "custom_components.samsung_tizen_local.coordinator.AMBIENT_SLEEP_SECONDS",
        {"Off": 0, "1 hour": 0.05},
    )
    await sleep_select.async_select_option("1 hour")
    await asyncio.sleep(0.12)
    coord.async_power_off.assert_awaited_once()
    assert sleep_select.current_option == "Off"
    await coord.async_stop()


@pytest.mark.asyncio
async def test_ambient_exit_restores_previous_app_from_ha_and_remote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass = HomeAssistant()
    coord = _make_coordinator(hass)
    coord.async_send_key = AsyncMock()  # type: ignore[method-assign]
    coord.async_launch_app = AsyncMock()  # type: ignore[method-assign]
    coord.tv_state.installed_apps = [
        AppInfo(
            app_id="xvvl3S1TT1.TizenTubeStandalone",
            name="TizenTube",
            package_id="xvvl3S1TT1",
        ),
        AppInfo(
            app_id="com.samsung.tv.cobalt-app-5494",
            name="YoutubeTV",
            package_id="com.samsung.tv.cobalt",
        ),
        AppInfo(
            app_id="com.samsung.tv.cobalt-yt",
            name="YouTube",
            package_id="com.samsung.tv.cobalt",
        ),
    ]

    real_sleep = asyncio.sleep

    async def _fast_sleep(_delay: float) -> None:
        await real_sleep(0.01)

    monkeypatch.setattr(
        "custom_components.samsung_tizen_local.coordinator.asyncio.sleep", _fast_sleep
    )

    entry = ConfigEntry(entry_id="amb_3", title="Living Room TV")
    amb_switch = SamsungTizenAmbientModeSwitch(coord, entry)

    # 1. Watching TizenTube -> enter Ambient Mode from HA -> Return restores TizenTube
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": {
                "id": "xvvl3S1TT1.TizenTubeStandalone",
                "name": "TizenTube",
                "visible": True,
            },
            "running_apps": [
                {"id": "xvvl3S1TT1.TizenTubeStandalone", "name": "TizenTube", "visible": True}
            ],
        }
    )
    await amb_switch.async_turn_on()
    assert amb_switch.extra_state_attributes == {
        "previous_app": "TizenTube",
        "previous_app_id": "xvvl3S1TT1.TizenTubeStandalone",
    }
    # Intermediate fg=None gap while Ambient Mode starts keeps switch ON and preserves saved app
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": None,
            "running_apps": [
                {"id": "xvvl3S1TT1.TizenTubeStandalone", "name": "TizenTube", "visible": False}
            ],
        }
    )
    assert amb_switch.is_on is True
    assert amb_switch.extra_state_attributes["previous_app"] == "TizenTube"
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": None,
            "running_apps": [
                {"id": "com.samsung.tv.ambientsetting", "name": "AmbientSetting", "visible": None}
            ],
        }
    )
    assert amb_switch.extra_state_attributes["previous_app"] == "TizenTube"

    await amb_switch.async_turn_off()
    coord.async_send_key.assert_awaited_with("KEY_EXIT")
    if coord._ambient_restore_task is not None:
        await coord._ambient_restore_task
    coord.async_launch_app.assert_awaited_once_with("xvvl3S1TT1.TizenTubeStandalone")
    assert amb_switch.extra_state_attributes == {}

    # 2. Watching YouTube (numeric store_id 111299001912 -> native com.samsung.tv.cobalt-yt)
    #    and Ambient Mode started from physical TV remote -> Return restores native YouTube app_id
    coord.async_launch_app.reset_mock()
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": {
                "id": "111299001912",
                "package_id": "com.samsung.tv.cobalt",
                "name": "YouTube",
                "visible": True,
            },
            "running_apps": [
                {"id": "com.samsung.tv.cobalt-yt", "name": "YouTube", "visible": True}
            ],
        }
    )
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": None,
            "running_apps": [
                {"id": "com.samsung.tv.ambientsetting", "name": "AmbientSetting", "visible": None}
            ],
        }
    )
    assert amb_switch.is_on is True
    assert amb_switch.extra_state_attributes == {
        "previous_app": "YouTube",
        "previous_app_id": "com.samsung.tv.cobalt-yt",
    }
    await amb_switch.async_turn_off()
    if coord._ambient_restore_task is not None:
        await coord._ambient_restore_task
    coord.async_launch_app.assert_awaited_once_with("com.samsung.tv.cobalt-yt")

    # 3. Live TV (no app) -> Enter & Exit Ambient Mode does not launch any app
    coord.async_launch_app.reset_mock()
    coord._handle_agent_event({"type": "app_changed", "foreground_app": None, "running_apps": []})
    await amb_switch.async_turn_on()
    assert amb_switch.extra_state_attributes == {}
    await amb_switch.async_turn_off()
    assert coord._ambient_restore_task is None
    coord.async_launch_app.assert_not_awaited()
    await coord.async_stop()
