"""Tests for app logo downloader, bundled Lovelace card frontend, and WS API."""

from __future__ import annotations

import types
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from custom_components.samsung_tizen_local.button import DownloadAppLogosButton
from custom_components.samsung_tizen_local.const import DEFAULT_AGENT_APP_ID, DOMAIN
from custom_components.samsung_tizen_local.coordinator import SamsungTizenCoordinator
from custom_components.samsung_tizen_local.frontend import (
    _FRONTEND_DIR,
    CARD_FILE,
    URL_BASE,
    async_setup_frontend,
    websocket_card_data,
    websocket_download_logos,
    websocket_list_art,
)
from custom_components.samsung_tizen_local.logos import (
    LOGO_URL_PREFIX,
    async_download_app_logos,
    logo_domain_for_name,
    match_logos,
    png_width,
)
from custom_components.samsung_tizen_local.models import (
    AppInfo,
    PowerState,
    SoundbarState,
    TVState,
)
from custom_components.samsung_tizen_local.profiles import get_profile


def _make_png(width: int) -> bytes:
    """Build a minimal valid PNG header with the requested pixel width."""
    return (
        bytes.fromhex("89504e470d0a1a0a")
        + b"\x00\x00\x00\x0dIHDR"
        + width.to_bytes(4, "big")
        + (width).to_bytes(4, "big")
        + b"\x08\x06\x00\x00\x00"
    )


class _FakeResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None


class _FakeSession:
    def __init__(self, responses: dict[str, tuple[int, bytes]]) -> None:
        self._responses = responses
        self.requested_urls: list[str] = []

    def get(self, url: str, timeout: Any = None) -> _FakeResponse:
        self.requested_urls.append(url)
        for key, (status, body) in self._responses.items():
            if key in url:
                return _FakeResponse(status, body)
        return _FakeResponse(404, b"")


def _make_coordinator(hass: HomeAssistant) -> SamsungTizenCoordinator:
    coord = SamsungTizenCoordinator(
        hass,
        host="192.0.2.10",
        name="Living Room TV",
        mac="AA:BB:CC:DD:EE:FF",
        profile=get_profile("tizen_5_2019"),
        ip_control=types.SimpleNamespace(),  # type: ignore[arg-type]
    )
    coord.tv_state = TVState(
        power=PowerState.ON,
        volume=20,
        muted=False,
        input_source="HDMI1",
        speaker_select="TV + Soundbar",
        sound_mode="Standard",
        picture_mode="Movie",
        daemon_connected=True,
        ip_control_connected=True,
        installed_apps=[
            AppInfo(app_id="111299001912", name="YouTube"),
            AppInfo(app_id="xvvl3S1TT1.TizenTubeStandalone", name="TizenTube"),
            AppInfo(app_id="3201512006785", name="Prime Video"),
            AppInfo(app_id="com.samsung.tv.org.tizen.system", name="SystemUI"),
        ],
        foreground_app=AppInfo(app_id="111299001912", name="YouTube"),
    )
    coord.soundbar_state = SoundbarState(
        name="Living Room Soundbar",
        connected=True,
        power=PowerState.ON,
        volume=25,
        muted=False,
        input_source="HDMI_ARC",
        sound_mode="ADAPTIVE",
        codec="DOLBY ATMOS",
    )
    return coord


# ── Logo helper tests ─────────────────────────────────────────────────────


def test_png_width_parsing() -> None:
    assert png_width(_make_png(128)) == 128
    assert png_width(_make_png(256)) == 256
    assert png_width(b"not a png") == 0
    assert png_width(b"") == 0


def test_logo_domain_for_name() -> None:
    assert logo_domain_for_name("YouTube") == "youtube.com"
    assert logo_domain_for_name("TizenTube") == "youtube.com"
    assert logo_domain_for_name("YoutubeKids") == "youtube.com"
    assert logo_domain_for_name("Prime Video") == "primevideo.com"
    assert logo_domain_for_name("IBOPlayer") == "iboplayer.com"
    assert logo_domain_for_name("Unknown Custom App") is None


