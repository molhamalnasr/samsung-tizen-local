# Changelog

All notable changes to `samsung-tizen-local` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.2.0] - 2026-12-05

### Added
- **60-Second "Pair Mode" (Zero Hardcoded IPs):** Generic secret-free `.wgt` builds (`build_wgt.py --generic --boot-attrs`) boot safely in loopback-only mode until the user presses **OK** in the TV Agent UI to display a 6-digit code (`POST /local-pair/start`, `POST /pair`, max 5 failed attempts before lockout), letting Home Assistant exchange the code for a fresh Bearer token and lock `allowed_ips` automatically.
- **Custom Artwork & Category Metadata:** Added custom `tv-agent/icon.png` (`512×512`), `tv-agent/icon_16b9.png` (`1920×1080`), Home Assistant `brand/` assets (`icon.png`, `icon@2x.png`, `logo.png`, `logo@2x.png`), `<tizen:category name="http://tizen.org/category/service">` in `config.xml`, and `apps2samsung/repository.json` (`category: home`).
- **GitHub Actions CI & Release Workflows:** Added `.github/workflows/ci.yml` (Ruff, Pytest, Node ES5 tests, generic `.wgt` smoke build, HACS, Hassfest) and `.github/workflows/release.yml` for automated `.wgt` + `.sha256` release publishing.
- Monorepo HACS-ready repository layout (`hacs.json` + `custom_components/samsung_tizen_local/` at root), public `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, MIT `LICENSE`, and `.github/` templates.

## [0.1.0] - 2026-12-04

### Added
- **On-TV `<tizen:service>` Agent (`v0.1.3`):** Pure ES5 Node `v4.4.3` daemon (`:8765`) with dual-gate IP allowlist + constant-time Bearer auth, 1 s foreground app watcher, RFC6455 WebSocket event stream, app launch/kill/list RPC, Chromium `M63` launcher UI, and native `--boot-attrs` auto-start (`on-boot="true"`, `auto-restart="true"`).
- **Modular Home Assistant Custom Integration:**
  - Profiles registry (`profiles.py`) with `TIZEN_5_2019` (`:1515`), `TIZEN_55_TO_9_2020PLUS` (`:1516`), and generic fallback.
  - Serialized HTTPS IP Control client (`:1515` / `:1516` with `DEFAULT:@SECLEVEL=0` support for Tizen 5 DHE suites), encrypted `:8002` WS remote fallback, `:9197` UPnP fallback, and UDP Wake-on-LAN.
  - Fast standby/cold-boot recovery (`8 s` agent heartbeat, `trigger_reconnect()`, backoff clearing on agent connect).
  - Clean user-launchable app `source_list` filtering and `samsung_tizen_local.kill_app` service.
  - TV setting select entities: Audio output, Sound mode, and Picture mode with generation-specific option lists.
  - Q-Series Soundbar (`:1516`) passive discovery, auto-suggestion in Config Flow / Reconfigure, self-healing `-32010` re-pairing, independent TV-off polling, and linked entities (`media_player`, `Sound mode`, `Input source`, `Audio codec`, connectivity diagnostic).
  - Full Q-Symphony compatibility: maps TV `:1515` empty `"speakerSelect": ""` to read-only `"TV + Soundbar"`, mirrors/delegates TV volume & mute to linked Soundbar `:1516`, disables invalid TV Sound mode while active, and narrows Soundbar Sound mode options to `Adaptive Sound` and `Game`.
- **Verification & Tooling:** `scripts/build_wgt.py`, `scripts/probe_tv.py`, `scripts/probe_soundbar.py`, `scripts/test_agent_client.py`, ES5/Agent Node test suite, and pytest/asyncio mock integration suite.
