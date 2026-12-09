"""Unit tests for Samsung Tizen Local config & reconfigure flows."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME

from custom_components.samsung_tizen_local.config_flow import SamsungTizenLocalConfigFlow
from custom_components.samsung_tizen_local.const import (
    CONF_AGENT_PAIR_CODE,
    CONF_AGENT_PORT,
    CONF_AGENT_TOKEN,
    CONF_KICKSTART_AGENT,
    CONF_SOUNDBAR_HOST,
    CONF_SOUNDBAR_MODEL,
    CONF_SOUNDBAR_NAME,
    CONF_SOUNDBAR_PORT,
    CONF_SOUNDBAR_TOKEN,
    DEFAULT_AGENT_PORT,
    DEFAULT_SOUNDBAR_PORT,
)


def _make_flow(entry: ConfigEntry | None = None) -> SamsungTizenLocalConfigFlow:
    flow = SamsungTizenLocalConfigFlow()
    flow.hass = object()  # type: ignore[assignment]
    flow.async_show_form = lambda **kwargs: {"type": "form", **kwargs}  # type: ignore[method-assign]
    flow.async_create_entry = lambda **kwargs: {"type": "create_entry", **kwargs}  # type: ignore[method-assign]
    flow.async_update_reload_and_abort = (  # type: ignore[method-assign]
        lambda entry_obj, **kwargs: {"type": "abort", "entry": entry_obj, **kwargs}
    )
    if entry is not None:
        flow._get_reconfigure_entry = lambda: entry  # type: ignore[method-assign]
    return flow


@pytest.mark.asyncio
async def test_reconfigure_keeps_existing_soundbar_when_unchanged() -> None:
    """Re-pairing TV agent succeeds even if an unchanged soundbar is offline."""
    entry = ConfigEntry(
        entry_id="tv_entry",
        data={
            CONF_HOST: "192.168.1.100",
            CONF_NAME: "Living room TV",
            CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
            CONF_AGENT_TOKEN: "old_tv_token",
            CONF_SOUNDBAR_HOST: "192.168.1.101",
            CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
            CONF_SOUNDBAR_TOKEN: "saved_sb_token",
            CONF_SOUNDBAR_NAME: "Q-Series Soundbar",
            CONF_SOUNDBAR_MODEL: "HW-Q810GD",
        },
    )
    flow = _make_flow(entry)
    flow._async_probe_and_pair_soundbar = AsyncMock()  # type: ignore[method-assign]
    flow._async_resolve_agent_token = AsyncMock(return_value="new_tv_token")  # type: ignore[method-assign]

    result: dict[str, Any] = await flow.async_step_reconfigure(
        {
            CONF_HOST: "192.168.1.100",
            CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
            CONF_AGENT_PAIR_CODE: "123456",
            CONF_AGENT_TOKEN: "old_tv_token",
            CONF_KICKSTART_AGENT: True,
            CONF_SOUNDBAR_HOST: "192.168.1.101",
            CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
        }
    )

    flow._async_probe_and_pair_soundbar.assert_not_called()
    flow._async_resolve_agent_token.assert_awaited_once()
    assert result["type"] == "abort"
    updated = result["data_updates"]
    assert updated[CONF_AGENT_TOKEN] == "new_tv_token"
    assert updated[CONF_SOUNDBAR_TOKEN] == "saved_sb_token"
    assert updated[CONF_SOUNDBAR_HOST] == "192.168.1.101"


@pytest.mark.asyncio
async def test_reconfigure_validates_changed_soundbar_before_consuming_pair_code() -> None:
    """Changing soundbar to an unreachable IP must fail before consuming the TV pair code."""
    entry = ConfigEntry(
        entry_id="tv_entry",
        data={
            CONF_HOST: "192.168.1.100",
            CONF_NAME: "Living room TV",
            CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
            CONF_SOUNDBAR_HOST: "192.168.1.101",
            CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
            CONF_SOUNDBAR_TOKEN: "saved_sb_token",
        },
    )
    flow = _make_flow(entry)

    async def _fail_sb(_host: str, _port: int, errors: dict[str, str]) -> dict[str, Any]:
        errors["base"] = "soundbar_unreachable"
        return {}

    flow._async_probe_and_pair_soundbar = AsyncMock(side_effect=_fail_sb)  # type: ignore[method-assign]
    flow._async_resolve_agent_token = AsyncMock(return_value="should_not_run")  # type: ignore[method-assign]
    flow._async_suggest_soundbar_host = AsyncMock(return_value="")  # type: ignore[method-assign]

    result: dict[str, Any] = await flow.async_step_reconfigure(
        {
            CONF_HOST: "192.168.1.100",
            CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
            CONF_AGENT_PAIR_CODE: "654321",
            CONF_AGENT_TOKEN: "",
            CONF_KICKSTART_AGENT: True,
            CONF_SOUNDBAR_HOST: "192.168.1.202",
            CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
        }
    )

    flow._async_probe_and_pair_soundbar.assert_awaited_once()
    flow._async_resolve_agent_token.assert_not_called()
    assert result["type"] == "form"
    assert result["errors"] == {"base": "soundbar_unreachable"}


@pytest.mark.asyncio
async def test_agent_step_validates_soundbar_before_consuming_pair_code() -> None:
    """Initial agent setup also validates soundbar before burning the TV pair code."""
    flow = _make_flow()
    flow._data = {CONF_HOST: "192.168.1.100", CONF_NAME: "Living room TV"}

    async def _fail_sb(_host: str, _port: int, errors: dict[str, str]) -> dict[str, Any]:
        errors["base"] = "soundbar_unreachable"
        return {}

    flow._async_probe_and_pair_soundbar = AsyncMock(side_effect=_fail_sb)  # type: ignore[method-assign]
    flow._async_resolve_agent_token = AsyncMock(return_value="should_not_run")  # type: ignore[method-assign]
    flow._async_suggest_soundbar_host = AsyncMock(return_value="")  # type: ignore[method-assign]

    result: dict[str, Any] = await flow.async_step_agent(
        {
            CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
            CONF_AGENT_PAIR_CODE: "112233",
            CONF_AGENT_TOKEN: "",
            CONF_KICKSTART_AGENT: True,
            CONF_SOUNDBAR_HOST: "192.168.1.202",
            CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
        }
    )

    flow._async_probe_and_pair_soundbar.assert_awaited_once()
    flow._async_resolve_agent_token.assert_not_called()
    assert result["type"] == "form"
    assert result["errors"] == {"base": "soundbar_unreachable"}