def test_match_logos_by_id_name_and_slug() -> None:
    files = {
        "111299001912": "111299001912.png",
        "prime_video": "prime_video.webp",
        "netflix": "Netflix.svg",
    }
    apps = {
        "111299001912": "YouTube",
        "3201512006785": "Prime Video",
        "11101200001": "Netflix",
        "9999": "Missing App",
    }
    matched = match_logos(files, apps)
    assert matched == {
        "111299001912": f"{LOGO_URL_PREFIX}111299001912.png",
        "3201512006785": f"{LOGO_URL_PREFIX}prime_video.webp",
        "11101200001": f"{LOGO_URL_PREFIX}Netflix.svg",
    }


@pytest.mark.asyncio
async def test_async_download_app_logos_preserves_existing_and_validates_png(
    tmp_path: Path,
) -> None:
    hass = HomeAssistant()
    hass.config = types.SimpleNamespace(path=lambda *parts: str(tmp_path.joinpath(*parts)))

    apps_dir = tmp_path / "samsung_tizen_local" / "apps"
    apps_dir.mkdir(parents=True)
    custom_yt = apps_dir / "youtube.png"
    custom_yt.write_bytes(b"custom-user-logo")

    session = _FakeSession(
        {
            "primevideo.com": (200, _make_png(128)),
            "netflix.com": (200, _make_png(16)),  # too small -> rejected
        }
    )
    apps = {
        "111299001912": "YouTube",
        "3201512006785": "Prime Video",
        "11101200001": "Netflix",
        DEFAULT_AGENT_APP_ID: "Samsung Tizen Agent",
        "custom.unknown": "My Random App",
    }

    result = await async_download_app_logos(hass, apps, session)  # type: ignore[arg-type]

    assert result["111299001912"] == "kept"
    assert custom_yt.read_bytes() == b"custom-user-logo"
    assert result["3201512006785"] == "downloaded"
    assert (apps_dir / "prime_video.png").read_bytes() == _make_png(128)
    assert result["11101200001"] == "not_found"
    assert result[DEFAULT_AGENT_APP_ID] == "downloaded"
    assert (apps_dir / "samsung_tizen_agent.png").is_file()
    assert result["custom.unknown"] == "unknown"


# ── Frontend registration & WS API tests ──────────────────────────────────


@pytest.mark.asyncio
async def test_async_setup_frontend_is_idempotent(tmp_path: Path) -> None:
    hass = HomeAssistant()
    hass.config = types.SimpleNamespace(path=lambda *parts: str(tmp_path.joinpath(*parts)))
    assert (_FRONTEND_DIR / CARD_FILE).is_file()

    await async_setup_frontend(hass)
    await async_setup_frontend(hass)

    assert len(hass.http._static_paths) == 2
    assert {p.url_path for p in hass.http._static_paths} == {
        URL_BASE,
        LOGO_URL_PREFIX.rstrip("/"),
    }
    assert (tmp_path / "samsung_tizen_local" / "apps").is_dir()
    assert len(hass.data["_extra_js_urls"]) == 1
    assert hass.data["_extra_js_urls"][0].startswith(f"{URL_BASE}/{CARD_FILE}?v=")
    assert len(hass.data["_ws_commands"]) == 3


