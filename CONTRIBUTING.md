# Contributing to `samsung-tizen-local`

Thank you for helping improve local, cloud-free control for Samsung Tizen TVs and Q-Series Soundbars!

---

## Ways to Contribute

1. **Test Additional Hardware & Submit Compatibility Reports:**
   Most needed right now: empirical probe results for **2020–2025+ Samsung TVs (Tizen 5.5–9+)** and additional **Q-Series Soundbar models** via our [Device Compatibility issue template](./.github/ISSUE_TEMPLATE/device_compatibility.yml).
2. **Bug Reports & Feature Pull Requests:**
   Fix edge cases, expand firmware/generation profiles in [profiles.py](./custom_components/samsung_tizen_local/profiles.py), or help verify newer models listed in [docs/ROADMAP.md](./docs/ROADMAP.md).
3. **Documentation & Limitations:**
   Document newly discovered Samsung firmware behaviors in [docs/LIMITATIONS.md](./docs/LIMITATIONS.md).

---

## Gathering Hardware Telemetry Safely

Use the read-only probe CLIs included in `scripts/` (do not trigger `createAccessToken` unless you intend to re-pair):

```zsh
# Probe Samsung TV REST / WS / IP Control ports & device info
python3 scripts/probe_tv.py --host <TV_IP>

# Probe linked Q-Series Soundbar discovery & :1516 capabilities
python3 scripts/probe_soundbar.py --host <SOUNDBAR_IP>
```

> [!CAUTION]
> Always scrub real tokens, MAC addresses, device UUIDs (`duid`), and private network details before pasting CLI output into GitHub issues or pull requests.

---

## Critical Engineering Guardrails

### 1. On-TV Agent (`tv-agent/`) Must Remain Pure ES5
Samsung Tizen `5.0` runs **Node.js `v4.4.3`** (`lwnode`) for `<tizen:service>` and **Chromium `M63`** for `index.html`:
- **No ES6+ syntax** inside `tv-agent/` (`let`, `const`, arrow functions `=>`, template literals `` ` ``, `class`, destructuring, spread, `async/await`). Use `var` and `function`.
- In `tv-agent/service/*.js`, never assume standard modern `Buffer` behavior — on Node `v4.4.3`, `Buffer.from === Uint8Array.from` (which breaks multi-byte WebSocket frames). Keep `new Buffer(..., "utf8")` / explicit frame helpers.
- The static ES5 guard inside `tests/tv_agent/test_agent.js` enforces this on every run.

### 2. Preserve IP Control & Firmware Safety Rules
- **Respect `-32003 Invalid operation`:** Never fall back to `KEY_VOLUP` / `KEY_VOLDOWN` bursts when `:1515`/`:1516` returns mode-locked `-32003` (for example in Optical or Q-Symphony modes).
- **Keep Coexistence Clean:** Never hijack SmartThings OCF, and never require changing Tizen Developer Mode `Host PC IP` away from `127.0.0.1`.
- **Single-Token Hygiene:** Do not invoke `createAccessToken` in background polling loops unless re-pairing an explicit `-32010` unauthorized rejection.

### 3. Zero Secrets or Personal Environment References
- Never commit `tv-agent/config.local.json`, `.wgt` build outputs, Bearer tokens, IP Control tokens, real MACs/DUIDs, or local filesystem paths.
- Use `192.168.1.50` (HA), `192.168.1.100` (TV), `192.168.1.101` (Soundbar), and `aa:bb:cc:dd:ee:ff` (MAC) in tests and docs.

---

## Running Local Checks & Tests

All checks must pass before submitting a PR:

```zsh
# 1. On-TV Agent static ES5 guard + HTTP/WS/Watcher tests
node tests/tv_agent/test_agent.js

# 2. Home Assistant integration + .wgt packaging pytest suite
uv run --no-project --with pytest --with pytest-asyncio --with aiohttp --with pyyaml \
  pytest tests/ha_integration -v

# 3. Python formatting & lint checks
uv run --no-project --with ruff ruff format --check --config pyproject.toml .
uv run --no-project --with ruff ruff check --config pyproject.toml .
```

If you modify wire formats, endpoints, or pairing steps, update [docs/PROTOCOL.md](./docs/PROTOCOL.md) and unit tests in the same PR.
