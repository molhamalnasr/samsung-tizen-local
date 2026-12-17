"""Tests for TVProfile detection, coordinator state merging, and HA entities."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from custom_components.samsung_tizen_local.adapters.ip_control import (
    IPControlModeLockedError,
    IPControlUnsupportedError,
)
from custom_components.samsung_tizen_local.binary_sensor import (
    DaemonConnectedBinarySensor,
    IpControlConnectedBinarySensor,
)
from custom_components.samsung_tizen_local.coordinator import (
    SamsungTizenCoordinator,
    is_user_launchable_app,
)
from custom_components.samsung_tizen_local.media_player import SamsungTizenMediaPlayer
from custom_components.samsung_tizen_local.models import AppInfo, PowerState
from custom_components.samsung_tizen_local.profiles import (
    GENERIC_FALLBACK,
    TIZEN_5_2019,
    TIZEN_55_TO_9_2020PLUS,
    detect_profile,
)
from custom_components.samsung_tizen_local.remote import SamsungTizenRemote
from custom_components.samsung_tizen_local.select import (
    SoundbarSoundModeSelect,
    TVAudioOutputSelect,
    TVPictureModeSelect,
    TVSoundModeSelect,
)
from custom_components.samsung_tizen_local.sensor import (
    ActiveInputSensor,
    ForegroundAppSensor,
    TVProfileSensor,
)


def test_profile_detection() -> None:
    q70r = {"device": {"model": "19_MUSEM_QTV", "modelName": "GQ55Q70RGTXZG"}}
    p_q70r = detect_profile(q70r)
    assert p_q70r == TIZEN_5_2019
    assert p_q70r.ip_control_port == 1515

    frame_2024 = {"device": {"model": "24_PONTUS_FTV", "modelName": "QE55LS03D"}}
    p_frame = detect_profile(frame_2024)
    assert p_frame == TIZEN_55_TO_9_2020PLUS
    assert p_frame.ip_control_port == 1516

    assert detect_profile(None) == GENERIC_FALLBACK


@pytest.mark.asyncio
async def test_coordinator_merging_fallback_and_entities() -> None:
    hass = HomeAssistant()
    entry = ConfigEntry(entry_id="living_room_tv", data={"host": "192.168.1.100"})

    rest_mock = MagicMock()
    rest_mock.async_get_device_info = AsyncMock(
        return_value={
            "device": {
                "model": "19_MUSEM_QTV",
                "modelName": "GQ55Q70RGTXZG",
                "wifiMac": "aa:bb:cc:dd:ee:ff",
                "PowerState": "on",
            }
        }
    )
    rest_mock.async_kickstart_app = AsyncMock(return_value=True)

    ip_mock = MagicMock()
    ip_mock.async_get_tv_states = AsyncMock(
        return_value={"volume": 18, "mute": "muteOff", "inputSource": "HDMI1"}
    )
    ip_mock.async_get_volume = AsyncMock(
        side_effect=IPControlUnsupportedError("unsupported", code=-32001, permanent=True)
    )
    ip_mock.async_set_volume = AsyncMock(
        side_effect=IPControlUnsupportedError("unsupported", code=-32001, permanent=True)
    )
    ip_mock.async_set_input_source = AsyncMock(return_value="HDMI2")
    ip_mock.async_set_mute = AsyncMock(return_value=True)
    ip_mock.async_get_external_speakers = AsyncMock(return_value=[])

    upnp_mock = MagicMock()
    upnp_mock.async_get_volume = AsyncMock(return_value=22)
    upnp_mock.async_get_mute = AsyncMock(return_value=False)
    upnp_mock.async_set_volume = AsyncMock(return_value=35)

    ws_mock = MagicMock()
    ws_mock.async_send_key = AsyncMock()
    ws_mock.async_launch_app = AsyncMock()

    agent_mock = MagicMock()
    agent_mock.connected = True
    agent_mock.async_start = AsyncMock()
    agent_mock.async_stop = AsyncMock()
    agent_mock.async_list_apps = AsyncMock(
        return_value=[AppInfo(app_id="xvvl3S1TT1.TizenTubeStandalone", name="TizenTube")]
    )
    agent_mock.async_launch_app = AsyncMock()
    agent_mock.async_kill_app = AsyncMock(return_value=1)

    coord = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        rest_client=rest_mock,
        ip_control=ip_mock,
        ws_remote=ws_mock,
        upnp_volume=upnp_mock,
        agent_client=agent_mock,
    )

    await coord.async_request_refresh()
    # directVolumeControl returned permanent -32001, so UPnP fallback populated volume=22
    assert coord.tv_state.power == PowerState.ON
    assert coord.tv_state.volume == 22
    assert coord.tv_state.input_source == "HDMI1"
    assert coord.capabilities.ip_control_direct_volume is False

    # Agent push event sets foreground app immediately
    coord._handle_agent_connection(True)
    coord._handle_agent_event(
        {
            "type": "app_changed",
            "foreground_app": {"id": "xvvl3S1TT1.TizenTubeStandalone", "name": "TizenTube"},
            "running_apps": [
                {"id": "xvvl3S1TT1.TizenTubeStandalone", "name": "TizenTube", "visible": True}
            ],
        }
    )

    mp = SamsungTizenMediaPlayer(coord, entry)
    rem = SamsungTizenRemote(coord, entry)
    b_daemon = DaemonConnectedBinarySensor(coord, entry)
    b_ipc = IpControlConnectedBinarySensor(coord, entry)
    s_app = ForegroundAppSensor(coord, entry)
    s_in = ActiveInputSensor(coord, entry)
    s_prof = TVProfileSensor(coord, entry)

    assert mp.volume_level == pytest.approx(0.22)
    assert mp.app_name == "TizenTube"
    assert mp.app_id == "xvvl3S1TT1.TizenTubeStandalone"
    assert b_daemon.is_on is True
    assert b_daemon.extra_state_attributes == {"pairing_status": "paired"}
    assert b_ipc.is_on is True
    assert s_app.native_value == "TizenTube"
    assert s_app.extra_state_attributes["agent_paired"] is True
    assert s_in.native_value == "HDMI1"
    assert s_prof.native_value == "tizen_5_2019"
    assert rem.is_on is True

    # When agent is unpaired, diagnostic attributes distinguish unpaired from offline
    coord.agent_client = None
    assert b_daemon.extra_state_attributes["pairing_status"] == "unpaired"
    assert "Reconfigure" in b_daemon.extra_state_attributes["hint"]
    assert s_app.extra_state_attributes["agent_paired"] is False
    coord.agent_client = agent_mock

    # Volume set routes via UPnP fallback because directVolumeControl was permanently unsupported
    await mp.async_set_volume_level(0.35)
    upnp_mock.async_set_volume.assert_awaited_once_with(35)
    assert mp.volume_level == pytest.approx(0.35)

    # HDMI source switch routes via IP Control
    await mp.async_select_source("HDMI2")
    ip_mock.async_set_input_source.assert_awaited_once_with("HDMI2")

    # Remote app launch routes via Agent
    await rem.async_send_command(["app:xvvl3S1TT1.TizenTubeStandalone", "KEY_ENTER"])
    agent_mock.async_launch_app.assert_awaited_once_with("xvvl3S1TT1.TizenTubeStandalone")
    ws_mock.async_send_key.assert_awaited_once_with("KEY_ENTER")

    # Play, pause, and play_pause all use KEY_PLAY_BACK (Samsung Tizen 5.0 streaming
    # apps like YouTube, TizenTube, and Prime Video ignore KEY_PAUSE over :8002)
    ws_mock.async_send_key.reset_mock()
    await mp.async_media_play_pause()
    ws_mock.async_send_key.assert_awaited_once_with("KEY_PLAY_BACK")
    ws_mock.async_send_key.reset_mock()
    await mp.async_media_play()
    ws_mock.async_send_key.assert_awaited_once_with("KEY_PLAY_BACK")
    ws_mock.async_send_key.reset_mock()
    await mp.async_media_pause()
    ws_mock.async_send_key.assert_awaited_once_with("KEY_PLAY_BACK")

    # source_list filtering excludes system/background packages and keeps user apps
    coord.tv_state.installed_apps = [
        AppInfo(app_id="xvvl3S1TT1.TizenTubeStandalone", name="TizenTube", show=True),
        AppInfo(app_id="evKhCgZelL.AmazonIgnitionLauncher2", name="Prime Video", show=True),
        AppInfo(app_id="com.samsung.tv.cobalt-yt", name="Youtube", show=True),
        AppInfo(app_id="gz3rVzUIC7.IBOPlayer", name="IBOPlayer", show=True),
        AppInfo(app_id="com.samsung.tv.coba.internet", name="Internet", show=True),
        AppInfo(app_id="11101200001", name="Netflix", show=True),
        AppInfo(app_id="DotnetPolicyChecker", name="DotnetPolicyChecker", show=False),
        AppInfo(app_id="com.samsung.tv.coba.setting", name="Setting", show=True),
        AppInfo(app_id="com.samsung.tv.cobalt-app-5494", name="App", show=True),
        AppInfo(app_id="xvvl3S1TT1.StandaloneService", name="StandaloneService", show=True),
        AppInfo(app_id="A2STVStore.sdbservice", name="TV-Store service", show=True),
        AppInfo(app_id="ug-ttxUG-efl", name="ug-ttxUG-efl", show=True),
        AppInfo(app_id="capi-bnr-tv", name="bnr-service", show=True),
    ]
    sources = mp.source_list
    assert sources[:5] == ["TV", "HDMI1", "HDMI2", "HDMI3", "HDMI4"]
    assert set(sources[5:]) == {
        "IBOPlayer",
        "Internet",
        "Netflix",
        "Prime Video",
        "TizenTube",
        "Youtube",
    }
    assert (
        is_user_launchable_app(
            AppInfo(app_id="DotnetPolicyChecker", name="DotnetPolicyChecker", show=False)
        )
        is False
    )
    # Discontinued/stub Cobalt firmware wrappers and background *Service apps are excluded
    for excluded in (
        AppInfo(app_id="com.samsung.tv.cobalt-gpm", name="GooglePlayMovie", show=True),
        AppInfo(app_id="com.samsung.tv.cobalt-ytkids", name="YoutubeKids", show=True),
        AppInfo(app_id="com.samsung.tv.cobalt-yttv", name="YoutubeTV", show=True),
        AppInfo(app_id="AbCdEfGhIj.TCFBootCMP", name="TCF Boot CMP Service", show=True),
    ):
        assert is_user_launchable_app(excluded) is False
    assert (
        is_user_launchable_app(
            AppInfo(app_id="kIciSQlYEM.plex", name="Plex - Free Movies \uff06 TV", show=True)
        )
        is True
    )


@pytest.mark.asyncio
async def test_stage4_tv_settings_and_audio_routing() -> None:
    hass = HomeAssistant()
    entry = ConfigEntry(entry_id="living_room_tv", data={"host": "192.168.1.100"})

    rest_mock = MagicMock()
    rest_mock.async_get_device_info = AsyncMock(
        return_value={
            "device": {
                "model": "19_MUSEM_QTV",
                "modelName": "GQ55Q70RGTXZG",
                "PowerState": "on",
            }
        }
    )
    rest_mock.async_kickstart_app = AsyncMock(return_value=True)

    ip_mock = MagicMock()
    ip_mock.async_get_tv_states = AsyncMock(
        return_value={
            "volume": 16,
            "mute": "muteOff",
            "inputSource": "TV",
            "speakerSelect": "RCV-1",
            "soundMode": "Amplify",
            "pictureMode": "Natural",
        }
    )
    ip_mock.async_get_volume = AsyncMock(return_value=16)
    ip_mock.async_get_external_speakers = AsyncMock(
        return_value=[{"deviceName": "Q810GD (HDMI-eARC)", "deviceId": "RCV-1"}]
    )
    ip_mock.async_set_external_speaker = AsyncMock()
    ip_mock.async_set_speaker_select = AsyncMock(return_value="Internal")
    ip_mock.async_set_sound_mode = AsyncMock(return_value="Adaptive Sound")
    ip_mock.async_set_picture_mode = AsyncMock(return_value="Movie")

    ws_mock = MagicMock()
    upnp_mock = MagicMock()
    agent_mock = MagicMock()
    agent_mock.connected = False

    coord = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        rest_client=rest_mock,
        ip_control=ip_mock,
        ws_remote=ws_mock,
        upnp_volume=upnp_mock,
        agent_client=agent_mock,
    )
    await coord.async_request_refresh()

    sel_audio = TVAudioOutputSelect(coord, entry)
    sel_sound = TVSoundModeSelect(coord, entry)
    sel_picture = TVPictureModeSelect(coord, entry)

    assert sel_audio.available is True
    assert sel_audio.current_option == "Q810GD (HDMI-eARC)"
    assert "Internal" in sel_audio.options
    assert "AudioOut/Optical" in sel_audio.options
    assert "Q810GD (HDMI-eARC)" in sel_audio.options

    assert sel_sound.current_option == "Amplify"
    assert sel_sound.options == ["Standard", "Amplify"]
    assert sel_picture.current_option == "Natural"
    assert sel_picture.options == ["Dynamic", "Standard", "Natural", "Movie"]

    # Switching to discovered soundbar routes via externalSpeakerControl
    # and subsequent polls reporting generic "External" preserve the chosen external speaker name
    await sel_audio.async_select_option("Q810GD (HDMI-eARC)")
    ip_mock.async_set_external_speaker.assert_awaited_once_with("Q810GD (HDMI-eARC)", "RCV-1")
    assert sel_audio.current_option == "Q810GD (HDMI-eARC)"
    assert sel_sound.available is False

    ip_mock.async_get_tv_states = AsyncMock(
        return_value={
            "volume": 16,
            "mute": "muteOff",
            "inputSource": "TV",
            "speakerSelect": "External",
            "soundMode": "Amplify",
            "pictureMode": "Natural",
        }
    )
    await coord.async_request_refresh()
    assert sel_audio.current_option == "Q810GD (HDMI-eARC)"
    assert sel_sound.available is False

    # Switching back to TV speakers clears remembered external speaker and re-enables sound mode
    await sel_audio.async_select_option("Internal")
    ip_mock.async_set_speaker_select.assert_awaited_once_with("Internal")
    assert sel_audio.current_option == "Internal"
    assert sel_sound.available is True

    # Optical output disables TV Sound Mode select
    ip_mock.async_set_speaker_select = AsyncMock(return_value="AudioOut/Optical")
    await sel_audio.async_select_option("AudioOut/Optical")
    assert sel_audio.current_option == "AudioOut/Optical"
    assert sel_sound.available is False

    await sel_sound.async_select_option("Adaptive Sound")
    assert sel_sound.current_option == "Adaptive Sound"

    # Mode-locked (-32002) keeps existing pictureMode and keeps entity available
    ip_mock.async_set_picture_mode = AsyncMock(
        side_effect=IPControlModeLockedError("Failed", code=-32002)
    )
    await sel_picture.async_select_option("Movie")
    assert sel_picture.current_option == "Natural"
    assert sel_picture.available is True

    # Permanent unsupported (-32001) latches capability False
    ip_mock.async_set_picture_mode = AsyncMock(
        side_effect=IPControlUnsupportedError("Unsupported", code=-32001, permanent=True)
    )
    await sel_picture.async_select_option("Movie")
    assert sel_picture.available is False


@pytest.mark.asyncio
async def test_q_symphony_volume_delegation_and_no_volup_spam() -> None:
    hass = HomeAssistant()

    rest_mock = MagicMock()
    rest_mock.async_get_device_info = AsyncMock(
        return_value={
            "device": {
                "model": "19_MUSEM_QTV",
                "modelName": "GQ55Q70RGTXZG",
                "PowerState": "on",
            }
        }
    )
    rest_mock.async_kickstart_app = AsyncMock(return_value=True)

    ip_mock = MagicMock()
    ip_mock.async_get_tv_states = AsyncMock(
        return_value={"volume": 0, "mute": "muteOff", "speakerSelect": "Internal"}
    )
    ip_mock.async_get_volume = AsyncMock(return_value=0)
    ip_mock.async_set_volume = AsyncMock(
        side_effect=IPControlModeLockedError("Invalid operation", code=-32003)
    )
    ip_mock.async_get_external_speakers = AsyncMock(
        return_value=[{"deviceName": "[AV] Soundbar Q-Series(HDMI)", "deviceId": "RCV-1"}]
    )
    ip_mock.async_set_external_speaker = AsyncMock()
    ip_mock.async_set_speaker_select = AsyncMock()

    ws_mock = MagicMock()
    ws_mock.async_send_key = AsyncMock()
    upnp_mock = MagicMock()
    agent_mock = MagicMock()
    agent_mock.connected = False

    # 1. Without soundbar: mode-locked (-32003) volume write must NEVER fall back to KEY_VOLUP spam
    coord_no_sb = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        rest_client=rest_mock,
        ip_control=ip_mock,
        ws_remote=ws_mock,
        upnp_volume=upnp_mock,
        agent_client=agent_mock,
    )
    await coord_no_sb.async_request_refresh()
    await coord_no_sb.async_set_volume(10)
    ws_mock.async_send_key.assert_not_called()

    # Selecting generic "External" resolves cleanly to first HDMI external speaker
    await coord_no_sb.async_set_audio_output("External")
    ip_mock.async_set_external_speaker.assert_awaited_once_with(
        "[AV] Soundbar Q-Series(HDMI)", "RCV-1"
    )

    # 2. With connected & awake soundbar: mirrors volume and delegates writes to soundbar :1516
    sb_mock = MagicMock()
    sb_mock.host = "192.168.1.101"

    async def _poll_sb(sb_state):
        sb_state.connected = True
        sb_state.power = PowerState.ON
        sb_state.volume = 18
        sb_state.muted = False
        sb_state.sound_mode = "Adaptive Sound"
        sb_state.sound_modes = ["Standard", "Surround", "Adaptive Sound"]
        return sb_state

    sb_mock.async_poll_state = AsyncMock(side_effect=_poll_sb)
    sb_mock.async_set_volume = AsyncMock(return_value=10)

    coord_with_sb = SamsungTizenCoordinator(
        hass,
        host="192.168.1.100",
        name="Living room TV",
        mac="aa:bb:cc:dd:ee:ff",
        profile=TIZEN_5_2019,
        rest_client=rest_mock,
        ip_control=ip_mock,
        ws_remote=ws_mock,
        upnp_volume=upnp_mock,
        agent_client=agent_mock,
        soundbar_host="192.168.1.101",
        soundbar_client=sb_mock,
    )
    await coord_with_sb.async_request_refresh()
    assert coord_with_sb.tv_state.volume == 18

    await coord_with_sb.async_set_volume(10)
    sb_mock.async_set_volume.assert_awaited_once_with(10)
    assert coord_with_sb.tv_state.volume == 10
    ws_mock.async_send_key.assert_not_called()

    # 3. Empty speakerSelect ("") when Q-Symphony is enabled maps to "TV + Soundbar"
    ip_mock.async_get_tv_states.return_value = {
        "volume": 0,
        "mute": "muteOff",
        "speakerSelect": "",
    }
    await coord_with_sb.async_request_refresh()
    assert coord_with_sb.tv_state.speaker_select == "TV + Soundbar"
    entry = ConfigEntry(entry_id="living_room_tv", data={"host": "192.168.1.100"})
    audio_select = TVAudioOutputSelect(coord_with_sb, entry)
    sound_select = TVSoundModeSelect(coord_with_sb, entry)
    assert "TV + Soundbar" in audio_select.options
    assert audio_select.current_option == "TV + Soundbar"
    assert sound_select.available is False

    ip_mock.async_set_external_speaker.reset_mock()
    ip_mock.async_set_speaker_select.reset_mock()
    await coord_with_sb.async_set_audio_output("TV + Soundbar")
    ip_mock.async_set_external_speaker.assert_not_called()
    ip_mock.async_set_speaker_select.assert_not_called()

    # Soundbar sound modes narrow to Adaptive Sound & Game while Q-Symphony is active
    sb_sound_select = SoundbarSoundModeSelect(coord_with_sb, entry)
    assert coord_with_sb.get_soundbar_sound_mode_options() == ["Adaptive Sound", "Game"]
    assert sb_sound_select.options == ["Adaptive Sound", "Game"]

    # Switching off Q-Symphony restores all 4 Soundbar sound modes
    coord_with_sb.tv_state.speaker_select = "[AV] Soundbar Q-Series(HDMI)"
    assert coord_with_sb.get_soundbar_sound_mode_options() == [
        "Standard",
        "Surround",
        "Game",
        "Adaptive Sound",
    ]