@pytest.mark.asyncio
async def test_websocket_card_data_and_download_logos(tmp_path: Path) -> None:
    hass = HomeAssistant()
    hass.config = types.SimpleNamespace(path=lambda *parts: str(tmp_path.joinpath(*parts)))
    coord = _make_coordinator(hass)
    entry_id = "entry_1"
    hass.data[DOMAIN] = {entry_id: coord}

    # Pre-seed one logo
    apps_dir = tmp_path / "samsung_tizen_local" / "apps"
    apps_dir.mkdir(parents=True)
    (apps_dir / "youtube.png").write_bytes(_make_png(64))

    entity_map = {
        ("media_player", DOMAIN, f"{entry_id}_soundbar_media_player"): "media_player.sb",
        ("select", DOMAIN, f"{entry_id}_audio_output"): "select.tv_audio_output",
        ("select", DOMAIN, f"{entry_id}_picture_mode"): "select.tv_picture_mode",
        ("select", DOMAIN, f"{entry_id}_sound_mode"): "select.tv_sound_mode",
    }
    fake_registry = types.SimpleNamespace(
        async_get=lambda eid: (
            types.SimpleNamespace(config_entry_id=entry_id) if eid == "media_player.tv" else None
        ),
        async_get_entity_id=lambda domain, platform, uid: entity_map.get((domain, platform, uid)),
    )

    conn = ActiveConnection()
    with patch(
        "custom_components.samsung_tizen_local.frontend.er.async_get",
        return_value=fake_registry,
    ):
        # Unknown entity returns not_found
        await websocket_card_data(
            hass, conn, {"id": 1, "type": f"{DOMAIN}/card_data", "entity_id": "media_player.nope"}
        )
        assert conn.errors == [(1, "not_found", "Not a Samsung Tizen Local entity")]

        # Valid entity returns full payload
        await websocket_card_data(
            hass, conn, {"id": 2, "type": f"{DOMAIN}/card_data", "entity_id": "media_player.tv"}
        )
        assert len(conn.results) == 1
        msg_id, payload = conn.results[0]
        assert msg_id == 2
        assert payload["logo_count"] == 1
        assert [a["name"] for a in payload["apps"]] == ["Prime Video", "TizenTube", "YouTube"]
        yt_app = next(a for a in payload["apps"] if a["name"] == "YouTube")
        assert yt_app["logo"] == f"{LOGO_URL_PREFIX}youtube.png"
        assert payload["tv"]["q_symphony"] is True
        assert payload["tv"]["audio_output_entity_id"] == "select.tv_audio_output"
        assert payload["tv"]["picture_mode_entity_id"] == "select.tv_picture_mode"
        assert payload["tv"]["sound_mode_entity_id"] == "select.tv_sound_mode"
        assert payload["soundbar"]["entity_id"] == "media_player.sb"
        assert payload["soundbar"]["codec"] == "DOLBY ATMOS"

        # Download logos WS command refreshes payload with summary
        fake_session = _FakeSession(
            {
                "primevideo.com": (200, _make_png(128)),
                "youtube.com": (200, _make_png(128)),
            }
        )
        with patch(
            "custom_components.samsung_tizen_local.frontend.async_get_clientsession",
            return_value=fake_session,
        ):
            await websocket_download_logos(
                hass,
                conn,
                {"id": 3, "type": f"{DOMAIN}/download_logos", "entity_id": "media_player.tv"},
            )

        assert len(conn.results) == 2
        _, dl_payload = conn.results[1]
        assert dl_payload["download_summary"]["111299001912"] == "kept"
        assert dl_payload["download_summary"]["3201512006785"] == "downloaded"
        assert dl_payload["logo_count"] == 3

        # Frame Art Mode list_art WS command returns error on non-Frame TV, and artworks on Frame
        await websocket_list_art(
            hass, conn, {"id": 4, "type": f"{DOMAIN}/list_art", "entity_id": "media_player.tv"}
        )
        assert conn.errors[-1][0] == 4
        assert conn.errors[-1][1] == "art_mode_error"

        coord.capabilities.frame_tv_support = True
        coord.async_list_art = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "art_mode": True,
                "current_artwork_id": "MY_F0001",
                "artworks": [{"content_id": "MY_F0001"}],
            }
        )
        await websocket_list_art(
            hass, conn, {"id": 5, "type": f"{DOMAIN}/list_art", "entity_id": "media_player.tv"}
        )
        assert conn.results[-1] == (
            5,
            {
                "art_mode": True,
                "current_artwork_id": "MY_F0001",
                "artworks": [{"content_id": "MY_F0001"}],
            },
        )


