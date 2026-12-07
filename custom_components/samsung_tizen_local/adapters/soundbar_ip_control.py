"""Samsung Q-Series Soundbar HTTPS JSON-RPC 2.0 (:1516) local adapter."""

from __future__ import annotations

from typing import Any

from ..const import (
    DEFAULT_SOUNDBAR_PORT,
    SOUNDBAR_INPUT_SOURCES,
    SOUNDBAR_SOUND_MODES,
)
from ..models import PowerState, SoundbarState
from .ip_control import (
    CMD_TIMEOUT,
    IPControlAuthError,
    IPControlError,
    IPControlModeLockedError,
    IPControlTransportError,
    IPControlUnsupportedError,
    SamsungIPControlClient,
    priority_requests,
)


def _map_label_or_wire(value: str, mapping: dict[str, str], *, to_wire: bool) -> str:
    clean = value.strip()
    if to_wire:
        for label, wire in mapping.items():
            if clean.casefold() in (label.casefold(), wire.casefold()):
                return wire
        return clean.upper()
    for label, wire in mapping.items():
        if clean.casefold() in (label.casefold(), wire.casefold()):
            return label
    return clean


def soundbar_sound_mode_to_label(wire: str) -> str:
    """Map firmware soundMode string (e.g. 'ADAPTIVE') to friendly label."""
    return _map_label_or_wire(wire, SOUNDBAR_SOUND_MODES, to_wire=False)


def soundbar_sound_mode_to_wire(label_or_wire: str) -> str:
    """Map friendly soundMode label (e.g. 'Adaptive Sound') to firmware value."""
    return _map_label_or_wire(label_or_wire, SOUNDBAR_SOUND_MODES, to_wire=True)


def soundbar_input_to_label(wire: str) -> str:
    """Map firmware inputSource string (e.g. 'OPTICAL') to friendly label."""
    return _map_label_or_wire(wire, SOUNDBAR_INPUT_SOURCES, to_wire=False)


def soundbar_input_to_wire(label_or_wire: str) -> str:
    """Map friendly input label (e.g. 'Optical') to firmware value."""
    return _map_label_or_wire(label_or_wire, SOUNDBAR_INPUT_SOURCES, to_wire=True)


