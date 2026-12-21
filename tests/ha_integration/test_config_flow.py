"""Unit tests for Samsung Tizen Local config & reconfigure flows."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.helpers.selector import TextSelector, TextSelectorType

from custom_components.samsung_tizen_local.adapters.tizen_agent import TizenAgentError
from custom_components.samsung_tizen_local.config_flow import SamsungTizenLocalConfigFlow
from custom_components.samsung_tizen_local.const import (
    CONF_AGENT_PAIR_CODE,
    CONF_AGENT_PORT,
    CONF_AGENT_TOKEN,
    CONF_KICKSTART_AGENT,
    CONF_POLL_STORE_APPS,
    CONF_SOUNDBAR_HOST,
    CONF_SOUNDBAR_MODEL,
    CONF_SOUNDBAR_NAME,
    CONF_SOUNDBAR_PORT,
    CONF_SOUNDBAR_TOKEN,
    CONF_UNLINK_AGENT,
    CONF_WS_TOKEN,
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


def _find_schema_field(schema: Any, key_name: str) -> tuple[Any, Any]:
    mapping = schema.schema if hasattr(schema, "schema") else schema
    for marker, validator in mapping.items():
        if getattr(marker, "schema", marker) == key_name:
            return marker, validator
    raise AssertionError(f"Key {key_name!r} not found in schema")


@pytest.mark.asyncio
async def test_reconfigure_keeps_existing_soundbar_and_agent_when_unchanged() -> None:
    """Reconfigure preserves existing soundbar & agent token when left empty/unchanged."""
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
    flow._async_resolve_agent_token = AsyncMock()  # type: ignore[method-assign]

    result: dict[str, Any] = await flow.async_step_reconfigure(
        {
            CONF_HOST: "192.168.1.100",
            CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
            CONF_KICKSTART_AGENT: True,
            CONF_SOUNDBAR_HOST: "192.168.1.101",
            CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
        }
    )

    flow._async_probe_and_pair_soundbar.assert_not_called()
    flow._async_resolve_agent_token.assert_not_called()
    assert result["type"] == "abort"
    assert "data" in result and "data_updates" not in result
    updated = result["data"]
    assert updated[CONF_AGENT_TOKEN] == "old_tv_token"
    assert updated[CONF_SOUNDBAR_TOKEN] == "saved_sb_token"
    assert updated[CONF_SOUNDBAR_HOST] == "192.168.1.101"


@pytest.mark.asyncio
async def test_reconfigure_unlinks_soundbar_and_agent_using_full_data_replace() -> None:
    """Clearing soundbar and checking unlink_agent calls best-effort unpair and deletes keys."""
    entry = ConfigEntry(
        entry_id="tv_entry",
        data={
            CONF_HOST: "192.168.1.100",
            CONF_NAME: "Living room TV",
            CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
            CONF_AGENT_TOKEN: "stored_agent_secret",
            CONF_SOUNDBAR_HOST: "192.168.1.101",
            CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
            CONF_SOUNDBAR_TOKEN: "saved_sb_token",
            CONF_SOUNDBAR_NAME: "Q-Series Soundbar",
            CONF_SOUNDBAR_MODEL: "HW-Q810GD",
        },
    )
    flow = _make_flow(entry)
    flow._async_probe_and_pair_soundbar = AsyncMock()  # type: ignore[method-assign]
    flow._async_resolve_agent_token = AsyncMock()  # type: ignore[method-assign]

    with patch(
        "custom_components.samsung_tizen_local.config_flow.TizenAgentClient.async_unpair",
        new_callable=AsyncMock,
        return_value=True,
    ) as mock_unpair:
        result: dict[str, Any] = await flow.async_step_reconfigure(
            {
                CONF_HOST: "192.168.1.100",
                CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
                CONF_UNLINK_AGENT: True,
                CONF_KICKSTART_AGENT: True,
                CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
            }
        )

    mock_unpair.assert_awaited_once()
    flow._async_probe_and_pair_soundbar.assert_not_called()
    flow._async_resolve_agent_token.assert_not_called()
    assert result["type"] == "abort"
    assert "data" in result and "data_updates" not in result
    updated = result["data"]
    assert CONF_AGENT_TOKEN not in updated
    for key in (
        CONF_SOUNDBAR_HOST,
        CONF_SOUNDBAR_PORT,
        CONF_SOUNDBAR_NAME,
        CONF_SOUNDBAR_MODEL,
        CONF_SOUNDBAR_TOKEN,
    ):
        assert key not in updated


@pytest.mark.asyncio
async def test_reconfigure_unlink_agent_succeeds_when_tv_is_offline() -> None:
    """Unlinking the agent in HA still succeeds even if POST /unpair fails (TV offline)."""
    entry = ConfigEntry(
        entry_id="tv_entry",
        data={
            CONF_HOST: "192.168.1.100",
            CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
            CONF_AGENT_TOKEN: "stored_agent_secret",
        },
    )
    flow = _make_flow(entry)

    with patch(
        "custom_components.samsung_tizen_local.config_flow.TizenAgentClient.async_unpair",
        new_callable=AsyncMock,
        side_effect=TizenAgentError("TV powered off"),
    ) as mock_unpair:
        result: dict[str, Any] = await flow.async_step_reconfigure(
            {
                CONF_HOST: "192.168.1.100",
                CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
                CONF_UNLINK_AGENT: True,
                CONF_KICKSTART_AGENT: True,
                CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
            }
        )

    mock_unpair.assert_awaited_once()
    assert result["type"] == "abort"
    assert CONF_AGENT_TOKEN not in result["data"]


@pytest.mark.asyncio
async def test_reconfigure_rotates_agent_token_with_pair_code_preserving_soundbar() -> None:
    """Re-pairing TV agent with a 6-digit code saves new token while keeping unchanged soundbar."""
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
            CONF_KICKSTART_AGENT: True,
            CONF_SOUNDBAR_HOST: "192.168.1.101",
            CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
        }
    )

    flow._async_probe_and_pair_soundbar.assert_not_called()
    flow._async_resolve_agent_token.assert_awaited_once()
    assert result["type"] == "abort"
    assert result["data"][CONF_AGENT_TOKEN] == "new_tv_token"
    assert result["data"][CONF_SOUNDBAR_TOKEN] == "saved_sb_token"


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
async def test_agent_and_reconfigure_forms_use_password_selector_and_suggested_value() -> None:
    """Agent token is a non-prefilled password selector; soundbar uses suggested_value."""
    # Initial agent step
    flow = _make_flow()
    flow._data = {CONF_HOST: "192.168.1.100", CONF_NAME: "Living room TV"}
    flow._async_suggest_soundbar_host = AsyncMock(return_value="192.168.1.101")  # type: ignore[method-assign]

    agent_form: dict[str, Any] = await flow.async_step_agent()
    token_marker, token_validator = _find_schema_field(agent_form["data_schema"], CONF_AGENT_TOKEN)
    assert isinstance(token_validator, TextSelector)
    assert token_validator.config["type"] == TextSelectorType.PASSWORD
    assert token_marker.default is vol.UNDEFINED

    sb_marker, _ = _find_schema_field(agent_form["data_schema"], CONF_SOUNDBAR_HOST)
    assert sb_marker.default is vol.UNDEFINED
    assert sb_marker.description == {"suggested_value": "192.168.1.101"}

    # Reconfigure step with stored agent token & soundbar
    entry = ConfigEntry(
        entry_id="tv_entry",
        data={
            CONF_HOST: "192.168.1.100",
            CONF_AGENT_TOKEN: "super_secret_agent_token",
            CONF_SOUNDBAR_HOST: "192.168.1.101",
            CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
        },
    )
    reconf_flow = _make_flow(entry)
    reconf_flow._async_suggest_soundbar_host = AsyncMock(return_value="")  # type: ignore[method-assign]

    reconf_form: dict[str, Any] = await reconf_flow.async_step_reconfigure()
    rt_marker, rt_validator = _find_schema_field(reconf_form["data_schema"], CONF_AGENT_TOKEN)
    assert isinstance(rt_validator, TextSelector)
    assert rt_validator.config["type"] == TextSelectorType.PASSWORD
    assert rt_marker.default is vol.UNDEFINED
    assert rt_marker.description is None

    rsb_marker, _ = _find_schema_field(reconf_form["data_schema"], CONF_SOUNDBAR_HOST)
    assert rsb_marker.default is vol.UNDEFINED
    assert rsb_marker.description == {"suggested_value": "192.168.1.101"}

    unlink_marker, _ = _find_schema_field(reconf_form["data_schema"], CONF_UNLINK_AGENT)
    assert (
        unlink_marker.default() is False
        if callable(unlink_marker.default)
        else unlink_marker.default is False
    )
    assert reconf_form["description_placeholders"]["agent_status"].startswith("Paired")

    # Reconfigure step when unpaired exposes clear non-intrusive guidance
    unpaired_entry = ConfigEntry(entry_id="tv_entry", data={CONF_HOST: "192.168.1.100"})
    unpaired_flow = _make_flow(unpaired_entry)
    unpaired_flow._async_suggest_soundbar_host = AsyncMock(return_value="")  # type: ignore[method-assign]
    unpaired_form: dict[str, Any] = await unpaired_flow.async_step_reconfigure()
    assert unpaired_form["description_placeholders"]["agent_status"].startswith("Not paired")


@pytest.mark.asyncio
async def test_reconfigure_toggles_poll_store_apps_and_repairs_ws_token() -> None:
    """Reconfigure can disable :8002 Store-app polling and optionally re-pair WS token."""
    entry = ConfigEntry(
        entry_id="tv_entry",
        data={
            CONF_HOST: "192.168.1.100",
            CONF_NAME: "Living room TV",
            CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
            CONF_WS_TOKEN: "old_ws_token",
        },
    )
    flow = _make_flow(entry)
    flow._async_suggest_soundbar_host = AsyncMock(return_value="")  # type: ignore[method-assign]

    form: dict[str, Any] = await flow.async_step_reconfigure()
    poll_marker, _ = _find_schema_field(form["data_schema"], CONF_POLL_STORE_APPS)
    assert (
        poll_marker.default() is True
        if callable(poll_marker.default)
        else poll_marker.default is True
    )

    with patch(
        "custom_components.samsung_tizen_local.config_flow.SamsungWSRemoteClient.async_pair",
        new_callable=AsyncMock,
        return_value="fresh_ws_token",
    ) as mock_ws_pair:
        result: dict[str, Any] = await flow.async_step_reconfigure(
            {
                CONF_HOST: "192.168.1.100",
                CONF_AGENT_PORT: DEFAULT_AGENT_PORT,
                CONF_KICKSTART_AGENT: True,
                CONF_POLL_STORE_APPS: False,
                "re_pair_ws": True,
                CONF_SOUNDBAR_PORT: DEFAULT_SOUNDBAR_PORT,
            }
        )

    mock_ws_pair.assert_awaited_once()
    assert result["type"] == "abort"
    assert result["data"][CONF_POLL_STORE_APPS] is False
    assert result["data"][CONF_WS_TOKEN] == "fresh_ws_token"