@pytest.mark.asyncio
async def test_download_app_logos_button_press(tmp_path: Path) -> None:
    hass = HomeAssistant()
    hass.config = types.SimpleNamespace(path=lambda *parts: str(tmp_path.joinpath(*parts)))
    coord = _make_coordinator(hass)
    entry = ConfigEntry(entry_id="entry_btn", title="Living Room TV")
    btn = DownloadAppLogosButton(coord, entry)
    btn.hass = hass

    mock_dl = AsyncMock(return_value={"111299001912": "downloaded"})
    with patch("custom_components.samsung_tizen_local.button.async_download_app_logos", mock_dl):
        await btn.async_press()

    mock_dl.assert_awaited_once()
    called_apps = mock_dl.call_args.args[1]
    assert "111299001912" in called_apps
    assert "com.samsung.tv.org.tizen.system" not in called_apps


@pytest.mark.asyncio
async def test_store_aliased_foreground_app_exposes_native_app_id(tmp_path: Path) -> None:
    """Plex reports store ID 3201512006963 / 'Plex' while installed as kIciSQlYEM.plex."""
    from custom_components.samsung_tizen_local.frontend import _build_card_payload
    from custom_components.samsung_tizen_local.media_player import SamsungTizenMediaPlayer

    hass = HomeAssistant()
    hass.config = types.SimpleNamespace(path=lambda *parts: str(tmp_path.joinpath(*parts)))
    coord = _make_coordinator(hass)
    coord.tv_state.installed_apps = [
        AppInfo(app_id="kIciSQlYEM.plex", name="Plex - Free Movies \uff06 TV"),
        AppInfo(app_id="com.samsung.tv.cobalt-yt", name="YouTube"),
    ]
    coord.tv_state.foreground_app = AppInfo(
        app_id="3201512006963", name="Plex", package_id="", visible=True
    )
    coord.tv_state.running_apps = [
        AppInfo(app_id="kIciSQlYEM.plex", name="Plex", visible=True),
    ]

    entry = ConfigEntry(entry_id="entry_plex", title="Living Room TV")
    player = SamsungTizenMediaPlayer(coord, entry)
    assert player.app_id == "3201512006963"
    assert player.app_name == "Plex"
    assert player.extra_state_attributes["native_app_id"] == "kIciSQlYEM.plex"

    fake_registry = types.SimpleNamespace(async_get_entity_id=lambda *_args: None)
    with patch(
        "custom_components.samsung_tizen_local.frontend.er.async_get",
        return_value=fake_registry,
    ):
        payload = await _build_card_payload(hass, "entry_plex", coord)
    assert payload["tv"]["foreground_app_id"] == "3201512006963"
    assert payload["tv"]["foreground_native_app_id"] == "kIciSQlYEM.plex"

    # Even without a visible running_apps entry, base-name matching resolves Plex -> kIciSQlYEM.plex
    coord.tv_state.running_apps = []
    assert coord.resolve_foreground_native_app_id() == "kIciSQlYEM.plex"


@pytest.mark.asyncio
async def test_kill_app_handles_store_id_and_launcher_stub_fallback() -> None:
    """kill_app resolves native IDs and falls back to KEY_EXIT for launcher stubs."""
    hass = HomeAssistant()
    coord = _make_coordinator(hass)
    coord.tv_state.installed_apps = [
        AppInfo(app_id="evKhCgZelL.AmazonIgnitionLauncher2", name="Prime Video"),
        AppInfo(app_id="kIciSQlYEM.plex", name="Plex - Free Movies \uff06 TV"),
    ]
    agent_mock = types.SimpleNamespace(
        connected=True,
        async_kill_app=AsyncMock(return_value=0),
    )
    coord.agent_client = agent_mock  # type: ignore[assignment]
    coord.async_send_key = AsyncMock()  # type: ignore[method-assign]

    # 1. Prime Video launcher stub is active: agent kills 0 contexts -> falls back to KEY_EXIT
    coord.tv_state.foreground_app = AppInfo(app_id="3201512006785", name="Prime Video")
    coord.tv_state.running_apps = []
    assert await coord.async_kill_app("evKhCgZelL.AmazonIgnitionLauncher2") == 1
    coord.async_send_key.assert_awaited_once_with("KEY_EXIT")

    # 2. Plex active: caller passes numeric store ID -> resolves and kills native kIciSQlYEM.plex
    coord.async_send_key.reset_mock()
    agent_mock.async_kill_app = AsyncMock(
        side_effect=lambda aid: 1 if aid == "kIciSQlYEM.plex" else 0
    )
    coord.tv_state.foreground_app = AppInfo(app_id="3201512006963", name="Plex")
    coord.tv_state.running_apps = [AppInfo(app_id="kIciSQlYEM.plex", name="Plex", visible=True)]
    assert await coord.async_kill_app("3201512006963") == 1
    coord.async_send_key.assert_not_awaited()

    # 3. Non-foreground app with 0 contexts never sends KEY_EXIT
    agent_mock.async_kill_app = AsyncMock(return_value=0)
    assert await coord.async_kill_app("com.example.notrunning") == 0
    coord.async_send_key.assert_not_awaited()


