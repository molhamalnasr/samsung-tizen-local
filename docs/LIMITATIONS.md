# Samsung Firmware & Hardware Limitations (`samsung-tizen-local`)

Related: [Project README](../README.md) | [Roadmap](./ROADMAP.md) | [Wire Protocol Spec](./PROTOCOL.md)

This document records all **empirically verified Samsung firmware, protocol, and hardware limitations** observed on the living room test hardware (`GQ55Q70RGTXZG` TV + `HW-Q810GD` Soundbar) that cannot be bypassed cleanly without cloud APIs or invasive hacks.

---

## 1. Samsung Tizen TV (`GQ55Q70RGTXZG`, Tizen `5.0`, Board `19_MUSEM_QTV`)

### 1.1 Consumer IP Control (`:1515` HTTPS JSON-RPC 2.0)
- **Single Active AccessToken:** The TV stores only one IP Control `AccessToken` at a time. Calling `createAccessToken` from another client (e.g., an external test script) immediately invalidates Home Assistant's token with `-32010` / `-32700`.
- **Weak TLS Diffie-Hellman Parameters:** Tizen `5.0` negotiates `DHE-RSA-AES256-GCM-SHA384`, which OpenSSL 3 rejects unless `DEFAULT:@SECLEVEL=0` fallback is enabled.
- **Strict HTTP Headers:** Requests to `https://<tv>:1515/` fail with `HTTP 400 Bad Request` unless both `Accept: application/json` and `Content-Type: application/json` are present.
- **Generic `"External"` Audio Output Readback:** While `externalSpeakerControl` discovers individual devices (`NET-1` = `Q-Series Soundbar (Wi-Fi)`, `RCV-1` = `[AV] Soundbar Q-Series(HDMI)`), `getTVStates.speakerSelect` and `speakerSelectControl` collapse all external modes (`HDMI`, `Wi-Fi`, and `TV + Soundbar`) into the single readback string `"External"`, and reject writing bare `"External"` directly.
- **Q-Symphony (`TV + [AV] Soundbar Q-Series (HDMI)`) Not Exposed Separately:** `externalSpeakerControl` does not return a selectable device entry for `TV + Soundbar`, and when enabled via the TV remote, `:1515` `getTVStates` / `speakerSelectControl` reports `"speakerSelect": ""` (empty string) while pinning TV `:1515` `volume` to `0` and rejecting `directVolumeControl` writes (`-32003 Invalid operation`). *(Workaround implemented: `samsung_tizen_local` maps `"speakerSelect": ""` to the read-only `"TV + Soundbar"` audio output option, marks TV `sound_mode` unavailable while Q-Symphony is active, and mirrors/routes TV volume & mute directly to the linked Soundbar `:1516`.)*
- **`soundModeControl` Scope:** TV `:1515` `soundModeControl` only adjusts internal TV speakers (`Standard`, `Amplify` on `GQ55Q70RGTXZG`). It is disabled on `AudioOut/Optical` and does not control Soundbar DSP modes when external/Q-Symphony audio is active.
- **Per-Generation Modes:** Newer modes exposed in Samsung docs (e.g., `Adaptive Sound`, `FilmmakerMode`, `Eco`) are not supported on 2019 `Tizen 5.0` hardware and snap back if sent.
- **Missing Metadata Method:** `getDeviceInformation` returns `-32601 Method not found` on `GQ55Q70RGTXZG`.

### 1.2 Native REST / WS / UPnP Interfaces (`:8001`, `:8002`, `:9197`)
- **Same-Subnet Origin Enforcement:** `:8001/api/v2/applications/*` and UPnP `:9197` return `HTTP 401` to cross-subnet clients (e.g. another VLAN), working only from TV loopback (`127.0.0.1`) or same-subnet Home Assistant.
- **UPnP `AVTransport:1` (`:9197`) Media / TTS Casting Constraints:**
  - Samsung Tizen's built-in DLNA renderer pulls media URLs directly from the TV over LAN and **rejects self-signed HTTPS URLs**. Ensure Home Assistant's internal URL (`Settings → System → Network → Local network`) is reachable from the TV over plain HTTP (e.g. `http://<HA_IP>:8123`).
  - Casting audio, video, or TTS switches the TV screen to Samsung's native Media Player overlay. When called with `announce=True` (such as Home Assistant TTS announcements), `samsung_tizen_local` monitors `GetTransportInfo` and automatically restores the previous foreground app (when the On-TV Agent is paired) or HDMI/TV input once the clip finishes.
- **Apps2Samsung SDB Relay (`:26201`):** `apps2samsung-cli` v3.3.1 install progress stream pauses around `installing[15..55]` over `:26201` on Tizen `5.0` even after `wascmd` finishes installing the `.wgt`. Also, the relay should stay disabled (`Connect from Apps2Samsung = OFF`) outside package installs.

