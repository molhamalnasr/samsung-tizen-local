"""Constants for Samsung Tizen Local."""

from __future__ import annotations

DOMAIN = "samsung_tizen_local"

CONF_MAC = "mac"
CONF_PROFILE_ID = "profile_id"
CONF_IP_CONTROL_PORT = "ip_control_port"
CONF_IP_CONTROL_TOKEN = "ip_control_token"
CONF_WS_PORT = "ws_port"
CONF_WS_TOKEN = "ws_token"
CONF_AGENT_PORT = "agent_port"
CONF_AGENT_TOKEN = "agent_token"
CONF_AGENT_PAIR_CODE = "agent_pair_code"
CONF_UNLINK_AGENT = "unlink_agent"
CONF_UPNP_PORT = "upnp_port"
CONF_KICKSTART_AGENT = "kickstart_agent"
CONF_POLL_STORE_APPS = "poll_store_apps"
CONF_AGENT_APP_ID = "agent_app_id"
CONF_SOUNDBAR_HOST = "soundbar_host"
CONF_SOUNDBAR_PORT = "soundbar_port"
CONF_SOUNDBAR_NAME = "soundbar_name"
CONF_SOUNDBAR_TOKEN = "soundbar_token"
CONF_SOUNDBAR_MODEL = "soundbar_model"

DEFAULT_NAME = "Samsung TV"
DEFAULT_REST_PORT = 8001
DEFAULT_WS_PORT = 8002
DEFAULT_IP_CONTROL_PORT_PRE2020 = 1515
DEFAULT_IP_CONTROL_PORT_2020PLUS = 1516
DEFAULT_AGENT_PORT = 8765
DEFAULT_UPNP_PORT = 9197
DEFAULT_SOUNDBAR_PORT = 1516
DEFAULT_SOUNDBAR_NAME = "Samsung Soundbar"
DEFAULT_AGENT_APP_ID = "stlAgent01.SamsungTizenLocalAgent"

SOUNDBAR_SOUND_MODES = {
    "Standard": "STANDARD",
    "Surround": "SURROUND",
    "Game": "GAME",
    "Adaptive Sound": "ADAPTIVE",
}
SOUNDBAR_Q_SYMPHONY_SOUND_MODES = ("Adaptive Sound", "Game")
SOUNDBAR_INPUT_SOURCES = {
    "ARC": "ARC",
    "eARC": "E_ARC",
    "HDMI In": "HDMI_IN1",
    "Digital In (Optical)": "D_IN",
    "Bluetooth": "BT",
}

DEFAULT_POLL_INTERVAL_SECONDS = 15
AGENT_RECONNECT_MIN_SECONDS = 1.5
AGENT_RECONNECT_ON_MAX_SECONDS = 5.0
AGENT_RECONNECT_MAX_SECONDS = 30.0
AGENT_WS_HEARTBEAT_SECONDS = 8.0

DEFAULT_HDMI_SOURCES = ("TV", "HDMI1", "HDMI2", "HDMI3", "HDMI4")
HDMI_KEY_FALLBACK = {
    "TV": "KEY_TV",
    "HDMI1": "KEY_HDMI1",
    "HDMI2": "KEY_HDMI2",
    "HDMI3": "KEY_HDMI3",
    "HDMI4": "KEY_HDMI4",
}

SPEAKER_SELECT_OPTIONS = ("Internal", "External", "AudioOut/Optical")
DEFAULT_PICTURE_MODES = ("Dynamic", "Standard", "Natural", "Movie", "FilmmakerMode", "Eco")
DEFAULT_SOUND_MODES = ("Standard", "Adaptive Sound", "Amplify", "Optimized", "Movie")
EXTERNAL_SPEAKER_POLL_INTERVAL_SECONDS = 60.0
MOBILEBFF_POLL_INTERVAL_SECONDS = 60.0
MOBILEBFF_DIAGNOSTIC_KEYS = ("gamemode", "sleeptimer", "energysavingsolution")

OFFICIAL_YOUTUBE_APP_IDS = (
    "111299001912",
    "9Ur5IzDKqV.TizenYouTube",
    "com.samsung.tv.cobalt-yt",
)
DEFAULT_TIZENTUBE_APP_ID = "xvvl3S1TT1.TizenTubeStandalone"

AMBIENT_MODE_APP_IDS = (
    "com.samsung.tv.ambientsetting",
    "com.samsung.tv.ambient",
    "com.samsung.tv.ambientapp",
)
AMBIENT_SETTINGS_APP_ID = "com.samsung.tv.ambientsetting"
AMBIENT_SLEEP_OPTIONS = ("Off", "1 hour", "2 hours", "3 hours", "4 hours")
AMBIENT_SLEEP_SECONDS = {
    "Off": 0,
    "1 hour": 3600,
    "2 hours": 7200,
    "3 hours": 10800,
    "4 hours": 14400,
}

PLATFORMS = [
    "media_player",
    "remote",
    "select",
    "switch",
    "binary_sensor",
    "sensor",
    "button",
    "notify",
    "update",
]