@pytest.mark.asyncio
async def test_sideloaded_native_app_without_rest_visibility_is_inferred_as_foreground() -> None:
    """Apps like TizenBrewInstaller (:8001 404, visible=None) still highlight and allow kill."""
    hass = HomeAssistant()
    coord = _make_coordinator(hass)
    coord.tv_state.power = PowerState.ON
    coord.tv_state.installed_apps = [
        AppInfo(app_id="xvvl3S1bTI.TizenBrewStandalone", name="TizenBrewInstaller"),
        AppInfo(app_id="org.tizen.browser", name="Internet"),
    ]
    agent_mock = types.SimpleNamespace(
        connected=True,
        async_launch_app=AsyncMock(),
        async_kill_app=AsyncMock(return_value=1),
    )
    coord.agent_client = agent_mock  # type: ignore[assignment]
    coord.ws_remote.async_send_key = AsyncMock()  # type: ignore[method-assign]

    # Initial snapshot with background org.tizen.browser (visible=None) must NOT infer foreground
    coord._handle_agent_event(
        {
            "type": "state_snapshot",
            "power": "on",
            "foreground_app": None,
            "running_apps": [
                {"id": "org.tizen.browser", "name": "Internet", "visible": None},
            ],
        }
    )
    assert coord.tv_state.foreground_app is None

    # User opens TizenBrewInstaller -> newly appears in running_apps with visible=None
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": None,
            "running_apps": [
                {"id": "org.tizen.browser", "name": "Internet", "visible": None},
                {
                    "id": "xvvl3S1bTI.TizenBrewStandalone",
                    "name": "TizenBrewInstaller",
                    "visible": None,
                },
            ],
        }
    )
    assert coord.tv_state.foreground_app is not None
    assert coord.tv_state.foreground_app.app_id == "xvvl3S1bTI.TizenBrewStandalone"
    assert coord.tv_state.foreground_app.name == "TizenBrewInstaller"

    # Killing it clears foreground_app immediately
    assert await coord.async_kill_app("xvvl3S1bTI.TizenBrewStandalone") == 1
    assert coord.tv_state.foreground_app is None

    # Re-launching when already in running_apps (visible=None) restores foreground immediately
    await coord.async_launch_app("xvvl3S1bTI.TizenBrewStandalone")
    assert coord.tv_state.foreground_app is not None
    assert coord.tv_state.foreground_app.name == "TizenBrewInstaller"

    # Pressing KEY_HOME clears inferred foreground
    await coord.async_send_key("KEY_HOME")
    assert coord.tv_state.foreground_app is None

    # Switching from YouTube -> TizenBrewInstaller (already in running_apps with visible=False)
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": {"id": "111299001912", "name": "YouTube", "visible": True},
            "running_apps": [
                {"id": "com.samsung.tv.cobalt-yt", "name": "YouTube", "visible": True},
                {
                    "id": "xvvl3S1bTI.TizenBrewStandalone",
                    "name": "TizenBrewInstaller",
                    "visible": False,
                },
            ],
        }
    )
    assert coord.tv_state.foreground_app is not None
    assert coord.tv_state.foreground_app.name == "YouTube"
    await coord.async_launch_app("xvvl3S1bTI.TizenBrewStandalone")
    # Brief tick where YouTube is still visible before hiding, then YouTube hides (fg=None)
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": {"id": "111299001912", "name": "YouTube", "visible": True},
            "running_apps": [
                {"id": "com.samsung.tv.cobalt-yt", "name": "YouTube", "visible": True},
                {
                    "id": "xvvl3S1bTI.TizenBrewStandalone",
                    "name": "TizenBrewInstaller",
                    "visible": False,
                },
            ],
        }
    )
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": None,
            "running_apps": [
                {"id": "com.samsung.tv.cobalt-yt", "name": "YouTube", "visible": False},
                {
                    "id": "xvvl3S1bTI.TizenBrewStandalone",
                    "name": "TizenBrewInstaller",
                    "visible": False,
                },
            ],
        }
    )
    assert coord.tv_state.foreground_app is not None
    assert coord.tv_state.foreground_app.app_id == "xvvl3S1bTI.TizenBrewStandalone"
    assert coord.tv_state.foreground_app.name == "TizenBrewInstaller"


