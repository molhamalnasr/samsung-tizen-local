"""TV generation profiles and capability priority registry."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .const import (
    DEFAULT_AGENT_PORT,
    DEFAULT_IP_CONTROL_PORT_2020PLUS,
    DEFAULT_IP_CONTROL_PORT_PRE2020,
    DEFAULT_PICTURE_MODES,
    DEFAULT_REST_PORT,
    DEFAULT_SOUND_MODES,
    DEFAULT_UPNP_PORT,
    DEFAULT_WS_PORT,
)


@dataclass(frozen=True, slots=True)
class TVProfile:
    """Describes adapter defaults and quirks for a Tizen TV generation."""

    profile_id: str
    display_name: str
    ip_control_port: int
    ip_control_fallback_port: int | None
    tls_legacy_fallback: bool
    ws_port: int
    rest_port: int
    upnp_port: int
    agent_port: int
    supports_direct_volume_probe: bool = True
    default_sound_modes: tuple[str, ...] = DEFAULT_SOUND_MODES
    default_picture_modes: tuple[str, ...] = DEFAULT_PICTURE_MODES
    # (listed app id, id that actually opens the app) for On-TV Agent launches.
    agent_launch_aliases: tuple[tuple[str, str], ...] = ()


TIZEN_5_2019 = TVProfile(
    profile_id="tizen_5_2019",
    display_name="Samsung Tizen 5.0 (2019 / Pre-2020, IP Control :1515)",
    ip_control_port=DEFAULT_IP_CONTROL_PORT_PRE2020,
    ip_control_fallback_port=DEFAULT_IP_CONTROL_PORT_2020PLUS,
    tls_legacy_fallback=True,
    ws_port=DEFAULT_WS_PORT,
    rest_port=DEFAULT_REST_PORT,
    upnp_port=DEFAULT_UPNP_PORT,
    agent_port=DEFAULT_AGENT_PORT,
    default_sound_modes=("Standard", "Amplify"),
    default_picture_modes=("Dynamic", "Standard", "Natural", "Movie"),
    # Launching com.samsung.tv.coba.internet reports success but opens nothing.
    agent_launch_aliases=(("com.samsung.tv.coba.internet", "org.tizen.browser"),),
)

TIZEN_55_TO_9_2020PLUS = TVProfile(
    profile_id="tizen_55_to_9_2020plus",
    display_name="Samsung Tizen 5.5-9+ (2020+, IP Control :1516)",
    ip_control_port=DEFAULT_IP_CONTROL_PORT_2020PLUS,
    ip_control_fallback_port=DEFAULT_IP_CONTROL_PORT_PRE2020,
    tls_legacy_fallback=True,
    ws_port=DEFAULT_WS_PORT,
    rest_port=DEFAULT_REST_PORT,
    upnp_port=DEFAULT_UPNP_PORT,
    agent_port=DEFAULT_AGENT_PORT,
)

GENERIC_FALLBACK = TVProfile(
    profile_id="generic_fallback",
    display_name="Samsung Tizen (Generic Local Profile)",
    ip_control_port=DEFAULT_IP_CONTROL_PORT_2020PLUS,
    ip_control_fallback_port=DEFAULT_IP_CONTROL_PORT_PRE2020,
    tls_legacy_fallback=True,
    ws_port=DEFAULT_WS_PORT,
    rest_port=DEFAULT_REST_PORT,
    upnp_port=DEFAULT_UPNP_PORT,
    agent_port=DEFAULT_AGENT_PORT,
)

PROFILES: dict[str, TVProfile] = {
    TIZEN_5_2019.profile_id: TIZEN_5_2019,
    TIZEN_55_TO_9_2020PLUS.profile_id: TIZEN_55_TO_9_2020PLUS,
    GENERIC_FALLBACK.profile_id: GENERIC_FALLBACK,
}

_MODEL_YEAR_RE = re.compile(r"^(\d{2})_")


def get_profile(profile_id: str | None) -> TVProfile:
    """Return a registered profile by ID or fallback."""
    if profile_id and profile_id in PROFILES:
        return PROFILES[profile_id]
    return GENERIC_FALLBACK


def detect_profile(rest_info: dict[str, Any] | None) -> TVProfile:
    """Select the best TVProfile from `:8001/api/v2/` device metadata."""
    if not rest_info:
        return GENERIC_FALLBACK
    device = rest_info.get("device") if isinstance(rest_info.get("device"), dict) else rest_info
    model = str(device.get("model") or "")
    match = _MODEL_YEAR_RE.match(model)
    if match:
        year = int(match.group(1))
        if year <= 19:
            return TIZEN_5_2019
        return TIZEN_55_TO_9_2020PLUS

    model_name = str(device.get("modelName") or "").upper()
    if any(tag in model_name for tag in ("Q70R", "Q60R", "Q80R", "Q90R", "RU", "NU", "MU")):
        return TIZEN_5_2019
    return GENERIC_FALLBACK
