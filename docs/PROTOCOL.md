# Wire Protocol & Adapter Contract (`v1`)

## 1. On-TV Agent (`tv-agent`, Port `8765`)

### 1.1 Transport & Authentication
- **Listener:** Plain HTTP/1.1 + RFC6455 WebSocket on `0.0.0.0:8765` (LAN only).
- **Error Diagnostics Server:** Loopback-only HTTP on `127.0.0.1:8766` (`GET /error`, `GET /error?clear=1`).
- **Dual-Gate Auth:**
  1. **Source IP Allowlist:** Normalized IPv4 (stripping `::ffff:` prefix) must be present in `config.allowed_ips` (default `["127.0.0.1"]` in generic unpaired builds until Pair Mode locks to Home Assistant's IP). Non-matching sockets are destroyed immediately before HTTP parsing (except `POST /pair` while 60s Pair Mode is active).
  2. **Bearer Token:** Every HTTP request and WebSocket `Upgrade` must include header:
     ```http
     Authorization: Bearer <64-hex-char-token>
     ```
     Verified with constant-time byte comparison. Missing/invalid tokens return `401 Unauthorized`.
- **Loopback-Only UI & Pairing Control Routes (`127.0.0.1` / `::1`):**
  - `GET /local-status`: Returns runtime status, `paired` boolean, active `pairing` window state/countdown, and masked `token_preview` (`"ab12cd..."`).
  - `POST /local-pair/start`: Starts a 60-second pairing window with a random 6-digit code (`{"ok": true, "code": "482917", "expires_in_s": 60}`).
  - `POST /local-pair/cancel`: Cancels the active pairing window (`{"ok": true}`).
  - `POST /local-pair/unpair`: Clears stored pairing (`paired: false`, resets `allowed_ips` to `["127.0.0.1"]`, rotates `token`, persists to `apps_rw`, and closes active WS clients) (`{"ok": true, "paired": false}`).
  - `GET /local-display`: Returns the active on-TV alert or live camera viewer state (`active`, `mode`, `seq`, `title`, `message`, `severity`, `image_url`, `cameras`, `caption`, `duration_s`, `remaining_s`).
  - `POST /local-display/dismiss`: Clears the active display state and broadcasts `display_closed` (`reason: "dismissed"`) over `/ws`.
- **LAN Pairing Handshake (`POST /pair`):**
  - Active **only** during the 60-second window (max 5 failed guesses before auto-cancel). Accepts `{"code": "482917"}`, binds `config.allowed_ips` to `[<client_ip>, "127.0.0.1"]`, rotates `config.token` to a fresh 64-hex-char secret, persists to `/opt/usr/home/owner/apps_rw/<pkg>/data/config.json` (`source: "tv_ui"`, `paired: true`), and returns `200 {"ok": true, "token": "<64-hex>", "allowed_ip": "<client_ip>", "port": 8765}`.

### 1.2 HTTP Endpoints
- `GET /health` → `200 OK`
  ```json
  {
    "ok": true,
    "v": 1,
    "node": "v4.4.3",
    "uptime_s": 42,
    "ws_clients": 1,
    "capabilities": {
      "tizen_version": "5.0",
      "model": "19_MUSEM_QTV",
      "has_application": true,
      "has_systeminfo": true,
      "has_power": true,
      "has_tvaudiocontrol": false,
      "has_tvwindow": false,
      "has_webapis": false
    }
  }
  ```
- `GET /state` → `200 OK`
  *(Returns full power/app snapshot below.)*
- `POST /unpair` → `200 OK` *(requires allowed IP + valid Bearer token)*
  Clears stored pairing (`paired: false`, resets `allowed_ips` to `["127.0.0.1"]`, rotates `token`, persists to `apps_rw`, and closes active WS clients), returning `{"ok": true, "paired": false}`. Called best-effort by Home Assistant when unlinking the On-TV Agent.
  ```json
  {
    "ok": true,
    "v": 1,
    "power": "on",
    "foreground_app": {
      "id": "xvvl3S1TT1.TizenTubeStandalone",
      "package_id": "xvvl3S1TT1",
      "name": "TizenTube"
    },
    "running_apps": [
      {
        "id": "xvvl3S1TT1.TizenTubeStandalone",
        "package_id": "xvvl3S1TT1",
        "name": "TizenTube",
        "visible": true
      }
    ],
    "tv_info": {
      "name": "[TV] Living room TV",
      "model": "19_MUSEM_QTV",
      "model_name": "GQ55Q70RGTXZG",
      "power_state": "on"
    },
    "ts": 1796330000000
  }
  ```

### 1.3 WebSocket `/ws` (`v: 1`)
Upon successful upgrade, the TV immediately sends a `state_snapshot` message.

#### TV → HA Push Events
- `state_snapshot`: Full state payload (`version`, `power`, `foreground_app`, `running_apps`, `tv_info`, `playback`, `ts`).
- `app_changed`: Emitted whenever `foreground_app` or `running_apps` changes (`foreground_app`, `previous_app`, `running_apps`, `ts`).
- `power_changed`: Emitted whenever `power` changes (`power`, `previous_power`, `ts`).
- `playback_changed`: Emitted whenever `/proc/interrupts` video decoder IRQ monitoring detects a debounced transition (`playback: {"state": "playing" | "paused" | "none", "line": "...", "rate": 50}`, `ts`).
- `display_closed`: Emitted whenever an active full-screen TV alert or live camera display expires, is dismissed via the TV remote, or is cleared (`reason: "expired" | "dismissed" | "cleared"`, `id`, `seq`, `ts`).
- `pong`: Heartbeat response (`{"v": 1, "type": "pong", "ts": ...}`).
- `rpc_result`: Response correlated by `id` (`{"v": 1, "type": "rpc_result", "id": "...", "ok": true, "result": {...}}` or `"ok": false, "error": "..."}`).

#### HA → TV RPC Commands
```json
{ "id": "req-1", "cmd": "list_apps", "params": {} }
```
Supported `cmd` values:
- `get_state` → returns current snapshot.
- `list_apps` → returns installed apps (`id`, `package_id`, `name`, `show`).
- `launch_app` (`params: {"app_id": "...", "operation": "...", "uri": "...", "app_control_data": [{"key": "module", "value": ["..."]}]}`) → launches via `tizen.application.launchAppControl` with optional `ApplicationControlData` (used for 100% local TizenTube deep links) or fallback `launch`.
- `kill_app` (`params: {"app_id": "..."}`) → kills matching running contexts via `tizen.application.kill(contextId)`.
- `probe_capabilities` → returns runtime API/Tizen/Node capabilities.
- `probe_interrupts` → returns detected `/proc/interrupts` playback IRQ line, current playback state, and active non-zero IRQ entries for hardware calibration.
- `set_store_apps` (`params: {"apps": [{"appId": "...", "name": "..."}]}`) → maps Samsung Store numeric IDs from `:8002 ed.installedApp.get` for accurate foreground app tracking.
- `show_display` (`params: {"mode": "message" | "camera", "title": "...", "message": "...", "severity": "info" | "success" | "warning" | "alert", "image_url": "...", "cameras": [...], "caption": "...", "duration": 12, "ui_app_id": "...", "launch_ui": true}`) → stores the active display payload, schedules auto-expiry, and launches `tv-agent/index.html`.
- `update_display` (`params: {"id": "...", "title": "...", "message": "...", "severity": "...", "image_url": "...", "caption": "...", "duration": ...}`) → updates an active display in place without relaunching the UI.
- `clear_display` (`params: {"reason": "cleared"}`) → dismisses any active alert or camera view and emits `display_closed`.
- `ping` → emits `pong` (or `rpc_result` when `id` is supplied).

---

## 2. Samsung Consumer IP Control JSON-RPC 2.0 (`:1515` / `:1516`)

- **Endpoint:** `POST https://<tv_ip>:<port>/` (`1515` for 2019 & earlier, `1516` for 2020+).
- **TLS:** Self-signed server cert (`CERT_NONE`), TLSv1.2 with weak DH group on Tizen 5.0 (`DEFAULT:@SECLEVEL=0` fallback required on OpenSSL 3).
- **Required Headers:** `Accept: application/json` and `Content-Type: application/json` (omitting `Accept` causes HTTP `400 Bad Request`).
- **Methods Used:**
  - `createAccessToken` (no `params`) → returns `{"AccessToken": "..."}` after user accepts on-screen prompt.
  - `powerControl` (`{}` or `{"power": "powerOn" | "powerOff" | "reboot"}`).
  - `getTVStates` (`{}`) → returns `speakerSelect`, `volume`, `mute`, `pictureMode`, `soundMode`, `inputSource`.
  - `directVolumeControl` (`{}` or `{"volume": 0..100}`).
  - `volumeUpDnControl` (`{"control": "volumeUp" | "volumeDn"}`).
  - `muteControl` (`{}` or `{"mute": "muteOn" | "muteOff"}`).
  - `inputSourceControl` (`{"inputSource": "HDMI1" | "HDMI2" | "HDMI3" | "HDMI4" | "TV"}`).
  - `remoteKeyControl` (`{"remoteKey": "KEY_..."}`).
  - `speakerSelectControl` (`{}` / `{"speakerSelect": "Internal" | "External" | "AudioOut/Optical"}`).
  - `externalSpeakerControl` (`{}` → `[{"deviceName": "...", "deviceId": "..."}]`, setter `{"deviceName": "...", "deviceId": "..."}`).
  - `soundModeControl` (`{}` / `{"soundMode": "..."}`).
  - `pictureModeControl` (`{}` / `{"pictureMode": "..."}`).
  - `getVideoStates` (`{}`), `getDeviceInformation` (`{}` — `-32601` on 2019 `GQ55Q70RGTXZG`).
- **Error Code Mapping:**
  - `-32010`, `-32700` (when `AccessToken` was sent): `IPControlAuthError` (re-pair required).
  - `-32001`: `IPControlUnsupportedError(permanent=True)` (model does not support method).
  - `-32601`: `IPControlUnsupportedError(permanent=False)` (method absent or inactive in current mode).
  - `-32002`, `-32003`: `IPControlModeLockedError` (state/mode-locked retryable failure).

---

## 3. Samsung Q-Series Soundbar IP Control JSON-RPC 2.0 (`:1516`, Verified on `HW-Q810GD`)

- **Prerequisite:** Enable **IP Control** inside the SmartThings mobile app under the soundbar settings (otherwise `:1516` remains closed).
- **Endpoint:** `POST https://<soundbar_ip>:1516/` with `Accept: application/json` and `Content-Type: application/json`, TLSv1.2 (`ECDHE-RSA-AES256-GCM-SHA384`).
- **Methods Verified on `HW-Q810GD` (`24_MT8532_AISPK`, `SAT-MT8532D24WWC-1072.1`):**
  - `createAccessToken` (no params) → returns `{"AccessToken": "..."}` immediately (auto-granted; client re-pairs automatically on `-32010`/`-32700`).
  - `powerControl` (`{}` / `{"power": "powerOn" | "powerOff"}`) → returns `{"power": "powerOn"}`.
  - `volumeControl` (`{}` / `{"volume": 0..100}`) & `getVolume` → returns `{"volume": "18"}`.
  - `muteControl` (`{}` / `{"mute": true | false}`) & `getMute` → returns `{"mute": false}` (boolean).
  - `inputSelectControl` (`{}` / `{"inputSource": "ARC" | "E_ARC" | "HDMI_IN1" | "D_IN" | "BT"}`) → returns `{"inputSource": "ARC"}` on GET and `{"success": true|false}` on SET.
  - `soundModeControl` (`{}` / `{"soundMode": "STANDARD" | "SURROUND" | "GAME" | "ADAPTIVE"}`) → returns `{"soundMode": "ADAPTIVE"}`.
  - `getCodec` (`{}`) → returns `{"codec": "PCM"}`.
  - `remoteKeyControl` (`{"remoteKey": "..."}`).
- **Firmware Limitations Observed (`-32601 Method not found`):**
  - Subwoofer/woofer level, bass/treble/equalizer, per-channel levels, Night Mode, AVA, Bass Boost, and SpaceFit Sound are **not** exposed on local `:1516` JSON-RPC in firmware `SAT-MT8532D24WWC-1072.1` (they remain SmartThings/OCF-only over `:10001` mutual TLS or SmartThings cloud).

---

## 4. TV UPnP Media & TTS Casting (`AVTransport:1`, Port `9197`)

- **Endpoint:** `POST http://<tv_ip>:9197/upnp/control/AVTransport1` (same port as `RenderingControl:1` volume fallback).
- **Required Headers:** `Content-Type: text/xml; charset="utf-8"` and `SOAPAction: "urn:schemas-upnp-org:service:AVTransport:1#<Action>"`.
- **Actions Used:**
  - `Stop` (`InstanceID=0`): Best-effort reset of any prior DLNA session before loading a new URI.
  - `SetAVTransportURI` (`InstanceID=0`, `CurrentURI`, `CurrentURIMetaData`): Loads an HTTP media/TTS URL with XML-escaped DIDL-Lite metadata (`upnp:class` mapped from MIME type: `audioItem.musicTrack`, `videoItem`, or `imageItem.photo`).
  - `Play` (`InstanceID=0`, `Speed=1`): Starts playback immediately on the TV's native Media Player.
  - `GetTransportInfo` (`InstanceID=0`): Returns `CurrentTransportState` (`PLAYING`, `TRANSITIONING`, `STOPPED`, `NO_MEDIA_PRESENT`).
- **Home Assistant `media_player.play_media` & `announce=True` Restore:**
  - `media_type="app"` launches a Tizen app via the On-TV Agent (or `:8001` REST fallback).
  - `media-source://` URIs (including Home Assistant TTS engines and Local Media) are resolved via `media_source.async_resolve_media()` and `async_process_play_media_url()`.
  - When `announce=True` is passed (for example from `tts.speak`), the coordinator snapshots the current foreground Tizen app (via the On-TV Agent) or active HDMI/TV input before casting, polls `GetTransportInfo` until playback finishes (bounded by a 60 s safety timeout), and automatically restores the previous app or input.

---

## 5. Advanced `:8002` Remote, Pointer, Text & URL / YouTube Casting

- **Keyboard Text Input (`SendInputString` / `SendInputEnd`):** Base64-encoded UTF-8 text typed into any focused on-screen keyboard over `wss://<tv>:8002/api/v2/channels/samsung.remote.control`.
- **Pointer / Mouse (`ProcessMouseDevice`):** Relative `Move` (`Position: {x, y}`), `LeftClick`, `RightClick`, and `Click` with `MOUSE_WHEEL_FORWARD` / `MOUSE_WHEEL_BACKWARD`.
- **Key Sequences & Hold (`SendRemoteKey`):** `Click` sequences over one WebSocket session, or `Press` → sleep → `Release` for long-press actions (`hold_key`).
- **Browser URL Launch:** `ed.apps.launch` (`action_type: "NATIVE_LAUNCH"`, `appId: "org.tizen.browser"`, `metaTag: "<url>"`).
- **YouTube Deep Links (`open_url`):**
  - **TizenTube (`tizentube` / `auto`):** 100% local via On-TV Agent `launch_app` with `ApplicationControlData("module", [JSON.stringify({moduleName: "@foxreis/tizentube", moduleType: "npm", args: "v=...&list=...&t=..."})])`.
  - **Official YouTube (`youtube` / `auto`):** Local DIAL launch (`POST http://<tv>:7678/ws/apps/YouTube`) to obtain `<screenId>`, followed by YouTube Lounge `get_lounge_token_batch` → `bc/bind` → `setPlaylist`.

---

## 6. Samsung The Frame Art Mode (`com.samsung.art-app`, Port `8002`)

- **Auto-Detection:** `:8001/api/v2/` reports `device.FrameTVSupport == "true"`.
- **Channel:** `wss://<tv_ip>:8002/api/v2/channels/com.samsung.art-app?name=<b64>&token=<ws_token>`. Wait for `ms.channel.ready` (capturing any rotated token from `ms.channel.connect`).
- **Request / Reply Framing:**
  - Emit `ms.channel.emit` with `event: "art_app_request"`, `to: "host"`, and JSON-encoded `data` carrying `"request"`, `"id"`, and `"request_id"` (dual IDs ensure compatibility across both pre-2022 and 2022–2025+ Frame models).
  - Match incoming `d2d_service_message` frames whose decoded JSON `request_id` (or `id`) matches the request UUID.
- **Supported Operations:** `get_artmode_status`, `set_artmode_status`, `get_current_artwork`, `get_content_list`, `select_image`, `change_matte`, `delete_image_list`, and `send_image`.
- **Binary D2D Artwork Upload (`send_image`):**
  1. Emit `send_image` with `file_type` (`jpg` / `png`), `file_size`, `matte_id`, `portrait_matte_id`, and `conn_info: {"d2d_mode": "socket", ...}`.
  2. Wait for `ready_to_use` containing `conn_info: {"ip", "port", "key", "secured"}`.
  3. Open a raw TCP socket (wrapped with `ssl.SSLContext` **without SNI** when `secured` is true), write a 4-byte big-endian header length + UTF-8 JSON header (`fileLength`, `fileType`, `secKey`) + raw JPEG/PNG bytes, then await `image_added` for the new `content_id`.

---

## 7. Optional `com.samsung.tv.mobilebff` Channel (`wss://<TV_IP>:8002`)

Supported on newer Samsung TVs (2022–2026 Tizen 6.5–9.0); automatically probed once and permanently disabled with zero ongoing overhead on unsupported older TVs (e.g., 2019 Tizen 5.0 Q70R where `isHost` is `false`).

- **Endpoint:** `wss://<TV_IP>:8002/api/v2/channels/com.samsung.tv.mobilebff?name=<base64>&token=<token>`
- **Event Envelope:** `ms.channel.emit` with `event: "/sec/tv/appdata/mobilebff"`, `to: "host"`, and stringified JSON `data` (`version: "0.2"`, `id`, `seqId`, `params`, `timeout`).
- **Commands used:**
  - `get.extsources` → returns custom HDMI/TV input labels (`sourceId: "s/source.layer.hdmi@HDMI1"`, `title: "PlayStation 5"`, `currentSource`, `powerState`).
  - `launch.extsource` (`{"requestId": "<sourceId>"}`) → direct input switching by MobileBFF `sourceId`.
  - `get.settings.data` (+ trailing `event.setting.update` frames) → read-only Quick Settings tiles (`s/setting.layer.gamemode`, `s/setting.layer.sleeptimer`, `s/setting.layer.energysavingsolution`). Private tiles (`network`, `bt_devices`, `more`, `support`, `multiview`) are always discarded.