@pytest.mark.asyncio
async def test_refresh_apps_merges_store_apps_and_replaces_inferred_foreground() -> None:
    """Smart Hub apps (Netflix, Apple TV, Rakuten TV) merge without dupes and refresh live."""
    hass = HomeAssistant()
    coord = _make_coordinator(hass)
    coord.tv_state.power = PowerState.ON
    agent_mock = types.SimpleNamespace(
        connected=True,
        async_list_apps=AsyncMock(
            return_value=[
                AppInfo(app_id="kIciSQlYEM.plex", name="Plex - Free Movies \uff06 TV"),
                AppInfo(app_id="com.samsung.tv.cobalt-yt", name="YouTube"),
            ]
        ),
        async_call=AsyncMock(return_value={}),
        async_get_health=AsyncMock(return_value={"version": "0.5.0"}),
        async_set_store_apps=AsyncMock(),
    )
    coord.agent_client = agent_mock  # type: ignore[assignment]
    coord.ws_remote.set_token("paired-ws-token")
    coord.ws_remote.async_get_installed_apps = AsyncMock(  # type: ignore[method-assign]
        return_value=[
            {"appId": "111299001912", "name": "YouTube"},
            {"appId": "3201512006963", "name": "Plex"},
            {"appId": "11101200001", "name": "Netflix"},
            {"appId": "3201807016597", "name": "Apple TV"},
            {"appId": "3201511006428", "name": "Rakuten TV"},
        ]
    )

    await coord.async_refresh_apps()

    names = [a.name for a in coord.tv_state.installed_apps]
    assert "Netflix" in names
    assert "Apple TV" in names
    assert "Rakuten TV" in names
    # Existing Plex and YouTube must not be duplicated
    assert names.count("YouTube") == 1
    assert sum(1 for n in names if "plex" in n.lower()) == 1
    agent_mock.async_set_store_apps.assert_awaited_once()

    # Switching from one inferred app (Rakuten) to another newly spawned app (Apple TV) updates fg
    coord._handle_agent_event(
        {
            "type": "state_snapshot",
            "power": "on",
            "foreground_app": None,
            "running_apps": [{"id": "org.tizen.browser", "name": "Internet", "visible": None}],
        }
    )
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": None,
            "running_apps": [
                {"id": "org.tizen.browser", "name": "Internet", "visible": None},
                {"id": "3201511006428", "name": "Rakuten TV", "visible": None},
            ],
        }
    )
    assert coord.tv_state.foreground_app is not None
    assert coord.tv_state.foreground_app.name == "Rakuten TV"

    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": None,
            "running_apps": [
                {"id": "org.tizen.browser", "name": "Internet", "visible": None},
                {"id": "3201511006428", "name": "Rakuten TV", "visible": None},
                {"id": "3201807016597", "name": "Apple TV", "visible": None},
            ],
        }
    )
    assert coord.tv_state.foreground_app is not None
    assert coord.tv_state.foreground_app.name == "Apple TV"