def _parse_bool_mute(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low in ("muteon", "true", "on", "1"):
            return True
        if low in ("muteoff", "false", "off", "0"):
            return False
    raise IPControlError(f"Unexpected soundbar mute value: {raw!r}")


class SamsungSoundbarIPControlClient(SamsungIPControlClient):
    """HTTPS JSON-RPC 2.0 client for Samsung Q-Series Soundbars (:1516)."""

    def __init__(
        self,
        host: str,
        *,
        port: int = DEFAULT_SOUNDBAR_PORT,
        token: str | None = None,
        tls_legacy_fallback: bool = True,
    ) -> None:
        super().__init__(
            host,
            port=port,
            token=token,
            tls_legacy_fallback=tls_legacy_fallback,
        )

    async def _async_soundbar_request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = CMD_TIMEOUT,
    ) -> dict[str, Any]:
        """Execute JSON-RPC call with automatic self-healing AccessToken pairing."""
        if not self._token:
            await self.async_pair()
        try:
            return await self._async_request(method, params, timeout=timeout)
        except IPControlAuthError:
            await self.async_pair()
            return await self._async_request(method, params, timeout=timeout)

    async def async_get_power_state(self, *, timeout: float = CMD_TIMEOUT) -> str:
        result = await self._async_soundbar_request("powerControl", timeout=timeout)
        return str(result.get("power") or "unknown")

    async def async_power_on(self) -> str:
        with priority_requests():
            result = await self._async_soundbar_request("powerControl", {"power": "powerOn"})
        return str(result.get("power") or "powerOn")

    async def async_power_off(self) -> str:
        with priority_requests():
            result = await self._async_soundbar_request("powerControl", {"power": "powerOff"})
        return str(result.get("power") or "powerOff")

    async def async_get_volume(self) -> int:
        try:
            result = await self._async_soundbar_request("volumeControl")
        except IPControlUnsupportedError:
            result = await self._async_soundbar_request("getVolume")
        return self._parse_volume(result)

    async def async_set_volume(self, volume: int) -> int:
        level = int(volume)
        if not 0 <= level <= 100:
            raise IPControlError(f"Soundbar volume must be 0..100, got {level}")
        with priority_requests():
            result = await self._async_soundbar_request("volumeControl", {"volume": level})
        return self._parse_volume(result, fallback=level)

    async def async_get_mute(self) -> bool:
        try:
            result = await self._async_soundbar_request("muteControl")
        except IPControlUnsupportedError:
            result = await self._async_soundbar_request("getMute")
        return _parse_bool_mute(result.get("mute"))

    async def async_set_mute(self, mute: bool) -> bool:
        target = bool(mute)
        with priority_requests():
            result = await self._async_soundbar_request("muteControl", {"mute": target})
        if "mute" in result:
            return _parse_bool_mute(result["mute"])
        return target

    async def async_get_input_source(self) -> str:
        result = await self._async_soundbar_request("inputSelectControl")
        raw = self._parse_str_field(result, "inputSource", "inputSelectControl")
        return soundbar_input_to_label(raw)

    async def async_set_input_source(self, source: str) -> str:
        wire = soundbar_input_to_wire(source)
        with priority_requests():
            result = await self._async_soundbar_request("inputSelectControl", {"inputSource": wire})
        if result.get("success") is False:
            raise IPControlModeLockedError(f"Soundbar rejected inputSource {wire!r}: {result!r}")
        return soundbar_input_to_label(str(result.get("inputSource") or wire))

    async def async_get_sound_mode(self) -> str:
        result = await self._async_soundbar_request("soundModeControl")
        raw = self._parse_str_field(result, "soundMode", "soundModeControl")
        return soundbar_sound_mode_to_label(raw)

    async def async_set_sound_mode(self, mode: str) -> str:
        wire = soundbar_sound_mode_to_wire(mode)
        with priority_requests():
            result = await self._async_soundbar_request("soundModeControl", {"soundMode": wire})
        return soundbar_sound_mode_to_label(str(result.get("soundMode") or wire))

    async def async_get_codec(self) -> str:
        result = await self._async_soundbar_request("getCodec")
        return str(result.get("codec") or "")

    async def async_poll_state(self, state: SoundbarState) -> SoundbarState:
        """Poll soundbar `:1516` getters into a SoundbarState without raising transport errors."""
        try:
            raw_power = await self.async_get_power_state()
        except (IPControlTransportError, IPControlError) as exc:
            state.connected = False
            state.last_error = str(exc)
            return state

        state.connected = True
        state.last_error = None
        low_power = raw_power.lower()
        if low_power in ("poweron", "on"):
            state.power = PowerState.ON
        elif low_power in ("poweroff", "standby", "off"):
            state.power = PowerState.STANDBY
        else:
            state.power = PowerState.UNKNOWN

        for getter, apply_fn in (
            (self.async_get_volume, lambda v: setattr(state, "volume", v)),
            (self.async_get_mute, lambda m: setattr(state, "muted", m)),
            (
                self.async_get_input_source,
                lambda src: _apply_learned(state, "input_source", "input_sources", src),
            ),
            (
                self.async_get_sound_mode,
                lambda mode: _apply_learned(state, "sound_mode", "sound_modes", mode),
            ),
            (self.async_get_codec, lambda codec: setattr(state, "codec", codec or None)),
        ):
            try:
                apply_fn(await getter())
            except (IPControlUnsupportedError, IPControlModeLockedError, IPControlError):
                pass
        return state


def _apply_learned(state: SoundbarState, field_name: str, list_name: str, value: str) -> None:
    if not value:
        return
    setattr(state, field_name, value)
    items: list[str] = getattr(state, list_name)
    if value not in items:
        items.append(value)
