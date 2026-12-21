<p align="center">
  <img src="./custom_components/samsung_tizen_local/brand/logo@2x.png" alt="Samsung Tizen Local" width="260">
</p>

# Samsung Tizen Local

[![CI](https://github.com/molhamalnasr/samsung-tizen-local/actions/workflows/ci.yml/badge.svg)](https://github.com/molhamalnasr/samsung-tizen-local/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/molhamalnasr/samsung-tizen-local)](https://github.com/molhamalnasr/samsung-tizen-local/releases/latest)
[![HACS: Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=molhamalnasr&repository=samsung-tizen-local&category=integration)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

100% local, cloud-free control and sub-second state telemetry for **Samsung Tizen TVs** and **Q-Series Soundbars** in Home Assistant. Pairs Samsung's native local protocols (`:1515`/`:1516` IP Control, `:8002` Remote WS, Wake-on-LAN) with an authenticated on-TV service agent so you get exact volume, HDMI inputs, TV/soundbar settings, and instant running-app tracking without SmartThings Cloud or open debug bridges.

---

## Features

- **100% Local & Cloud-Free:** Zero dependency on SmartThings Cloud or external servers (`requirements: []`).
- **Instant Running-App & Playback Telemetry:** On-TV `<tizen:service>` pushes foreground app changes over WebSocket within ~1 second, cleanly filters `source_list` to user-launchable apps, and reads real **`playing` / `paused`** video-decoder state via `/proc/interrupts` on supported SoCs so automations can react to movie play/pause without app cooperation.
- **Built-In Local Media & TTS Casting (`play_media` & `browse_media`):** Cast Home Assistant Local Media, audio/video/images, and `tts.speak` announcements directly to the TV over UPnP `AVTransport:1` (`:9197`) — replacing the separate `DLNA Digital Media Renderer` integration — with automatic post-announcement app/HDMI restore (`announce: true`).
- **Smart URL & YouTube Casting (`samsung_tizen_local.open_url`):** Send web links to Samsung Internet, or cast YouTube videos/Shorts/playlists/timestamps directly to **TizenTube** (100% locally via On-TV Agent `appControl`, zero cloud needed) or the **Official YouTube** app (DIAL + Lounge), automatically remembering the last-used YouTube app.
- **Full Remote, Keyboard & Touchpad Actions:** Send key sequences with repeats/delays (`send_keys`), long-press keys (`hold_key`), type UTF-8 text into on-screen keyboards (`send_text`), control the TV mouse cursor/scroll wheel (`pointer`), and trigger quick TV screen buttons (`Home`, `Menu`, `Sources`, `Guide`, `Channel list`).
- **Exact Volume, Mute & Input Control:** Uses Samsung IP Control (`:1515` / `:1516`) for direct `0–100` volume levels, mute state, and live HDMI/TV tuner switching with automatic UPnP (`:9197`) fallback.
- **TV Settings Selects:** Change **Audio output** (TV Speaker, Optical, HDMI/Wi-Fi external speakers, read-only Q-Symphony `TV + Soundbar`), **Sound mode**, and **Picture mode** directly from Home Assistant.
- **Linked Q-Series Soundbar & Q-Symphony (`:1516`):** Automatically discovers compatible local soundbars, exposes independent power/volume/mute/input/sound mode/codec controls even while the TV is off, and mirrors/delegates TV volume controls during Q-Symphony.
- **Force-Kill Apps (`samsung_tizen_local.kill_app`):** Stop frozen or background apps directly from Home Assistant automations or scripts.
- **Full-Screen TV Alerts, `notify` Entity & Live Camera Viewer:** Turn the existing On-TV Agent into a 10-foot notification & security monitor (zero extra TV apps needed). Send native `notify.send_message` or rich `show_message` alerts (with severity badges, optional camera snapshots or `media-source://` images, and live in-place `update_message`), or stream 1–4 Home Assistant `camera.*` entities / MJPEG URLs (`play_camera`) via short-lived token-authenticated local proxy endpoints — automatically returning to the previous app or HDMI input when closed.
- **Bundled Zero-Config Dashboard Card (`custom:samsung-tizen-local-card`) & App Logos:** Automatically registered in Home Assistant's **Add Card** picker with a visual editor — combines TV power/volume/playback, **linked Q-Series Soundbar** controls, a visual **App Logo Grid** with 1-click **Download Logos** (and active-app force-kill), press-and-hold **D-Pad + Touchpad + TV Keyboard / Open URL** bar, and **TV Picture/Sound/Audio Output** selects in one reorderable card.
- **Samsung The Frame Art Mode & QLED Ambient Mode + Sleep Timer:** Auto-detects **The Frame** (`FrameTVSupport == "true"`) to expose `switch.<tv>_art_mode` + `list_art` / `select_art` / `upload_art` over `:8002` `com.samsung.art-app`. On non-Frame QLED TVs, detects live **Ambient Mode** in real time via the On-TV Agent (reported on `Foreground app` and `switch.<tv>_ambient_mode`), opens Ambient Settings, and provides a 100% local **Sleep timer** (`Off / 1–4 hours`).
- **Zero-Hassle Setup & Diagnostics:** Automatic **SSDP TV discovery** (with automatic IP updates), **Reauthentication** flow, **Two-Way Unpair**, **On-TV Agent `update` entity**, and **Download Diagnostics** with full secret/MAC redaction and a rolling contact log.
- **Fast Standby Wake Recovery:** Wake-on-LAN triggers sub-second WS reconnect and IP Control backoff reset (`~3.4 s` full recovery on tested hardware).
- **Safe Coexistence:** Leaves Tizen Developer Mode `Host PC IP` at `127.0.0.1` (compatible with TizenTube and other sideloaded apps) and leaves SmartThings untouched.

---

## Screenshots

| On-TV 60s Pair Mode | On-TV Agent (Paired & Running) |
| :---: | :---: |
| ![On-TV 60s Pair Mode](./docs/images/tv-pair-mode.png) | ![On-TV Agent Paired](./docs/images/tv-agent-paired.png) |

| TV Device Controls & Diagnostics | Linked Q-Series Soundbar Controls |
| :---: | :---: |
| ![TV Device Controls](./docs/images/ha-tv-device.png) | ![Soundbar Device Controls](./docs/images/ha-soundbar-device.png) |

| Bundled Card — Remote, TV & Soundbar | Bundled Card — App Logos & TV Settings |
| :---: | :---: |
| ![Bundled Card — Remote, TV & Soundbar](./docs/images/ha-card-controls.png) | ![Bundled Card — App Logos & TV Settings](./docs/images/ha-card-apps-settings.png) |

| Full-Screen TV Notification (`notify`) | Live-Updated Alert Card + Camera Snapshot |
| :---: | :---: |
| ![Full-Screen TV Notification](./docs/images/tv-notify-info.png) | ![Live-Updated Alert Card + Snapshot](./docs/images/tv-alert-image.png) |

| Full-Screen Live Camera + Caption | 2×2 Multi-Camera Grid (`Left`/`Right` Zoom) |
| :---: | :---: |
| ![Full-Screen Live Camera](./docs/images/tv-camera-fullscreen.png) | ![2x2 Multi-Camera Grid](./docs/images/tv-camera-grid.png) |

<details>
<summary>Home Assistant Integration Overview</summary>

![Home Assistant Integration Overview](./docs/images/ha-integration-overview.png)

</details>

---

## Why Samsung Tizen Local?

| Capability | Samsung Tizen Local | Native `:8001`/`:8002` Only | SmartThings Cloud | Open SDB (`:26201`) |
| :--- | :---: | :---: | :---: | :---: |
| **No Cloud / Internet Required** | ✅ | ✅ | ❌ | ✅ |
| **Instant Foreground App & Playing/Paused State** | ✅ | ⚠️ Poll / `401` quirks | ⚠️ Delayed | ⚠️ Requires open debug port |
| **Built-In Media/TTS Casting & YouTube/TizenTube URLs** | ✅ | ❌ | ❌ | ❌ |
| **Launch & Force-Kill Apps** | ✅ | ⚠️ Often `401` / no kill | ⚠️ Limited | ✅ |
| **Exact Volume (0–100) & HDMI Readback** | ✅ | ❌ Blind `VOL+`/`VOL-` only | ⚠️ Delayed | ❌ |
| **TV Sound / Picture / Audio Output Selects** | ✅ | ❌ | ⚠️ Partial | ❌ |
| **Local Q-Series Soundbar + Q-Symphony** | ✅ | ❌ | ⚠️ Cloud-only | ❌ |
| **Keyboard Typing, Pointer & Key Sequences** | ✅ | ⚠️ Basic keys only | ❌ | ❌ |
| **Full-Screen TV Alerts, `notify` & Live HA Cameras** | ✅ Built-in (`1–4` cam grid) | ❌ | ❌ | ❌ |
| **Built-In Lovelace Card & App Logos** | ✅ Zero-config | ❌ | ❌ | ❌ |
| **Samsung The Frame Art Mode & Upload** | ✅ Auto-detected (`:8002`) | ❌ | ❌ | ❌ |
| **Protected by IP Allowlist + Bearer Token** | ✅ | ⚠️ Prompt only | Cloud OAuth | ❌ Unauthenticated LAN root bridge |

---

## Tested Devices & Compatibility

| Device Type | Tested Model | OS / Firmware | Status |
| :--- | :--- | :--- | :--- |
| **Samsung Smart TV** | `GQ55Q70RGTXZG` (2019 Q70R, 55") | Tizen `5.0` (`19_MUSEM_QTV`) | ✅ Verified (daily-driver stable: `:1515`, `:8765`, `:8002`, WoL, Q-Symphony) |
| **Samsung Smart TV** | `QE49Q70RATXXU` (2019 Q70R, 49") | Tizen `5.0` (`19_MUSEM_QTV`) | ✅ Verified (`:1515` IP Control, `:8765` Agent, app launch, WoL) |
| **Samsung Smart TV** | `QN65Q90RAGXZS` (2019 Q90R, 65") | Tizen `5.0` (`19_MUSEM_QTV`) | ✅ Verified (`:8765` Agent, running & foreground app tracking) |
| **Samsung Smart TV** | `QE75QN900BTXXU` (2022 QN900B 8K, 75") | Tizen `6.5` (`22_OSCARP_8K`) | ✅ Verified (`:1516` IP Control, `:8765` Agent, app launch, WoL; `mobilebff` empty & foreground app mostly `unknown` on tested firmware) |
| **Samsung Smart TV** | `QN77S95HAEXZS` (2026 S95H OLED, 77") | Tizen `10` (`26_RSM_QD_ATA`) | ✅ Verified (`:1516` IP Control, `:8765` Agent via `wrt:service`, WoL + standby wake) |
| **Samsung Soundbar** | `HW-Q810GD` (Q-Series) | `SAT-MT8532D24WWC-1072.1` | ✅ Verified (`:1516` + Q-Symphony) |
| **Home Assistant** | Home Assistant OS (Pi 5) & Container/Podman | HA Core `2025` / `2026+` | ✅ Verified |

- **2020–2026 Samsung TVs (Tizen `5.5` – `10`):** Support for `:1516` IP Control and Tizen 9/10 `wrt:service` agent startup is built in, with community verification across Tizen `5.0`, `6.5`, and `10`. Additional hardware reports are always welcome — submit a [Device Compatibility report](./.github/ISSUE_TEMPLATE/device_compatibility.yml).
- **Legacy WAM Soundbars (`:56001`):** Pre-2019/2020 Multiroom speakers without `:1516` IP Control are not currently supported.

---

## Prerequisites

### 1. Samsung TV Settings
Configure these options on your TV before setup (exact menu names vary by Tizen version):

- **Static IPs / DHCP Reservations:** Assign static IP addresses (or router DHCP reservations) to **Home Assistant**, your **Samsung TV**, and your optional **Soundbar** so IP changes never break the integration or trigger the On-TV Agent's IP allowlist block.
- **Wired Ethernet Connection:** Connect the TV (and ideally Home Assistant) to your **home router or network switch** via Ethernet *(not directly cable-to-cable)* so Wake-on-LAN works reliably from standby.
- **Same Subnet or Routed VLANs:** Keeping Home Assistant, the TV, and the Soundbar on the **same subnet/VLAN** works out of the box. Cross-VLAN setups are also supported if your router/firewall allows Home Assistant → TV `TCP` ports `8765`, `1515`/`1516`, `8001`, `8002` (and Soundbar `TCP 1516`), forwards Wake-on-LAN (`UDP 9` / directed broadcast) into the TV VLAN, and applies **SNAT / masquerade** if needed (`:9197` UPnP and `:8001` app kick-start reject non-local subnets with `HTTP 401`, though `on-boot="true"` + `:1515`/`:8765` work normally).
- **IP Remote:** `Settings → General → Network → Expert Settings → IP Remote` → **Enable**
- **Power On with Mobile:** `Settings → General → Network → Expert Settings → Power On with Mobile` → **On**
- **Access Notification:** `Settings → General → External Device Manager → Device Connect Manager → Access Notification` → **First Time Only**

### 2. Apps2Samsung & Developer Mode *(for the On-TV Agent)*
Installing the companion on-TV agent (`tv-agent`) requires **[Apps2Samsung](https://github.com/Apps2Samsung/Apps2Samsung)** (no Tizen Studio installation needed):

1. Install **Apps2Samsung TV-Store** (armed with a Samsung **Partner** certificate) on your TV from the official [Apps2Samsung repository](https://github.com/Apps2Samsung/Apps2Samsung).
2. Enable **Developer Mode** on your TV (**Apps → Developer Mode = On**), keep **Host PC IP** set to `127.0.0.1`, and perform a **cold reboot** (hold the TV remote **Power** button for ~5 seconds until the Samsung logo appears).

### 3. Linked Q-Series Soundbar *(Optional)*
If you want local Soundbar and Q-Symphony control:
- Open the **SmartThings** mobile app → select your Soundbar → **Settings** → turn on **IP Control** (opens local port `:1516`).

---

## Installation

### 1. Install the On-TV Agent (`tv-agent`)

> [!IMPORTANT]
> Keep your TV remote in hand during installation and initial pairing to accept on-screen prompts.

1. **Option A — Apps2Samsung TV-Store (Recommended):**
   - Open **Apps2Samsung TV-Store** on your TV, browse **Tools & system** (or search for **Samsung Tizen Local Agent**), and install it directly — TV-Store automatically signs it with your Partner certificate.
   <details>
   <summary>Option B: Sideload from GitHub Releases or build from source via <code>apps2samsung-cli</code></summary>

   1. On the TV, open **Apps2Samsung TV-Store** and temporarily turn on **"Connect from Apps2Samsung"**.
   2. Download `samsung-tizen-local-agent.wgt` from [GitHub Releases](https://github.com/molhamalnasr/samsung-tizen-local/releases/latest) and sideload via `apps2samsung-cli`:
      ```zsh
      apps2samsung-cli install ./samsung-tizen-local-agent.wgt --partner --tv <TV_IP> --yes
      ```
      Or build locally from source:
      ```zsh
      python3 scripts/build_wgt.py --generic --boot-attrs
      apps2samsung-cli install ./dist/samsung-tizen-local-agent.wgt --partner --tv <TV_IP> --yes
      ```
      *(To pre-bake a Home Assistant IP & token at build time instead of using 60s Pair Mode: `python3 scripts/build_wgt.py --boot-attrs --allow-ip 192.168.1.50` and copy the generated token from `tv-agent/config.local.json`.)*
   3. **Turn off "Connect from Apps2Samsung"** inside Apps2Samsung TV-Store once installation completes.

   </details>
2. Perform a **cold reboot** of the TV (hold the remote **Power** button for ~5 seconds until the Samsung logo appears) so Tizen clears any old service process, loads the newly installed configuration, and activates `on-boot="true"` auto-start.
3. Open **Samsung Tizen Local Agent** once on the TV (confirm it shows `READY TO PAIR`) — keep the TV remote handy so you can activate **60s Pair Mode** during Step 3 below.

### 2. Install the Home Assistant Integration

#### Option A: Home Assistant Marketplace / HACS (Recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=molhamalnasr&repository=samsung-tizen-local&category=integration)

1. Click the badge above, or in Home Assistant open **Settings → Marketplace** *(or **HACS → Integrations**)* and search for **Samsung Tizen Local**.
2. Click **Install / Download**.
3. Restart Home Assistant.

<details>
<summary>Option B: Manual Installation</summary>

1. Download or clone this repository.
2. Copy the `custom_components/samsung_tizen_local` folder into `<config_dir>/custom_components/samsung_tizen_local` on your Home Assistant server.
3. Restart Home Assistant.

</details>

### 3. Add & Activate in Home Assistant (Using 60s TV Pair Mode)
1. In Home Assistant, go to **Settings → Devices & Services → Add Integration → Samsung Tizen Local**.
2. **TV Connection:** Enter your TV IP address (`<TV_IP>`) and click **Submit** *(Friendly Name and MAC address are auto-detected — leave them blank unless you want to override them)*.
3. **IP Control (`:1515` / `:1516`):** Keep the auto-detected port (`1515` for 2019 Tizen 5.0, `1516` for 2020+ Tizen), click **Submit**, and press **Allow** on your TV if prompted.
4. **WebSocket Remote (`:8002`):** Click **Submit** and press **Allow** on your TV if prompted.
5. **On-TV Agent (`:8765`) & Optional Linked Soundbar (`:1516`):**
   - On your TV, make sure **Samsung Tizen Local Agent** is open (`READY TO PAIR`) and press **OK** on the TV remote to start **60s Pair Mode** — a large **6-digit pairing code** and countdown appear on screen.
   - In Home Assistant, enter that **6-digit code** into **6-Digit TV Pairing Code (recommended)** *(leave **Agent Bearer Token** blank unless using an advanced pre-baked build)*.
   - *(Optional)* Enter or confirm the auto-discovered **Linked Samsung Soundbar IP** (`<SOUNDBAR_IP>`) and port `1516`.
   - Click **Submit** — the TV screen switches immediately to green **`PAIRED WITH <HA_IP>`**, saves the new token and allowlist on the TV, and Home Assistant creates all TV and Soundbar entities.

---

## Entities & Services

| Device | Platform | Provided Entities / Actions |
| :--- | :--- | :--- |
| **TV** | `media_player` | Power (WoL + IP Control), exact Volume/Mute, HDMI inputs *(with automatic custom TV labels on Tizen 6.5–9.0)* + user apps, current running app, `playing`/`paused` state, **Local Media / TTS Casting & Media Browser** |
| **TV** | `remote` | Navigation, playback, channel/number keys, power commands |
| **TV** | `button` | **Home screen**, **Menu**, **Sources**, **Guide**, **Channel list**, **Download app logos** |
| **TV** | `select` | **Audio output**, **Sound mode**, **Picture mode**, **Sleep timer** (`Off / 1–4 hours`) |
| **TV** | `sensor` | **Active input**, **Foreground app** *(including live `Ambient Mode`)*, **TV profile**, plus automatic **Game mode**, **TV sleep timer**, and **Energy saving** diagnostic sensors on TVs supporting `com.samsung.tv.mobilebff` (2022–2026 Tizen 6.5–9.0) |
| **TV** | `binary_sensor` | **On-TV agent connected** *(with pairing status & hint)*, **IP Control connected** |
| **TV** | `switch` | **Art mode** *(Samsung The Frame)* or **Ambient mode** *(non-Frame QLED TVs)* |
| **TV** | `notify` | **Notifications** *(native `notify.send_message` full-screen TV alerts)* |
| **TV** | `update` | **On-TV agent** *(tracks installed TV agent version vs integration release)* |
| **Soundbar** *(optional)* | `media_player` | Independent Power, Volume, Mute, Input source, Sound mode *(works while TV is off)* |
| **Soundbar** *(optional)* | `select` | **Sound mode** *(auto-narrows to `Adaptive Sound` / `Game` in Q-Symphony)*, **Input source** |
| **Soundbar** *(optional)* | `sensor` / `binary_sensor` | **Audio codec**, **IP Control connected** |
| **Actions** | `samsung_tizen_local.open_url` | Open a web URL in TV browser, or cast a YouTube link to **TizenTube** (local), **Official YouTube**, or last-used (`app: auto \| tizentube \| youtube \| browser`) |
| **Actions** | `samsung_tizen_local.send_text` | Type UTF-8 text into the TV's currently open on-screen keyboard |
| **Actions** | `samsung_tizen_local.send_keys` / `hold_key` | Send key sequences (with repeats, delay, or hold) or press-and-hold a single key |
| **Actions** | `samsung_tizen_local.pointer` | Move, left/right click, or scroll the TV's mouse pointer |
| **Actions** | `samsung_tizen_local.show_message` / `update_message` | Show a full-screen TV alert (with optional snapshot/image) and live-update text/caption in place without relaunching |
| **Actions** | `samsung_tizen_local.play_camera` / `dismiss_display` | Stream 1–4 Home Assistant cameras (or direct MJPEG/JPEG URLs) full-screen or in a 2×2 grid with auto-restore |
| **Actions** | `samsung_tizen_local.list_art` / `select_art` / `upload_art` | List stored Samsung The Frame artworks, select an artwork/matte border, or upload JPEG/PNG photos directly to My Photos |
| **Actions** | `samsung_tizen_local.kill_app` | Force-close a running app by `app_id` |

### Bundled Dashboard Card (`custom:samsung-tizen-local-card`)

No manual Lovelace resource configuration is required — the card is registered automatically when the integration loads.

1. Open any Home Assistant dashboard → **Edit Dashboard** → **Add Card** → search for **Samsung Tizen Local**.
2. Pick your TV `media_player` entity and optionally toggle or drag-reorder any of the 8 sections (`tv`, `soundbar`, `apps`, `remote`, `input`, `settings`, `ambient`, `art`):
   - **Remote (`remote`)** stays clean with just the press-and-hold **D-Pad** and **Touchpad**.
   - **Input & Actions (`input`)** is an independent section whose 4 tabs can be individually selected and reordered via **`input_tabs`** in the visual editor *(automatically hidden from the editor when `input` is unchecked; if only 1 tab is selected, the tab switcher hides automatically)*:
     - **`url` (Open URL / YouTube):** Accepts any `http(s)://` webpage URL or YouTube video/Shorts/playlist link (`Auto`, `TizenTube`, `YouTube`, or `Browser`).
     - **`text` (TV Keyboard):** Sends UTF-8 text into any open Tizen system keyboard (`send_text`).
     - **`alert` (TV Alert):** Sends a full-screen notification card (`Info`, `Success`, `Warning`, `Alert`) with a 1-click **Dismiss** button *(requires paired On-TV Agent)*.
     - **`camera` (Live Camera):** Shows a dropdown of all Home Assistant `camera.*` entities (streamed securely via our short-lived local proxy) plus **`Custom MJPEG / snapshot URL…`** *(requires paired On-TV Agent)*. Accepted custom URL formats:
       - Direct **HTTP MJPEG streams** (e.g. `http://<host>:1984/api/stream.mjpeg?src=front_door` from `go2rtc`, Frigate, or an IP camera)
       - Direct **HTTP JPEG/PNG snapshot URLs** (auto-refreshed automatically)
       - Home Assistant **`/local/...`** paths and **`media-source://...`** image URIs
       - *Notes:* Raw `rtsp://` links are not playable directly by the TV WebView — add the camera to Home Assistant (Generic Camera / go2rtc / Frigate) and pick its `camera.*` entity from the dropdown instead. Prefer plain LAN `http://` URLs since older Tizen WebViews (e.g. 2019 Chromium M63) reject self-signed HTTPS certificates.
   - **Ambient Mode & Sleep Timer (`ambient`)** shows a live **`Active`** badge when Ambient Mode is running on the TV, **Enter Ambient / Return to TV** buttons *(automatically remembers and reopens the app that was running before Ambient Mode — e.g. **`Return to TizenTube`** — or returns directly to Live TV / HDMI if no app was open)*, a 1-click **Ambient Settings** launcher (opens the TV's `AmbientSetting` screen for Auto Brightness), and local **Sleep After** pills (`Off`, `1h`, `2h`, `3h`, `4h`) with a live power-off time badge.
   - **Frame Art Mode (`art`)** is auto-enabled on Samsung **The Frame** TVs reporting `FrameTVSupport: "true"` — giving a 1-click **Art Mode On/Off** toggle, **Load Gallery** artwork picker, **Matte Border** selector (`none`, `modern_warm`, `modern_polar`, `shadowbox_polar`, `shadowbox_sand`, `flexible_warm`), and **Upload** bar (accepts JPEG/PNG up to 25 MB via `http(s)://`, `/local/...`, or `media-source://...`). If manually enabled on a non-Frame TV (such as QLED TVs with Ambient Mode), the card displays a clear **`Not Supported`** notice — enable the **`Ambient Mode & Sleep Timer`** (`ambient`) section instead.
3. *(Optional)* Use **Hidden Apps** (`hidden_apps`) in the card editor — dynamically populated from the apps installed on your TV (plus custom text input for any app name or `app_id`) — to hide any tiles you don't use from the **Apps & Inputs** grid.
4. Click **Download Logos** inside the card (or press the **Download app logos** button entity) to fetch crisp public PNG icons for your installed apps into `/config/samsung_tizen_local/apps/` *(served at `/samsung_tizen_local_logos/`, keeping `/config/www/` clean)*. Drop your own `.png` / `.webp` / `.svg` files named after the app slug (e.g. `netflix.png`) or `app_id` into that folder to override any logo — existing user files are never overwritten.

```yaml
type: custom:samsung-tizen-local-card
entity: media_player.living_room_tv
sections:
  - tv
  - soundbar
  - apps
  - remote
  - input
  - settings
  - art
input_tabs:
  - url
  - text
  - alert
  - camera
```

### Quick Automation Examples

```yaml
# Cast a YouTube link to TizenTube (or the last-used YouTube app)
action: samsung_tizen_local.open_url
target:
  entity_id: media_player.living_room_tv
data:
  url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
  app: auto  # auto | tizentube | youtube | browser
```

```yaml
# Cast a Home Assistant TTS announcement and automatically return to what was playing
action: tts.speak
target:
  entity_id: tts.google_translate_en_com
data:
  media_player_entity_id: media_player.living_room_tv
  message: "The washing machine has finished."
```

```yaml
# Show a doorbell alert with a live camera snapshot, live-update the text in place, then auto-return
- action: samsung_tizen_local.show_message
  target:
    entity_id: media_player.living_room_tv
  data:
    title: "Front Doorbell"
    message: "Motion detected — analyzing..."
    severity: warning
    camera_entity_id: camera.front_door
    duration: 20
    message_id: doorbell
    restore_source: true
- delay: "00:00:03"
- action: samsung_tizen_local.update_message
  target:
    entity_id: media_player.living_room_tv
  data:
    message_id: doorbell
    severity: alert
    message: "Courier delivered a package at the front gate!"
```

```yaml
# Stream up to 4 Home Assistant cameras in a live full-screen or 2x2 grid
action: samsung_tizen_local.play_camera
target:
  entity_id: media_player.living_room_tv
data:
  camera_entity_id:
    - camera.front_door
    - camera.driveway
  caption: "Motion detected outside"
  duration: 30
  restore_source: true
```

```yaml
# Samsung The Frame: upload a photo, list artworks, and switch into Art Mode with a matte border
- action: samsung_tizen_local.upload_art
  target:
    entity_id: media_player.the_frame
  data:
    image_url: "media-source://media_source/local/artwork.jpg"
    matte_id: shadowbox_polar
    show: true
  response_variable: uploaded
- action: samsung_tizen_local.select_art
  target:
    entity_id: media_player.the_frame
  data:
    content_id: "{{ uploaded.content_id }}"
    matte_id: modern_warm
    show: true
```

```yaml
# Samsung The Frame: automatically enter Art Mode at sunset (or toggle off at bedtime)
trigger:
  - trigger: sun
    event: sunset
action:
  - action: switch.turn_on
    target:
      entity_id: switch.the_frame_art_mode
```

```yaml
# Dim lights when a movie plays, brighten when paused (requires On-TV Agent on supported SoCs)
trigger:
  - trigger: state
    entity_id: media_player.living_room_tv
    to: "paused"
action:
  - action: light.turn_on
    target:
      area_id: living_room
    data:
      brightness_pct: 35
```

---

## Troubleshooting

- **Missed the TV's on-screen "Allow" popup?** Turn IP Control or Remote access back on cleanly by removing and re-adding, or verify **Access Notification** is set to **First Time Only** on the TV.
- **Soundbar setup fails (`port 1516` unreachable):** Open the **SmartThings** mobile app → your Soundbar → **Settings** and enable **IP Control** (`:1516` is closed until enabled).
- **6-digit Pair Mode code rejected or expired:** Pair Mode stays active for 60 seconds (max 5 failed attempts). Open **Samsung Tizen Local Agent** on the TV and press **OK** to generate a fresh code.
- **TV/Soundbar is on another VLAN (`HTTP 401` on UPnP / Wake-on-LAN doesn't wake):** Ensure Home Assistant is allowed to reach TCP `8765`, `1515`/`1516`, `8001`, `8002`, forward `UDP 9` / directed broadcast for Wake-on-LAN, and add SNAT/masquerade if `:9197` or `:8001` kick-start returns `401`.

---

## Known Limitations

Samsung's local firmware imposes several hardware constraints (such as single active `:1515` tokens, `Subwoofer` / `EQ` controls remaining SmartThings-only on `:1516` soundbars, and Q-Symphony reporting a read-only `TV + Soundbar` audio output). See [docs/LIMITATIONS.md](./docs/LIMITATIONS.md) for the full technical list and [docs/ROADMAP.md](./docs/ROADMAP.md) for deferred future hardware support.

---

## Contributing, Security & License

- **Contributions & Bug Reports:** See [CONTRIBUTING.md](./CONTRIBUTING.md) for development checks (`pytest`, `ruff`, ES5 tests) and hardware probe instructions.
- **Security Policy:** See [SECURITY.md](./SECURITY.md) for dual-gate authentication details and vulnerability reporting.
- **Changelog:** See [CHANGELOG.md](./CHANGELOG.md).
- **License:** Released under the [MIT License](./LICENSE).