### 1.3 On-TV `<tizen:service>` Runtime (`lwnode` Node `v4.4.3` & Chromium `M63`)
- **Missing Audio/Power WebAPI Bindings in `lwnode`:** Inside `<tizen:service>`, `tizen.application`, `tizen.systeminfo`, `tizen.package`, `tizen.alarm`, and `tizen.filesystem` work, whereas `tvaudiocontrol`, `tvwindow`, and `power` are absent. Volume, mute, and HDMI switching must come from `:1515` / `:8002` / `:9197`.
- **Node `v4.4.3` Quirks:** `Buffer.from === Uint8Array.from` (requires explicit `new Buffer(..., "utf8")` / `Buffer.byteLength` in pure-ES5 `ws.js`) and no ES6+ syntax in service files; Chromium `M63` launcher UI also requires pure ES5 (`var`, no arrow functions/template literals).
- **Persistent `apps_rw` Data Overlives Upgrades:** `/opt/usr/home/owner/apps_rw/<pkg>/data/config.json` persists across `--remove-first` reinstalls unless bundled `service/config.local.json` takes explicit precedence.
- **TV Cold-Boot Shutdown / Startup Gap:** On a full cold reboot, the TV tears down networking and re-launches `<tizen:service>` with `on-boot="true"`; dead-socket detection takes ~9.3 s (`8 s` heartbeat), after which `media_player` + `:1515` IP Control recover within ~94 ms of agent connect.

---

## 2. Samsung Q-Series Soundbar (`HW-Q810GD`, SoC `24_MT8532_AISPK`, Firmware `SAT-MT8532D24WWC-1072.1`)

### 2.1 Discovery & Port Exposure
- **IP Control Closed by Default:** Port `:1516` (`Samsung IP Control Server/1.0`) is closed completely — even when the soundbar is awake and playing audio — until **IP Control** is explicitly enabled inside the SmartThings mobile app (`Q-Series Soundbar → Settings`).
- **Standby Misreporting on `:8001`:** `http://<soundbar>:8001/api/v2/` reports `"PowerState": "standby"` and `"type": "Samsung SmartTV"` even while awake and playing HDMI-ARC audio. Actual power state must be read from `:1516` `powerControl` (`powerOn` / `powerOff`).
- **No SSDP Response:** Unlike Samsung TVs, `HW-Q810GD` does not answer generic `ssdp:all` `M-SEARCH` queries cleanly, requiring direct LAN IP entry or Zeroconf / subnet fallback probing (`8001`, `8008`, `1516`).
- **Unscreened `:8002` WS:** `wss://<soundbar>:8002` accepts TLS WebSocket upgrades but returns `{"event":"ms.channel.unauthorized"}` with no display screen to approve pairing prompts.
- **No Legacy Multiroom Port (`:56001` / `:55001`):** MediaTek `MT8532` (2024+ D-series) drops the legacy WAM HTTP/XML API; UPnP port `:9197` is closed (`:8080` returns `HTTP 403`).

### 2.2 Local JSON-RPC `:1516` Capabilities & Input Restrictions
- **Restricted `inputSelectControl` Values:** Only **`ARC`**, **`E_ARC`**, **`HDMI_IN1`**, **`D_IN`**, and **`BT`** return `{"result": {"success": true}}`. Common intuitive strings (`HDMI`, `HDMI1`, `OPTICAL`, `D.IN`, `BLUETOOTH`, `WIFI`, `NET`) silently return `{"result": {"success": false}}`. There is **no** local `:1516` wire value to force Wi-Fi input (Chromecast / AirPlay / Spotify switch automatically when audio streams start).
- **Subwoofer, EQ, & DSP Switches Not Exposed Locally:** Confirmed across 440+ method probes on firmware `SAT-MT8532D24WWC-1072.1` (`-32601 Method not found`):
  - **Subwoofer / Woofer level** (`-12` to `+6` dB) and **wireless subwoofer / rear speaker link status**
  - **Bass, Treble, Equalizer bands, and per-channel speaker levels** (center, side, top, rear)
  - **Night Mode**, **Active Voice Amplifier (AVA) / Voice Enhancement**, **Bass Boost**, and **SpaceFit Sound**
  - *Why:* Samsung restricts those capabilities exclusively to OCF/CoAP over port **`:10001`** (which requires SmartThings mutual-TLS client certificates/PSK) and the **SmartThings Cloud REST API** (`/sec/networkaudio/woofer`, etc.).
- **No TV OSD Sync When Changing Soundbar `Sound mode` Over `:1516`:** Calling `soundModeControl` (`STANDARD`, `SURROUND`, `GAME`, `ADAPTIVE`) on `:1516` updates the soundbar DSP and SmartThings app immediately, but the soundbar does not push an unsolicited OSD refresh back to a 2019 Tizen `5.0` TV over HDMI-ARC.

---

## 3. Coexistence Boundaries (By Design)
- **SmartThings Cloud Coexistence Required:** Hijacking OCF provisioning (`:10001` / `:39500`) breaks the official Samsung SmartThings mobile app. Keeping SmartThings untouched preserves full phone app control plus SmartThings-only Soundbar settings (subwoofer trim, SpaceFit, Night Mode) alongside 100% local Home Assistant control.
- **TizenBrew / `TizenTubeStandalone v4` & `Apps2Samsung TV-Store`:** TV Developer Mode Host PC IP must remain `127.0.0.1` so on-TV sideloading and ad-free YouTube continue working without conflict.
