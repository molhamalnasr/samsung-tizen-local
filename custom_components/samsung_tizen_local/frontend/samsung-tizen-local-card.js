/**
 * Samsung Tizen Local — Zero-Config Lovelace Card (`custom:samsung-tizen-local-card`)
 * Unified local control for Samsung Tizen TVs & linked Q-Series Soundbars.
 * Zero external runtime dependencies; uses native Home Assistant theme tokens.
 */

const CARD_TYPE = "samsung-tizen-local-card";
const EDITOR_TYPE = "samsung-tizen-local-card-editor";
const DOMAIN = "samsung_tizen_local";
const HDMI_INPUT_NAMES = new Set(["tv", "hdmi1", "hdmi2", "hdmi3", "hdmi4"]);
const ALL_SECTIONS = ["tv", "soundbar", "apps", "remote", "input", "settings", "ambient", "art"];
const DEFAULT_SECTIONS = ["tv", "soundbar", "apps", "remote", "input", "settings"];
const SECTION_LABELS = {
  tv: "TV Controls & Volume",
  soundbar: "Linked Q-Series Soundbar",
  apps: "Apps & HDMI Inputs",
  remote: "Remote & Touchpad",
  input: "Input & Actions (URL, Keyboard, Alert, Camera)",
  settings: "TV Picture, Sound & Audio Output",
  ambient: "Ambient Mode & Sleep Timer",
  art: "Frame Art Mode (The Frame TVs only)",
};
const DEFAULT_INPUT_TABS = ["url", "text", "alert", "camera"];
const INPUT_TAB_LABELS = {
  url: "Open URL / YouTube",
  text: "TV Keyboard",
  alert: "TV Alert",
  camera: "Live Camera",
};
const INPUT_TAB_SHORT = {
  url: "Open URL",
  text: "Keyboard",
  alert: "TV Alert",
  camera: "Camera",
};
const MATTE_OPTIONS = [
  { value: "none", label: "No matte" },
  { value: "modern_warm", label: "Modern · Warm" },
  { value: "modern_polar", label: "Modern · Polar" },
  { value: "shadowbox_polar", label: "Shadowbox · Polar" },
  { value: "shadowbox_sand", label: "Shadowbox · Sand" },
  { value: "flexible_warm", label: "Flexible · Warm" },
];

const TILE_PALETTE = [
  "#e53935",
  "#d81b60",
  "#8e24aa",
  "#5e35b1",
  "#3949ab",
  "#1e88e5",
  "#039be5",
  "#00897b",
  "#43a047",
  "#fb8c00",
  "#f4511e",
  "#546e7a",
];

const ICONS = {
  power: `<svg viewBox="0 0 24 24"><path d="M13 3h-2v10h2V3zm4.83 2.17l-1.42 1.42A6.92 6.92 0 0 1 19 12c0 3.87-3.13 7-7 7s-7-3.13-7-7c0-2.19 1-4.15 2.58-5.42L6.17 5.17A8.932 8.932 0 0 0 3 12a9 9 0 0 0 18 0c0-2.74-1.23-5.18-3.17-6.83z"/></svg>`,
  volUp: `<svg viewBox="0 0 24 24"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></svg>`,
  volMute: `<svg viewBox="0 0 24 24"><path d="M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51A8.796 8.796 0 0 0 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06a8.99 8.99 0 0 0 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z"/></svg>`,
  play: `<svg viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg>`,
  pause: `<svg viewBox="0 0 24 24"><path d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg>`,
  stop: `<svg viewBox="0 0 24 24"><path d="M6 6h12v12H6z"/></svg>`,
  rewind: `<svg viewBox="0 0 24 24"><path d="M11 18V6l-8.5 6 8.5 6zm.5-6l8.5 6V6l-8.5 6z"/></svg>`,
  ff: `<svg viewBox="0 0 24 24"><path d="M4 18l8.5-6L4 6v12zm9-12v12l8.5-6L13 6z"/></svg>`,
  home: `<svg viewBox="0 0 24 24"><path d="M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z"/></svg>`,
  back: `<svg viewBox="0 0 24 24"><path d="M20 11H7.83l5.59-5.59L12 4l-8 8 8 8 1.41-1.41L7.83 13H20v-2z"/></svg>`,
  up: `<svg viewBox="0 0 24 24"><path d="M7.41 15.41L12 10.83l4.59 4.58L18 14l-6-6-6 6z"/></svg>`,
  down: `<svg viewBox="0 0 24 24"><path d="M7.41 8.59L12 13.17l4.59-4.58L18 10l-6 6-6-6z"/></svg>`,
  left: `<svg viewBox="0 0 24 24"><path d="M15.41 16.59L10.83 12l4.58-4.59L14 6l-6 6 6 6z"/></svg>`,
  right: `<svg viewBox="0 0 24 24"><path d="M8.59 16.59L13.17 12 8.59 7.41 10 6l6 6-6 6z"/></svg>`,
  soundbar: `<svg viewBox="0 0 24 24"><path d="M2 9a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9zm4 3a1.5 1.5 0 1 0 0 .01V12zm6 0a1.5 1.5 0 1 0 0 .01V12zm6 0a1.5 1.5 0 1 0 0 .01V12z"/></svg>`,
  tv: `<svg viewBox="0 0 24 24"><path d="M21 3H3c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h5v2h8v-2h5c1.1 0 1.99-.9 1.99-2L23 5c0-1.1-.9-2-2-2zm0 14H3V5h18v12z"/></svg>`,
  download: `<svg viewBox="0 0 24 24"><path d="M5 20h14v-2H5v2zM19 9h-4V3H9v6H5l7 7 7-7z"/></svg>`,
  close: `<svg viewBox="0 0 24 24"><path d="M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z"/></svg>`,
  send: `<svg viewBox="0 0 24 24"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></svg>`,
  art: `<svg viewBox="0 0 24 24"><path d="M21 19V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2zM8.5 13.5l2.5 3.01L14.5 12l4.5 6H5l3.5-4.5z"/></svg>`,
  ambient: `<svg viewBox="0 0 24 24"><path d="M20 4H4c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h4v2h8v-2h4c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 12H4V6h16v10zM6.5 14l2.75-3.5 2 2.5 2.75-3.5L17.5 14h-11z"/></svg>`,
};

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function tileColor(name) {
  let hash = 0;
  const str = String(name || "");
  for (let i = 0; i < str.length; i += 1) {
    hash = (hash * 31 + str.charCodeAt(i)) >>> 0;
  }
  return TILE_PALETTE[hash % TILE_PALETTE.length];
}

function tileInitials(name) {
  const parts = String(name || "?")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (parts.length >= 2) {
    return (parts[0][0] + parts[1][0]).toUpperCase();
  }
  return (parts[0] || "?").slice(0, 2).toUpperCase();
}

function normalizeSections(raw) {
  if (!Array.isArray(raw) || raw.length === 0) {
    return [...DEFAULT_SECTIONS];
  }
  const allowed = new Set(ALL_SECTIONS);
  const out = raw.filter((s) => allowed.has(s));
  return out.length ? out : [...DEFAULT_SECTIONS];
}

function normalizeInputTabs(raw) {
  if (!Array.isArray(raw) || raw.length === 0) {
    return [...DEFAULT_INPUT_TABS];
  }
  const allowed = new Set(DEFAULT_INPUT_TABS);
  const out = raw.filter((t) => allowed.has(t));
  return out.length ? out : [...DEFAULT_INPUT_TABS];
}

function normalizeHiddenApps(raw) {
  if (!raw) return [];
  const list = Array.isArray(raw) ? raw : String(raw).split(",");
  return list.map((item) => String(item || "").trim()).filter(Boolean);
}

function normalizeBaseAppName(name) {
  return String(name || "")
    .split(/\s+[-—–]\s+|:\s+/)[0]
    .trim()
    .toLowerCase();
}

const CARD_STYLES = `
:host {
  display: block;
}
ha-card {
  padding: 16px;
  color: var(--primary-text-color);
  background: var(--ha-card-background, var(--card-background-color, #1c1c1c));
  border-radius: var(--ha-card-border-radius, 12px);
  box-sizing: border-box;
  font-family: var(--paper-font-body1_-_font-family, inherit);
}
* {
  box-sizing: border-box;
}
svg {
  width: 20px;
  height: 20px;
  fill: currentColor;
  display: block;
}
.section {
  padding-top: 14px;
  margin-top: 14px;
  border-top: 1px solid var(--divider-color, rgba(255, 255, 255, 0.1));
}
.section:first-child {
  padding-top: 0;
  margin-top: 0;
  border-top: none;
}
.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.section-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--secondary-text-color);
}
.tv-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.tv-title-wrap {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.tv-icon-box {
  width: 42px;
  height: 42px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: color-mix(in srgb, var(--primary-color, #03a9f4) 16%, transparent);
  color: var(--primary-color, #03a9f4);
  flex-shrink: 0;
}
.tv-icon-box.off {
  background: var(--secondary-background-color, rgba(128, 128, 128, 0.15));
  color: var(--secondary-text-color);
}
.tv-name {
  font-size: 16px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.tv-sub {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 2px;
  font-size: 12px;
  color: var(--secondary-text-color);
}
.badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: var(--secondary-background-color, rgba(128, 128, 128, 0.2));
  color: var(--primary-text-color);
}
.badge.playing {
  background: rgba(67, 160, 71, 0.22);
  color: #66bb6a;
}
.badge.on {
  background: color-mix(in srgb, var(--primary-color, #03a9f4) 22%, transparent);
  color: var(--primary-color, #03a9f4);
}
.badge.qsym {
  background: rgba(171, 71, 188, 0.2);
  color: #ce93d8;
}
.btn {
  appearance: none;
  border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.12));
  background: var(--secondary-background-color, rgba(128, 128, 128, 0.14));
  color: var(--primary-text-color);
  border-radius: 10px;
  padding: 8px 12px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  transition: background 0.12s ease, border-color 0.12s ease, transform 0.08s ease;
  user-select: none;
  -webkit-user-select: none;
}
.btn:hover:not(:disabled) {
  border-color: var(--primary-color, #03a9f4);
}
.btn:active:not(:disabled) {
  transform: scale(0.96);
}
.btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.btn.icon-only {
  width: 40px;
  height: 40px;
  padding: 0;
  border-radius: 50%;
}
.btn.power-on {
  background: color-mix(in srgb, var(--primary-color, #03a9f4) 22%, transparent);
  border-color: var(--primary-color, #03a9f4);
  color: var(--primary-color, #03a9f4);
}
.btn.active,
.pill.active {
  background: var(--primary-color, #03a9f4);
  border-color: var(--primary-color, #03a9f4);
  color: #ffffff;
}
.btn.compact {
  padding: 5px 10px;
  font-size: 12px;
  border-radius: 8px;
}
.volume-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}
.volume-slider {
  flex: 1;
  accent-color: var(--primary-color, #03a9f4);
  height: 6px;
  cursor: pointer;
}
.volume-val {
  min-width: 34px;
  text-align: right;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--secondary-text-color);
}
.transport-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.transport-row .btn {
  flex: 1;
  height: 38px;
}
.pill-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.pill {
  appearance: none;
  border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.12));
  background: var(--secondary-background-color, rgba(128, 128, 128, 0.12));
  color: var(--primary-text-color);
  border-radius: 999px;
  padding: 5px 11px;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.12s ease, border-color 0.12s ease;
}
.pill:hover:not(:disabled) {
  border-color: var(--primary-color, #03a9f4);
}
.pill:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.app-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(76px, 1fr));
  gap: 8px;
  margin-top: 10px;
}
.app-tile {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  gap: 6px;
  padding: 8px 6px;
  border-radius: 12px;
  border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.1));
  background: var(--secondary-background-color, rgba(128, 128, 128, 0.1));
  color: var(--primary-text-color);
  cursor: pointer;
  transition: border-color 0.12s ease, transform 0.08s ease;
}
.app-tile:hover {
  border-color: var(--primary-color, #03a9f4);
}
.app-tile:active {
  transform: scale(0.96);
}
.app-tile.active {
  border-color: #66bb6a;
  box-shadow: 0 0 0 1px #66bb6a;
}
.app-logo {
  width: 38px;
  height: 38px;
  border-radius: 10px;
  object-fit: contain;
  background: rgba(255, 255, 255, 0.08);
  padding: 3px;
}
.app-monogram {
  width: 38px;
  height: 38px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 700;
  color: #ffffff;
}
.app-label {
  font-size: 11px;
  line-height: 1.2;
  text-align: center;
  width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kill-badge {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  border: none;
  background: rgba(229, 57, 53, 0.9);
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  padding: 0;
}
.kill-badge svg {
  width: 13px;
  height: 13px;
}
.seg-tabs {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 2px;
  padding: 2px;
  border-radius: 14px;
  background: var(--secondary-background-color, rgba(128, 128, 128, 0.15));
  border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.1));
}
.seg-tab {
  appearance: none;
  border: none;
  background: transparent;
  color: var(--secondary-text-color);
  font-size: 12px;
  font-weight: 600;
  padding: 4px 12px;
  border-radius: 999px;
  cursor: pointer;
}
.seg-tab.active {
  background: var(--primary-color, #03a9f4);
  color: #ffffff;
}
.remote-body {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 16px;
  margin-bottom: 12px;
}
.dpad {
  display: grid;
  grid-template-columns: repeat(3, 52px);
  grid-template-rows: repeat(3, 52px);
  gap: 6px;
}
.dpad .btn {
  width: 52px;
  height: 52px;
  padding: 0;
  border-radius: 14px;
}
.dpad .ok-btn {
  border-radius: 50%;
  font-weight: 700;
  background: color-mix(in srgb, var(--primary-color, #03a9f4) 22%, transparent);
  border-color: var(--primary-color, #03a9f4);
}
.side-col {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.side-col .btn {
  min-width: 72px;
  height: 38px;
}
.touchpad {
  width: 100%;
  height: 156px;
  border-radius: 14px;
  border: 1px dashed var(--divider-color, rgba(255, 255, 255, 0.25));
  background: var(--secondary-background-color, rgba(128, 128, 128, 0.1));
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--secondary-text-color);
  font-size: 12px;
  touch-action: none;
  user-select: none;
  cursor: crosshair;
  margin-bottom: 8px;
}
.pointer-actions {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
  margin-bottom: 12px;
}
.input-bar {
  display: flex;
  gap: 6px;
  align-items: center;
}
.input-bar input,
.input-bar select,
.settings-select {
  background: var(--secondary-background-color, rgba(128, 128, 128, 0.14));
  color: var(--primary-text-color);
  border: 1px solid var(--divider-color, rgba(255, 255, 255, 0.14));
  border-radius: 10px;
  padding: 8px 10px;
  font-size: 13px;
  outline: none;
}
.input-bar input {
  flex: 1;
  min-width: 0;
}
.input-bar input:focus,
.input-bar select:focus,
.settings-select:focus {
  border-color: var(--primary-color, #03a9f4);
}
.settings-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
}
.setting-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.setting-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--secondary-text-color);
  text-transform: uppercase;
  letter-spacing: 0.03em;
}
.soundbar-meta {
  display: flex;
  align-items: center;
  gap: 6px;
}
.toast {
  margin-top: 10px;
  padding: 8px 12px;
  border-radius: 10px;
  font-size: 12px;
  background: color-mix(in srgb, var(--primary-color, #03a9f4) 18%, transparent);
  color: var(--primary-text-color);
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.toast.error {
  background: rgba(229, 57, 53, 0.2);
  color: #ef9a9a;
}
.empty-msg {
  padding: 12px;
  border-radius: 10px;
  background: var(--secondary-background-color, rgba(128, 128, 128, 0.14));
  color: var(--secondary-text-color);
  font-size: 13px;
}
`;

export class SamsungTizenLocalCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = null;
    this._data = null;
    this._lastFetchKey = "";
    this._remoteMode = "dpad";
    this._inputMode = "url";
    this._urlApp = "auto";
    this._alertSeverity = "info";
    this._selectedCamera = "";
    this._inputText = "";
    this._artList = null;
    this._loadingArt = false;
    this._uploadingArt = false;
    this._artMatte = "none";
    this._artUploadUrl = "";
    this._toast = "";
    this._toastError = false;
    this._toastTimer = null;
    this._downloadingLogos = false;
    this._draggingTvVol = null;
    this._draggingSbVol = null;
    this._holdTimer = null;
    this._repeatTimer = null;
    this._touchOrigin = null;
    this._pendingDx = 0;
    this._pendingDy = 0;
    this._pointerBusy = false;
    this._pointerFlushTimer = null;
    this._rendered = false;
  }

  static getConfigElement() {
    return document.createElement(EDITOR_TYPE);
  }

  static getStubConfig(hass) {
    const entities = Object.values(hass?.entities || {});
    const tv = entities.find(
      (entry) =>
        entry.platform === DOMAIN &&
        entry.entity_id.startsWith("media_player.") &&
        !entry.entity_id.includes("soundbar")
    );
    const hasArtSwitch = entities.some(
      (entry) =>
        entry.platform === DOMAIN &&
        entry.entity_id.startsWith("switch.") &&
        entry.entity_id.endsWith("_art_mode")
    );
    const sections = hasArtSwitch ? [...ALL_SECTIONS] : [...DEFAULT_SECTIONS];
    return {
      entity: tv ? tv.entity_id : "",
      sections,
      input_tabs: [...DEFAULT_INPUT_TABS],
    };
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("Please select a Samsung Tizen Local TV media_player entity.");
    }
    const inputTabs = normalizeInputTabs(config.input_tabs);
    this._config = {
      entity: config.entity,
      title: config.title || "",
      sections: normalizeSections(config.sections),
      input_tabs: inputTabs,
      hidden_apps: normalizeHiddenApps(config.hidden_apps),
    };
    if (!inputTabs.includes(this._inputMode)) {
      this._inputMode = inputTabs[0];
    }
    this._lastFetchKey = "";
    if (this._hass) {
      this._maybeFetchCardData();
      this._render();
    }
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;
    this._maybeFetchCardData();
    // Skip re-rendering DOM while the user is actively typing inside an input
    const active = this.shadowRoot?.activeElement;
    if (active && (active.tagName === "INPUT" || active.tagName === "SELECT")) {
      return;
    }
    this._render();
  }

  getCardSize() {
    return 8;
  }

  disconnectedCallback() {
    this._clearHold();
    if (this._toastTimer) clearTimeout(this._toastTimer);
    if (this._pointerFlushTimer) clearTimeout(this._pointerFlushTimer);
  }

  _showToast(message, isError = false) {
    this._toast = message;
    this._toastError = isError;
    if (this._toastTimer) clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => {
      this._toast = "";
      this._toastError = false;
      this._render();
    }, 3500);
    this._render();
  }

  _maybeFetchCardData() {
    if (!this._hass || !this._config?.entity) return;
    const st = this._hass.states[this._config.entity];
    const sbId = this._data?.soundbar?.entity_id;
    const sbSt = sbId ? this._hass.states[sbId] : null;
    const artId = this._data?.tv?.art_mode_entity_id;
    const artSt = artId ? this._hass.states[artId] : null;
    const ambId = this._data?.tv?.ambient_mode_entity_id;
    const ambSt = ambId ? this._hass.states[ambId] : null;
    const sleepId = this._data?.tv?.ambient_sleep_entity_id;
    const sleepSt = sleepId ? this._hass.states[sleepId] : null;
    const key = [
      this._config.entity,
      st?.state,
      st?.attributes?.source,
      Array.isArray(st?.attributes?.source_list) ? st.attributes.source_list.join("|") : "",
      st?.attributes?.app_id,
      st?.attributes?.native_app_id,
      st?.attributes?.daemon_connected,
      st?.attributes?.ip_control_connected,
      sbSt?.state,
      sbSt?.attributes?.sound_mode,
      sbSt?.attributes?.source,
      artSt?.state,
      artSt?.attributes?.current_artwork_id,
      ambSt?.state,
      ambSt?.attributes?.previous_app,
      sleepSt?.state,
      sleepSt?.attributes?.ends_at,
    ].join("|");
    if (this._data !== null && key === this._lastFetchKey) {
      return;
    }
    this._lastFetchKey = key;
    this._hass
      .callWS({ type: `${DOMAIN}/card_data`, entity_id: this._config.entity })
      .then((res) => {
        this._data = res;
        const active = this.shadowRoot?.activeElement;
        if (!active || (active.tagName !== "INPUT" && active.tagName !== "SELECT")) {
          this._render();
        }
      })
      .catch(() => {});
  }

  async _callService(domain, service, data) {
    try {
      await this._hass.callService(domain, service, data);
    } catch (err) {
      this._showToast(err?.message || `Failed to run ${domain}.${service}`, true);
    }
  }

  _sendKey(key) {
    return this._callService(DOMAIN, "send_keys", {
      entity_id: this._config.entity,
      keys: [key],
    });
  }

  _clearHold() {
    if (this._holdTimer) {
      clearTimeout(this._holdTimer);
      this._holdTimer = null;
    }
    if (this._repeatTimer) {
      clearInterval(this._repeatTimer);
      this._repeatTimer = null;
    }
  }

  _findSelectEntity(suffix) {
    const resolved = this._data?.tv?.[`${suffix}_entity_id`];
    if (resolved) return resolved;
    if (!this._hass?.states) return null;
    const tvSlug = this._config.entity.replace(/^media_player\./, "");
    const direct = `select.${tvSlug}_${suffix}`;
    if (this._hass.states[direct]) return direct;
    return null;
  }

  async _downloadLogos() {
    if (this._downloadingLogos || !this._hass) return;
    this._downloadingLogos = true;
    this._render();
    try {
      const res = await this._hass.callWS({
        type: `${DOMAIN}/download_logos`,
        entity_id: this._config.entity,
      });
      this._data = res;
      const summary = res.download_summary || {};
      const count = Object.values(summary).filter((v) => v === "downloaded").length;
      this._showToast(
        count > 0
          ? `Downloaded ${count} new app logo${count === 1 ? "" : "s"}.`
          : "App logos are already up to date."
      );
    } catch (err) {
      this._showToast(err?.message || "Failed to download app logos.", true);
    } finally {
      this._downloadingLogos = false;
      this._render();
    }
  }

  async _loadArtGallery() {
    if (this._loadingArt || !this._hass) return;
    this._loadingArt = true;
    this._render();
    try {
      const res = await this._hass.callWS({
        type: `${DOMAIN}/list_art`,
        entity_id: this._config.entity,
      });
      this._artList = Array.isArray(res?.artworks) ? res.artworks : [];
      if (this._data?.tv) {
        if (typeof res?.art_mode === "boolean") this._data.tv.art_mode_on = res.art_mode;
        if (res?.current_artwork_id) this._data.tv.current_artwork_id = res.current_artwork_id;
      }
      this._showToast(`Loaded ${this._artList.length} artwork${this._artList.length === 1 ? "" : "s"}.`);
    } catch (err) {
      this._showToast(err?.message || "Could not load Frame artworks.", true);
    } finally {
      this._loadingArt = false;
      this._render();
    }
  }

  _getCameraEntities() {
    if (!this._hass?.states) return [];
    return Object.entries(this._hass.states)
      .filter(([eid]) => eid.startsWith("camera."))
      .map(([eid, st]) => ({
        entity_id: eid,
        name: st?.attributes?.friendly_name || eid,
      }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  _flushPointer() {
    if (this._pointerBusy || (this._pendingDx === 0 && this._pendingDy === 0)) {
      return;
    }
    const dx = Math.round(this._pendingDx);
    const dy = Math.round(this._pendingDy);
    this._pendingDx = 0;
    this._pendingDy = 0;
    if (dx === 0 && dy === 0) return;
    this._pointerBusy = true;
    this._hass
      .callService(DOMAIN, "pointer", {
        entity_id: this._config.entity,
        dx,
        dy,
      })
      .catch(() => {})
      .finally(() => {
        this._pointerBusy = false;
        if (this._pendingDx !== 0 || this._pendingDy !== 0) {
          this._pointerFlushTimer = setTimeout(() => this._flushPointer(), 20);
        }
      });
  }

  _renderTvSection(state) {
    const isOn = state.state !== "off" && state.state !== "unavailable";
    const isPlaying = state.state === "playing";
    const name = this._config.title || state.attributes.friendly_name || "Samsung TV";
    const vol =
      this._draggingTvVol !== null
        ? this._draggingTvVol
        : typeof state.attributes.volume_level === "number"
        ? Math.round(state.attributes.volume_level * 100)
        : 0;
    const muted = Boolean(state.attributes.is_volume_muted);
    const source = state.attributes.source || "";
    const qSym = Boolean(this._data?.tv?.q_symphony);
    const stateClass = isPlaying ? "playing" : isOn ? "on" : "";
    const stateLabel = isPlaying ? "Playing" : isOn ? "On" : "Off";

    return `
      <div class="section">
        <div class="tv-header">
          <div class="tv-title-wrap">
            <div class="tv-icon-box ${isOn ? "" : "off"}">${ICONS.tv}</div>
            <div style="min-width:0">
              <div class="tv-name">${esc(name)}</div>
              <div class="tv-sub">
                <span class="badge ${stateClass}">${esc(stateLabel)}</span>
                ${source && isOn ? `<span class="badge">${esc(source)}</span>` : ""}
                ${qSym && isOn ? `<span class="badge qsym">Q-Symphony</span>` : ""}
              </div>
            </div>
          </div>
          <button class="btn icon-only ${isOn ? "power-on" : ""}" data-action="tv-power" title="Toggle TV power">
            ${ICONS.power}
          </button>
        </div>

        <div class="volume-row">
          <button class="btn icon-only" data-action="tv-mute" title="${muted ? "Unmute" : "Mute"}" ${isOn ? "" : "disabled"}>
            ${muted ? ICONS.volMute : ICONS.volUp}
          </button>
          <input class="volume-slider" type="range" min="0" max="100" value="${vol}" data-slider="tv-vol" ${isOn ? "" : "disabled"}>
          <span class="volume-val" id="tv-vol-label">${vol}%</span>
        </div>

        <div class="transport-row">
          <button class="btn" data-key="KEY_REWIND" title="Rewind" ${isOn ? "" : "disabled"}>${ICONS.rewind}</button>
          <button class="btn" data-action="tv-play-pause" title="${isPlaying ? "Pause" : "Play / Pause"}" ${isOn ? "" : "disabled"}>
            ${isPlaying ? ICONS.pause : ICONS.play}
          </button>
          <button class="btn" data-action="tv-stop" title="Stop" ${isOn ? "" : "disabled"}>${ICONS.stop}</button>
          <button class="btn" data-key="KEY_FF" title="Fast Forward" ${isOn ? "" : "disabled"}>${ICONS.ff}</button>
        </div>

        <div class="pill-row">
          <button class="pill" data-key="KEY_HOME" ${isOn ? "" : "disabled"}>Home</button>
          <button class="pill" data-key="KEY_RETURN" ${isOn ? "" : "disabled"}>Back</button>
          <button class="pill" data-key="KEY_MENU" ${isOn ? "" : "disabled"}>Menu</button>
          <button class="pill" data-key="KEY_SOURCE" ${isOn ? "" : "disabled"}>Sources</button>
          <button class="pill" data-key="KEY_GUIDE" ${isOn ? "" : "disabled"}>Guide</button>
          <button class="pill" data-key="KEY_CH_LIST" ${isOn ? "" : "disabled"}>Channels</button>
        </div>
      </div>
    `;
  }

  _renderSoundbarSection() {
    const sb = this._data?.soundbar;
    if (!sb || !sb.entity_id) return "";
    const sbState = this._hass?.states?.[sb.entity_id];
    const isOn = sbState ? sbState.state === "on" : sb.power === "on";
    const vol =
      this._draggingSbVol !== null
        ? this._draggingSbVol
        : typeof sbState?.attributes?.volume_level === "number"
        ? Math.round(sbState.attributes.volume_level * 100)
        : sb.volume ?? 0;
    const muted = Boolean(sbState?.attributes?.is_volume_muted ?? sb.muted);
    const activeMode = sbState?.attributes?.sound_mode || sb.sound_mode || "";
    const activeInput = sbState?.attributes?.source || sb.input_source || "";
    const modes = sb.sound_modes || [];
    const inputs = sb.input_sources || [];

    return `
      <div class="section">
        <div class="section-header">
          <div class="section-title">
            ${ICONS.soundbar}
            <span>${esc(sb.name || "Soundbar")}</span>
            ${sb.codec ? `<span class="badge">${esc(sb.codec)}</span>` : ""}
          </div>
          <button class="btn icon-only ${isOn ? "power-on" : ""}" data-action="sb-power" title="Toggle Soundbar power">
            ${ICONS.power}
          </button>
        </div>

        <div class="volume-row">
          <button class="btn icon-only" data-action="sb-mute" title="${muted ? "Unmute" : "Mute"}" ${isOn ? "" : "disabled"}>
            ${muted ? ICONS.volMute : ICONS.volUp}
          </button>
          <input class="volume-slider" type="range" min="0" max="100" value="${vol}" data-slider="sb-vol" ${isOn ? "" : "disabled"}>
          <span class="volume-val" id="sb-vol-label">${vol}%</span>
        </div>

        ${
          modes.length
            ? `<div class="pill-row" style="margin-bottom:8px">
                ${modes
                  .map(
                    (m) =>
                      `<button class="pill ${m === activeMode ? "active" : ""}" data-sb-mode="${esc(m)}" ${isOn ? "" : "disabled"}>${esc(m)}</button>`
                  )
                  .join("")}
              </div>`
            : ""
        }
        ${
          inputs.length
            ? `<div class="pill-row">
                ${inputs
                  .map(
                    (inp) =>
                      `<button class="pill ${inp === activeInput ? "active" : ""}" data-sb-input="${esc(inp)}" ${isOn ? "" : "disabled"}>${esc(inp)}</button>`
                  )
                  .join("")}
              </div>`
            : ""
        }
      </div>
    `;
  }

  _renderAppsSection(state) {
    const isOn = state.state !== "off" && state.state !== "unavailable";
    const sources = this._data?.sources || ["TV", "HDMI1", "HDMI2", "HDMI3", "HDMI4"];
    const allApps = this._data?.apps || [];
    const hiddenSet = new Set(
      (this._config?.hidden_apps || []).map((v) => String(v).trim().toLowerCase()).filter(Boolean)
    );
    const apps = hiddenSet.size
      ? allApps.filter((app) => {
          const idLower = String(app.id || "").trim().toLowerCase();
          const nameLower = String(app.name || "").trim().toLowerCase();
          const baseLower = normalizeBaseAppName(app.name);
          return (
            !hiddenSet.has(idLower) && !hiddenSet.has(nameLower) && !hiddenSet.has(baseLower)
          );
        })
      : allApps;
    const activeSource = state.attributes.source || "";
    const activeAppId = state.attributes.app_id || "";
    const activeNativeAppId =
      state.attributes.native_app_id || this._data?.tv?.foreground_native_app_id || "";
    const activeAppName = state.attributes.app_name || activeSource;
    const daemonConnected = Boolean(state.attributes.daemon_connected);
    const activeNameLower = activeAppName.trim().toLowerCase();
    const activeBase = normalizeBaseAppName(activeAppName);
    const hasExactIdMatch = apps.some(
      (a) => a.id === activeAppId || (Boolean(activeNativeAppId) && a.id === activeNativeAppId)
    );

    return `
      <div class="section">
        <div class="section-header">
          <div class="section-title"><span>Apps &amp; Inputs</span></div>
          <button class="btn compact" data-action="download-logos" ${this._downloadingLogos ? "disabled" : ""}>
            ${ICONS.download}
            <span>${this._downloadingLogos ? "Downloading..." : "Download Logos"}</span>
          </button>
        </div>

        <div class="pill-row">
          ${sources
            .map(
              (src) =>
                `<button class="pill ${src === activeSource && !activeAppId ? "active" : ""}" data-source="${esc(src)}" ${isOn ? "" : "disabled"}>${esc(src)}</button>`
            )
            .join("")}
        </div>

        ${
          apps.length
            ? `<div class="app-grid">
                ${apps
                  .map((app) => {
                    const appNameLower = String(app.name || "").trim().toLowerCase();
                    const isActive =
                      isOn &&
                      (app.id === activeAppId ||
                        (Boolean(activeNativeAppId) && app.id === activeNativeAppId) ||
                        (!hasExactIdMatch &&
                          ((Boolean(activeNameLower) && appNameLower === activeNameLower) ||
                            (Boolean(activeAppId) &&
                              Boolean(activeBase) &&
                              normalizeBaseAppName(app.name) === activeBase))));
                    const visual = app.logo
                      ? `<img class="app-logo" src="${esc(app.logo)}" alt="${esc(app.name)}" loading="lazy">`
                      : `<div class="app-monogram" style="background:${tileColor(app.name)}">${esc(tileInitials(app.name))}</div>`;
                    return `
                      <div class="app-tile ${isActive ? "active" : ""}" data-app-id="${esc(app.id)}" data-app-name="${esc(app.name)}" role="button" tabindex="0">
                        ${
                          isActive && daemonConnected
                            ? `<button class="kill-badge" data-kill-app="${esc(app.id)}" title="Force-kill ${esc(app.name)}">${ICONS.close}</button>`
                            : ""
                        }
                        ${visual}
                        <div class="app-label">${esc(app.name)}</div>
                      </div>
                    `;
                  })
                  .join("")}
              </div>`
            : allApps.length
              ? `<div class="empty-msg" style="margin-top:8px">All installed apps are hidden in card settings.</div>`
              : `<div class="empty-msg" style="margin-top:8px">App list loads automatically once the On-TV Agent connects.</div>`
        }
      </div>
    `;
  }

  _renderRemoteSection(state) {
    const isOn = state.state !== "off" && state.state !== "unavailable";
    const isDpad = this._remoteMode === "dpad";

    return `
      <div class="section">
        <div class="section-header">
          <div class="section-title"><span>Remote</span></div>
          <div class="seg-tabs">
            <button class="seg-tab ${isDpad ? "active" : ""}" data-remote-mode="dpad">D-Pad</button>
            <button class="seg-tab ${!isDpad ? "active" : ""}" data-remote-mode="touchpad">Touchpad</button>
          </div>
        </div>

        ${
          isDpad
            ? `
              <div class="remote-body" style="margin-bottom:0">
                <div class="side-col">
                  <button class="btn" data-key="KEY_RETURN" title="Back" ${isOn ? "" : "disabled"}>${ICONS.back}</button>
                  <button class="btn" data-key="KEY_HOME" title="Home" ${isOn ? "" : "disabled"}>${ICONS.home}</button>
                  <button class="btn" data-key="KEY_INFO" title="Info" ${isOn ? "" : "disabled"}>Info</button>
                  <button class="btn" data-key="KEY_EXIT" title="Exit" ${isOn ? "" : "disabled"}>Exit</button>
                </div>
                <div class="dpad">
                  <div></div>
                  <button class="btn" data-repeat-key="KEY_UP" title="Up" ${isOn ? "" : "disabled"}>${ICONS.up}</button>
                  <div></div>
                  <button class="btn" data-repeat-key="KEY_LEFT" title="Left" ${isOn ? "" : "disabled"}>${ICONS.left}</button>
                  <button class="btn ok-btn" data-key="KEY_ENTER" title="OK" ${isOn ? "" : "disabled"}>OK</button>
                  <button class="btn" data-repeat-key="KEY_RIGHT" title="Right" ${isOn ? "" : "disabled"}>${ICONS.right}</button>
                  <div></div>
                  <button class="btn" data-repeat-key="KEY_DOWN" title="Down" ${isOn ? "" : "disabled"}>${ICONS.down}</button>
                  <div></div>
                </div>
                <div class="side-col">
                  <button class="btn" data-repeat-key="KEY_VOLUP" title="Volume Up" ${isOn ? "" : "disabled"}>Vol +</button>
                  <button class="btn" data-repeat-key="KEY_VOLDOWN" title="Volume Down" ${isOn ? "" : "disabled"}>Vol −</button>
                  <button class="btn" data-repeat-key="KEY_CHUP" title="Channel Up" ${isOn ? "" : "disabled"}>Ch +</button>
                  <button class="btn" data-repeat-key="KEY_CHDOWN" title="Channel Down" ${isOn ? "" : "disabled"}>Ch −</button>
                </div>
              </div>
            `
            : `
              <div class="touchpad" id="touchpad">Drag to move cursor · Tap to click</div>
              <div class="pointer-actions" style="margin-bottom:0">
                <button class="btn compact" data-pointer-click="left" ${isOn ? "" : "disabled"}>Left Click</button>
                <button class="btn compact" data-pointer-click="right" ${isOn ? "" : "disabled"}>Right Click</button>
                <button class="btn compact" data-pointer-scroll="up" ${isOn ? "" : "disabled"}>Scroll ↑</button>
                <button class="btn compact" data-pointer-scroll="down" ${isOn ? "" : "disabled"}>Scroll ↓</button>
              </div>
            `
        }
      </div>
    `;
  }

  _renderInputSection(state) {
    const isOn = state.state !== "off" && state.state !== "unavailable";
    const tabs = this._config.input_tabs || DEFAULT_INPUT_TABS;
    if (!tabs.includes(this._inputMode)) {
      this._inputMode = tabs[0];
    }
    const showDismiss =
      (this._inputMode === "alert" || this._inputMode === "camera") &&
      Boolean(state.attributes.daemon_connected);

    return `
      <div class="section">
        <div class="section-header">
          <div class="section-title">
            <span>${tabs.length === 1 ? esc(INPUT_TAB_LABELS[tabs[0]]) : "Input"}</span>
          </div>
          ${
            showDismiss
              ? `<button class="btn compact" type="button" data-action="dismiss-display" ${isOn ? "" : "disabled"}>Dismiss</button>`
              : ""
          }
        </div>

        ${
          tabs.length > 1
            ? `<div style="margin-bottom:8px">
                <div class="seg-tabs">
                  ${tabs
                    .map(
                      (tab) =>
                        `<button class="seg-tab ${this._inputMode === tab ? "active" : ""}" data-input-mode="${esc(tab)}">${esc(INPUT_TAB_SHORT[tab])}</button>`
                    )
                    .join("")}
                </div>
              </div>`
            : ""
        }

        ${this._renderActionInputForm(state, isOn)}
      </div>
    `;
  }

  _renderActionInputForm(state, isOn) {
    const mode = this._inputMode;
    const daemonConnected = Boolean(state.attributes.daemon_connected);

    if (mode === "url") {
      return `
        <form class="input-bar" id="input-form">
          <input
            type="url"
            id="action-input"
            value="${esc(this._inputText)}"
            placeholder="Paste YouTube link or https://..."
            ${isOn ? "" : "disabled"}
          >
          <select id="url-app-select" title="App preference" ${isOn ? "" : "disabled"}>
            <option value="auto" ${this._urlApp === "auto" ? "selected" : ""}>Auto</option>
            <option value="tizentube" ${this._urlApp === "tizentube" ? "selected" : ""}>TizenTube</option>
            <option value="youtube" ${this._urlApp === "youtube" ? "selected" : ""}>YouTube</option>
            <option value="browser" ${this._urlApp === "browser" ? "selected" : ""}>Browser</option>
          </select>
          <button class="btn" type="submit" title="Send" ${isOn ? "" : "disabled"}>${ICONS.send}</button>
        </form>
      `;
    }

    if (mode === "text") {
      return `
        <form class="input-bar" id="input-form">
          <input
            type="text"
            id="action-input"
            value="${esc(this._inputText)}"
            placeholder="Type into open TV keyboard..."
            ${isOn ? "" : "disabled"}
          >
          <button class="btn" type="submit" title="Send" ${isOn ? "" : "disabled"}>${ICONS.send}</button>
        </form>
      `;
    }

    if (mode === "alert") {
      const enabled = isOn && daemonConnected;
      return `
        <form class="input-bar" id="input-form">
          <input
            type="text"
            id="action-input"
            value="${esc(this._inputText)}"
            placeholder="${daemonConnected ? "Send full-screen alert message to TV..." : "Requires paired On-TV Agent"}"
            ${enabled ? "" : "disabled"}
          >
          <select id="alert-sev-select" title="Alert severity" ${enabled ? "" : "disabled"}>
            <option value="info" ${this._alertSeverity === "info" ? "selected" : ""}>Info</option>
            <option value="success" ${this._alertSeverity === "success" ? "selected" : ""}>Success</option>
            <option value="warning" ${this._alertSeverity === "warning" ? "selected" : ""}>Warning</option>
            <option value="alert" ${this._alertSeverity === "alert" ? "selected" : ""}>Alert</option>
          </select>
          <button class="btn" type="submit" title="Show on TV" ${enabled ? "" : "disabled"}>${ICONS.send}</button>
        </form>
      `;
    }

    // mode === "camera"
    const enabled = isOn && daemonConnected;
    const cameras = this._getCameraEntities();
    if (!this._selectedCamera) {
      this._selectedCamera = cameras.length > 0 ? cameras[0].entity_id : "__none__";
    } else if (
      this._selectedCamera !== "__url__" &&
      this._selectedCamera !== "__none__" &&
      !cameras.some((c) => c.entity_id === this._selectedCamera)
    ) {
      this._selectedCamera = cameras.length > 0 ? cameras[0].entity_id : "__none__";
    }
    const isCustomUrl = this._selectedCamera === "__url__";
    const canSubmit = enabled && (isCustomUrl || this._selectedCamera !== "__none__");
    return `
      <form class="input-bar" id="input-form" style="flex-wrap:wrap">
        <select id="camera-entity-select" title="Camera entity" style="flex:1;min-width:160px" ${enabled ? "" : "disabled"}>
          ${
            cameras.length
              ? cameras
                  .map(
                    (c) =>
                      `<option value="${esc(c.entity_id)}" ${c.entity_id === this._selectedCamera ? "selected" : ""}>${esc(c.name)}</option>`
                  )
                  .join("")
              : `<option value="__none__" ${this._selectedCamera === "__none__" ? "selected" : ""}>No Home Assistant cameras found</option>`
          }
          <option value="__url__" ${isCustomUrl ? "selected" : ""}>Custom MJPEG / snapshot URL…</option>
        </select>
        ${
          isCustomUrl
            ? `<input
                type="url"
                id="action-input"
                value="${esc(this._inputText)}"
                placeholder="http://.../stream.mjpg or snapshot URL"
                style="flex:1 1 100%"
                ${enabled ? "" : "disabled"}
              >`
            : ""
        }
        <button class="btn" type="submit" title="Show camera on TV" ${canSubmit ? "" : "disabled"}>${ICONS.send}</button>
      </form>
    `;
  }

  _renderAmbientSection(state) {
    const tv = this._data?.tv;
    if (!tv) return "";
    const isOn = state.state !== "off" && state.state !== "unavailable";
    const daemonConnected = Boolean(state.attributes.daemon_connected);
    const ambEntity = tv.ambient_mode_entity_id;
    const ambSt = ambEntity ? this._hass?.states?.[ambEntity] : null;
    const ambientOn = ambSt ? ambSt.state === "on" : Boolean(tv.ambient_mode_on);
    const prevAppName = ambSt?.attributes?.previous_app || tv.ambient_previous_app || "";
    const returnLabel = ambientOn && prevAppName ? `Return to ${prevAppName}` : "Return to TV";

    const sleepEntity = tv.ambient_sleep_entity_id;
    const sleepSt = sleepEntity ? this._hass?.states?.[sleepEntity] : null;
    const activeSleep =
      sleepSt && sleepSt.state !== "unknown" && sleepSt.state !== "unavailable"
        ? sleepSt.state
        : tv.ambient_sleep_timer || "Off";
    const sleepOpts =
      Array.isArray(sleepSt?.attributes?.options) && sleepSt.attributes.options.length
        ? sleepSt.attributes.options
        : tv.ambient_sleep_options || ["Off", "1 hour", "2 hours", "3 hours", "4 hours"];
    const endsAt = sleepSt?.attributes?.ends_at ?? tv.ambient_sleep_ends_at;
    let sleepUntilLabel = "";
    if (activeSleep !== "Off" && typeof endsAt === "number" && endsAt > Date.now() / 1000) {
      const dt = new Date(endsAt * 1000);
      const hh = String(dt.getHours()).padStart(2, "0");
      const mm = String(dt.getMinutes()).padStart(2, "0");
      sleepUntilLabel = `Off at ${hh}:${mm}`;
    }

    const shortSleep = (opt) => opt.replace(" hours", "h").replace(" hour", "h");

    return `
      <div class="section">
        <div class="section-header">
          <div class="section-title">
            ${ICONS.ambient}
            <span>Ambient Mode</span>
            ${ambientOn && isOn ? `<span class="badge on">Active</span>` : ""}
            ${sleepUntilLabel && isOn ? `<span class="badge">${esc(sleepUntilLabel)}</span>` : ""}
          </div>
          <button
            class="btn compact ${ambientOn && isOn ? "active" : ""}"
            type="button"
            data-action="${ambientOn ? "ambient-exit" : "ambient-enter"}"
            ${isOn ? "" : "disabled"}
          >
            ${ambientOn ? esc(returnLabel) : "Enter Ambient"}
          </button>
        </div>

        <div class="pill-row" style="margin-bottom:10px">
          <button class="pill ${ambientOn && isOn ? "active" : ""}" type="button" data-action="ambient-enter" ${isOn ? "" : "disabled"}>Ambient Mode</button>
          <button class="pill" type="button" data-action="ambient-exit" ${isOn ? "" : "disabled"}>${esc(returnLabel)}</button>
          <button class="pill" type="button" data-action="ambient-settings" ${isOn && daemonConnected ? "" : "disabled"} title="Open Ambient Settings on TV (Auto Brightness)">Ambient Settings</button>
        </div>

        <div class="setting-item">
          <label class="setting-label">Sleep After</label>
          <div class="pill-row">
            ${sleepOpts
              .map(
                (opt) =>
                  `<button class="pill ${opt === activeSleep ? "active" : ""}" type="button" data-ambient-sleep="${esc(opt)}" ${isOn ? "" : "disabled"}>${esc(shortSleep(opt))}</button>`
              )
              .join("")}
          </div>
        </div>
      </div>
    `;
  }

  _renderArtSection(state) {
    const tv = this._data?.tv;
    if (!tv) return "";
    if (!tv.frame_tv_support) {
      return `
        <div class="section">
          <div class="section-header">
            <div class="section-title">
              ${ICONS.art}
              <span>Frame Art Mode</span>
              <span class="badge">Not Supported</span>
            </div>
          </div>
          <div class="empty-msg">
            This TV does not support Samsung The Frame Art Mode (<code>FrameTVSupport</code> is disabled).
            Uncheck <strong>Frame Art Mode</strong> in the card editor to hide this section.
          </div>
        </div>
      `;
    }
    const artSwitchId = tv.art_mode_entity_id;
    const artSwitchSt = artSwitchId ? this._hass?.states?.[artSwitchId] : null;
    const artOn = artSwitchSt ? artSwitchSt.state === "on" : Boolean(tv.art_mode_on);
    const currentId = artSwitchSt?.attributes?.current_artwork_id || tv.current_artwork_id || "";
    const reachable = state.state !== "unavailable" && tv.power !== "off";

    return `
      <div class="section">
        <div class="section-header">
          <div class="section-title">
            ${ICONS.art}
            <span>Frame Art Mode</span>
            ${artOn ? `<span class="badge on">Active</span>` : ""}
            ${currentId ? `<span class="badge">${esc(currentId)}</span>` : ""}
          </div>
          <button class="btn compact ${artOn ? "active" : ""}" data-action="art-toggle" ${reachable ? "" : "disabled"}>
            ${artOn ? "Art Mode On" : "Art Mode Off"}
          </button>
        </div>

        <div class="input-bar" style="margin-bottom:8px">
          <button class="btn compact" type="button" data-action="art-load" ${!reachable || this._loadingArt ? "disabled" : ""}>
            ${this._loadingArt ? "Loading..." : "Load Gallery"}
          </button>
          <select id="art-matte-select" title="Matte border" style="flex:1" ${reachable ? "" : "disabled"}>
            ${MATTE_OPTIONS.map(
              (m) =>
                `<option value="${esc(m.value)}" ${m.value === this._artMatte ? "selected" : ""}>${esc(m.label)}</option>`
            ).join("")}
          </select>
        </div>

        ${
          Array.isArray(this._artList) && this._artList.length
            ? `<div class="pill-row" style="margin-bottom:10px;max-height:110px;overflow:auto">
                ${this._artList
                  .slice(0, 32)
                  .map(
                    (a) =>
                      `<button class="pill ${a.content_id === currentId ? "active" : ""}" data-art-id="${esc(a.content_id)}" ${reachable ? "" : "disabled"}>${esc(a.content_id)}</button>`
                  )
                  .join("")}
              </div>`
            : ""
        }

        <form class="input-bar" id="art-upload-form">
          <input
            type="text"
            id="art-upload-input"
            value="${esc(this._artUploadUrl)}"
            placeholder="Upload JPEG/PNG URL or media-source://..."
            ${reachable && !this._uploadingArt ? "" : "disabled"}
          >
          <button class="btn compact" type="submit" ${reachable && !this._uploadingArt ? "" : "disabled"}>
            ${this._uploadingArt ? "Uploading..." : "Upload"}
          </button>
        </form>
      </div>
    `;
  }

  _renderSettingsSection(state) {
    const tv = this._data?.tv;
    if (!tv || !tv.ip_control_connected) return "";
    const isOn = state.state !== "off" && state.state !== "unavailable";

    const resolveSelectState = (key, fallbackVal, fallbackOpts, fallbackEnabled) => {
      const entityId = this._findSelectEntity(key);
      const st = entityId ? this._hass?.states?.[entityId] : null;
      const available = st ? st.state !== "unavailable" : Boolean(fallbackEnabled);
      const current =
        st && st.state !== "unknown" && st.state !== "unavailable" ? st.state : fallbackVal;
      const options =
        Array.isArray(st?.attributes?.options) && st.attributes.options.length
          ? st.attributes.options
          : fallbackOpts || [];
      return { current, options, enabled: isOn && available };
    };

    const audio = resolveSelectState(
      "audio_output",
      tv.speaker_select,
      tv.audio_output_options,
      tv.audio_output_available
    );
    const pic = resolveSelectState(
      "picture_mode",
      tv.picture_mode,
      tv.picture_mode_options,
      tv.picture_mode_available
    );
    const snd = resolveSelectState(
      "sound_mode",
      tv.sound_mode,
      tv.sound_mode_options,
      tv.sound_mode_available
    );

    const renderSelect = (label, key, info) => `
      <div class="setting-item">
        <label class="setting-label">${esc(label)}</label>
        <select class="settings-select" data-tv-setting="${esc(key)}" ${info.enabled ? "" : "disabled"}>
          ${info.options
            .map(
              (opt) =>
                `<option value="${esc(opt)}" ${opt === info.current ? "selected" : ""}>${esc(opt)}</option>`
            )
            .join("")}
        </select>
      </div>
    `;

    return `
      <div class="section">
        <div class="section-header">
          <div class="section-title"><span>TV Settings</span></div>
        </div>
        <div class="settings-grid">
          ${renderSelect("Audio Output", "audio_output", audio)}
          ${renderSelect("Picture Mode", "picture_mode", pic)}
          ${renderSelect("Sound Mode", "sound_mode", snd)}
        </div>
      </div>
    `;
  }

  _render() {
    if (!this.shadowRoot || !this._config || !this._hass) return;
    const state = this._hass.states[this._config.entity];
    if (!state) {
      this.shadowRoot.innerHTML = `<style>${CARD_STYLES}</style><ha-card><div class="empty-msg">Entity not found: <code>${esc(this._config.entity)}</code></div></ha-card>`;
      return;
    }

    const sectionHtml = this._config.sections
      .map((sec) => {
        if (sec === "tv") return this._renderTvSection(state);
        if (sec === "soundbar") return this._renderSoundbarSection();
        if (sec === "apps") return this._renderAppsSection(state);
        if (sec === "remote") return this._renderRemoteSection(state);
        if (sec === "input") return this._renderInputSection(state);
        if (sec === "settings") return this._renderSettingsSection(state);
        if (sec === "ambient") return this._renderAmbientSection(state);
        if (sec === "art") return this._renderArtSection(state);
        return "";
      })
      .filter(Boolean)
      .join("");

    const toastHtml = this._toast
      ? `<div class="toast ${this._toastError ? "error" : ""}">${esc(this._toast)}</div>`
      : "";

    this.shadowRoot.innerHTML = `
      <style>${CARD_STYLES}</style>
      <ha-card>
        ${sectionHtml}
        ${toastHtml}
      </ha-card>
    `;
    this._bindEvents(state);
  }

  _bindEvents(state) {
    const root = this.shadowRoot;
    const isOn = state.state !== "off" && state.state !== "unavailable";
    const sbEntity = this._data?.soundbar?.entity_id;

    // Single-click action buttons
    root.querySelectorAll("[data-action]").forEach((el) => {
      el.addEventListener("click", () => {
        const act = el.dataset.action;
        if (act === "tv-power") {
          this._callService("media_player", isOn ? "turn_off" : "turn_on", {
            entity_id: this._config.entity,
          });
        } else if (act === "tv-mute") {
          this._callService("media_player", "volume_mute", {
            entity_id: this._config.entity,
            is_volume_muted: !state.attributes.is_volume_muted,
          });
        } else if (act === "tv-play-pause") {
          this._callService("media_player", "media_play_pause", {
            entity_id: this._config.entity,
          });
        } else if (act === "tv-stop") {
          this._callService("media_player", "media_stop", {
            entity_id: this._config.entity,
          });
        } else if (act === "sb-power" && sbEntity) {
          const sbOn = this._hass.states[sbEntity]?.state === "on";
          this._callService("media_player", sbOn ? "turn_off" : "turn_on", {
            entity_id: sbEntity,
          });
        } else if (act === "sb-mute" && sbEntity) {
          const sbMuted = Boolean(this._hass.states[sbEntity]?.attributes?.is_volume_muted);
          this._callService("media_player", "volume_mute", {
            entity_id: sbEntity,
            is_volume_muted: !sbMuted,
          });
        } else if (act === "download-logos") {
          this._downloadLogos();
        } else if (act === "dismiss-display") {
          this._callService(DOMAIN, "dismiss_display", { entity_id: this._config.entity });
          this._showToast("Dismissed TV display.");
        } else if (act === "art-toggle") {
          const artEntity = this._data?.tv?.art_mode_entity_id;
          if (artEntity) {
            const artOn = this._hass.states[artEntity]?.state === "on";
            this._callService("switch", artOn ? "turn_off" : "turn_on", {
              entity_id: artEntity,
            });
          }
        } else if (act === "art-load") {
          this._loadArtGallery();
        } else if (act === "ambient-enter") {
          const ambEntity = this._data?.tv?.ambient_mode_entity_id;
          if (ambEntity) {
            this._callService("switch", "turn_on", { entity_id: ambEntity });
          } else {
            this._sendKey("KEY_AMBIENT");
          }
          this._showToast("Opening Ambient Mode...");
        } else if (act === "ambient-exit") {
          const ambEntity = this._data?.tv?.ambient_mode_entity_id;
          const prevApp =
            (ambEntity ? this._hass.states[ambEntity]?.attributes?.previous_app : null) ||
            this._data?.tv?.ambient_previous_app ||
            "";
          if (ambEntity) {
            this._callService("switch", "turn_off", { entity_id: ambEntity });
          } else {
            this._sendKey("KEY_EXIT");
          }
          this._showToast(prevApp ? `Returning to ${prevApp}...` : "Returning to TV mode...");
        } else if (act === "ambient-settings") {
          const appId = this._data?.tv?.ambient_settings_app_id || "com.samsung.tv.ambientsetting";
          this._callService("media_player", "play_media", {
            entity_id: this._config.entity,
            media_content_type: "app",
            media_content_id: appId,
          });
          this._showToast("Opening Ambient Settings on TV...");
        }
      });
    });

    // Volume sliders
    const tvSlider = root.querySelector('[data-slider="tv-vol"]');
    if (tvSlider) {
      tvSlider.addEventListener("input", () => {
        this._draggingTvVol = Number(tvSlider.value);
        const lbl = root.getElementById("tv-vol-label");
        if (lbl) lbl.textContent = `${this._draggingTvVol}%`;
      });
      tvSlider.addEventListener("change", () => {
        const level = Number(tvSlider.value) / 100;
        this._draggingTvVol = null;
        this._callService("media_player", "volume_set", {
          entity_id: this._config.entity,
          volume_level: level,
        });
      });
    }

    const sbSlider = root.querySelector('[data-slider="sb-vol"]');
    if (sbSlider && sbEntity) {
      sbSlider.addEventListener("input", () => {
        this._draggingSbVol = Number(sbSlider.value);
        const lbl = root.getElementById("sb-vol-label");
        if (lbl) lbl.textContent = `${this._draggingSbVol}%`;
      });
      sbSlider.addEventListener("change", () => {
        const level = Number(sbSlider.value) / 100;
        this._draggingSbVol = null;
        this._callService("media_player", "volume_set", {
          entity_id: sbEntity,
          volume_level: level,
        });
      });
    }

    // Soundbar mode & input pills
    root.querySelectorAll("[data-sb-mode]").forEach((el) => {
      el.addEventListener("click", () => {
        if (!sbEntity) return;
        this._callService("media_player", "select_sound_mode", {
          entity_id: sbEntity,
          sound_mode: el.dataset.sbMode,
        });
      });
    });
    root.querySelectorAll("[data-sb-input]").forEach((el) => {
      el.addEventListener("click", () => {
        if (!sbEntity) return;
        this._callService("media_player", "select_source", {
          entity_id: sbEntity,
          source: el.dataset.sbInput,
        });
      });
    });

    // HDMI source pills
    root.querySelectorAll("[data-source]").forEach((el) => {
      el.addEventListener("click", () => {
        this._callService("media_player", "select_source", {
          entity_id: this._config.entity,
          source: el.dataset.source,
        });
      });
    });

    // App tiles & force-kill button
    root.querySelectorAll("[data-kill-app]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const appId = el.dataset.killApp;
        this._callService(DOMAIN, "kill_app", {
          entity_id: this._config.entity,
          app_id: appId,
        });
        this._showToast("Closing app...");
      });
    });

    root.querySelectorAll("[data-app-id]").forEach((el) => {
      const launch = () => {
        const appName = el.dataset.appName;
        this._callService("media_player", "select_source", {
          entity_id: this._config.entity,
          source: appName,
        });
        this._showToast(`Launching ${appName}...`);
      };
      el.addEventListener("click", launch);
      el.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          launch();
        }
      });
    });

    // Single remote keys
    root.querySelectorAll("[data-key]").forEach((el) => {
      el.addEventListener("click", () => this._sendKey(el.dataset.key));
    });

    // Press-and-hold auto-repeat keys (D-pad & Vol)
    root.querySelectorAll("[data-repeat-key]").forEach((el) => {
      const key = el.dataset.repeatKey;
      el.addEventListener("contextmenu", (ev) => ev.preventDefault());
      el.addEventListener("pointerdown", () => {
        this._clearHold();
        this._sendKey(key);
        this._holdTimer = setTimeout(() => {
          this._repeatTimer = setInterval(() => this._sendKey(key), 180);
        }, 400);
      });
      el.addEventListener("pointerup", () => this._clearHold());
      el.addEventListener("pointerleave", () => this._clearHold());
      el.addEventListener("pointercancel", () => this._clearHold());
    });

    // Segmented mode switches
    root.querySelectorAll("[data-remote-mode]").forEach((el) => {
      el.addEventListener("click", () => {
        this._remoteMode = el.dataset.remoteMode;
        this._render();
      });
    });
    root.querySelectorAll("[data-input-mode]").forEach((el) => {
      el.addEventListener("click", () => {
        this._inputMode = el.dataset.inputMode;
        this._render();
      });
    });

    // Touchpad gestures
    const pad = root.getElementById("touchpad");
    if (pad) {
      pad.addEventListener("pointerdown", (ev) => {
        pad.setPointerCapture(ev.pointerId);
        this._touchOrigin = { x: ev.clientX, y: ev.clientY, lastX: ev.clientX, lastY: ev.clientY, moved: 0 };
      });
      pad.addEventListener("pointermove", (ev) => {
        if (!this._touchOrigin) return;
        const dx = (ev.clientX - this._touchOrigin.lastX) * 2.2;
        const dy = (ev.clientY - this._touchOrigin.lastY) * 2.2;
        this._touchOrigin.lastX = ev.clientX;
        this._touchOrigin.lastY = ev.clientY;
        this._touchOrigin.moved += Math.abs(dx) + Math.abs(dy);
        this._pendingDx += dx;
        this._pendingDy += dy;
        this._flushPointer();
      });
      pad.addEventListener("pointerup", () => {
        if (this._touchOrigin && this._touchOrigin.moved < 10) {
          this._callService(DOMAIN, "pointer", {
            entity_id: this._config.entity,
            click: "left",
          });
        }
        this._touchOrigin = null;
      });
      pad.addEventListener("pointercancel", () => {
        this._touchOrigin = null;
      });
    }

    root.querySelectorAll("[data-pointer-click]").forEach((el) => {
      el.addEventListener("click", () => {
        this._callService(DOMAIN, "pointer", {
          entity_id: this._config.entity,
          click: el.dataset.pointerClick,
        });
      });
    });
    root.querySelectorAll("[data-pointer-scroll]").forEach((el) => {
      el.addEventListener("click", () => {
        this._callService(DOMAIN, "pointer", {
          entity_id: this._config.entity,
          scroll: el.dataset.pointerScroll,
          steps: 3,
        });
      });
    });

    // Keyboard / Open URL / Alert / Camera form
    const inputEl = root.getElementById("action-input");
    if (inputEl) {
      inputEl.addEventListener("input", () => {
        this._inputText = inputEl.value;
      });
    }
    const appSel = root.getElementById("url-app-select");
    if (appSel) {
      appSel.addEventListener("change", () => {
        this._urlApp = appSel.value;
      });
    }
    const sevSel = root.getElementById("alert-sev-select");
    if (sevSel) {
      sevSel.addEventListener("change", () => {
        this._alertSeverity = sevSel.value;
      });
    }
    const camSel = root.getElementById("camera-entity-select");
    if (camSel) {
      camSel.addEventListener("change", () => {
        this._selectedCamera = camSel.value;
        this._render();
      });
    }
    const form = root.getElementById("input-form");
    if (form) {
      form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const val = (this._inputText || "").trim();
        if (this._inputMode === "url") {
          if (!val) return;
          await this._callService(DOMAIN, "open_url", {
            entity_id: this._config.entity,
            url: val,
            app: this._urlApp,
          });
          this._inputText = "";
          this._showToast("Opened URL on TV.");
        } else if (this._inputMode === "text") {
          if (!val) return;
          await this._callService(DOMAIN, "send_text", {
            entity_id: this._config.entity,
            text: val,
            done: true,
          });
          this._inputText = "";
          this._showToast("Sent text to TV keyboard.");
        } else if (this._inputMode === "alert") {
          if (!val) return;
          await this._callService(DOMAIN, "show_message", {
            entity_id: this._config.entity,
            message: val,
            severity: this._alertSeverity,
          });
          this._inputText = "";
          this._showToast("Alert sent to TV.");
        } else if (this._inputMode === "camera") {
          if (!this._selectedCamera || this._selectedCamera === "__none__") {
            return;
          }
          if (this._selectedCamera === "__url__") {
            if (!val) return;
            await this._callService(DOMAIN, "play_camera", {
              entity_id: this._config.entity,
              stream_url: [val],
              snapshot_url: [val],
            });
            this._inputText = "";
          } else {
            await this._callService(DOMAIN, "play_camera", {
              entity_id: this._config.entity,
              camera_entity_id: [this._selectedCamera],
            });
          }
          this._showToast("Opened camera on TV.");
        }
      });
    }

    // Frame Art Mode gallery & upload
    const matteSel = root.getElementById("art-matte-select");
    if (matteSel) {
      matteSel.addEventListener("change", () => {
        this._artMatte = matteSel.value;
      });
    }
    root.querySelectorAll("[data-art-id]").forEach((el) => {
      el.addEventListener("click", async () => {
        const cid = el.dataset.artId;
        await this._callService(DOMAIN, "select_art", {
          entity_id: this._config.entity,
          content_id: cid,
          show: true,
          matte_id: this._artMatte,
        });
        this._showToast(`Selected artwork ${cid}.`);
      });
    });
    const artInput = root.getElementById("art-upload-input");
    if (artInput) {
      artInput.addEventListener("input", () => {
        this._artUploadUrl = artInput.value;
      });
    }
    const artForm = root.getElementById("art-upload-form");
    if (artForm) {
      artForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const url = (this._artUploadUrl || "").trim();
        if (!url || this._uploadingArt) return;
        this._uploadingArt = true;
        this._render();
        try {
          await this._callService(DOMAIN, "upload_art", {
            entity_id: this._config.entity,
            image_url: url,
            matte_id: this._artMatte,
            show: true,
          });
          this._artUploadUrl = "";
          this._showToast("Artwork uploaded to The Frame.");
          await this._loadArtGallery();
        } finally {
          this._uploadingArt = false;
          this._render();
        }
      });
    }

    // Ambient Mode sleep timer pills
    root.querySelectorAll("[data-ambient-sleep]").forEach((el) => {
      el.addEventListener("click", () => {
        const sleepEntity = this._data?.tv?.ambient_sleep_entity_id;
        const opt = el.dataset.ambientSleep;
        if (sleepEntity) {
          this._callService("select", "select_option", {
            entity_id: sleepEntity,
            option: opt,
          });
          this._showToast(
            opt === "Off" ? "Sleep timer cancelled." : `TV will power off after ${opt}.`
          );
        }
      });
    });

    // TV Settings selects
    root.querySelectorAll("[data-tv-setting]").forEach((sel) => {
      sel.addEventListener("change", () => {
        const selectEntity = this._findSelectEntity(sel.dataset.tvSetting);
        if (selectEntity) {
          this._callService("select", "select_option", {
            entity_id: selectEntity,
            option: sel.value,
          });
        }
      });
    });
  }
}

class SamsungTizenLocalCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = {};
    this._form = null;
    this._lastSchemaKey = "";
  }

  setConfig(config) {
    this._config = { ...(config || {}) };
    this._syncForm(true);
  }

  set hass(hass) {
    this._hass = hass;
    this._syncForm(false);
  }

  connectedCallback() {
    this._syncForm(true);
  }

  _collectAppOptions() {
    const seen = new Map();
    const addOption = (raw) => {
      const val = String(raw || "").trim();
      if (!val) return;
      const lower = val.toLowerCase();
      if (HDMI_INPUT_NAMES.has(lower) || seen.has(lower)) return;
      seen.set(lower, val);
    };
    const entityId = this._config?.entity;
    const st = entityId ? this._hass?.states?.[entityId] : null;
    const sources = Array.isArray(st?.attributes?.source_list) ? st.attributes.source_list : [];
    sources.forEach(addOption);
    normalizeHiddenApps(this._config?.hidden_apps).forEach(addOption);
    return Array.from(seen.values()).sort((a, b) => a.localeCompare(b));
  }

  _buildSchema(showInputTabs, showHiddenApps, appOptions) {
    const schema = [
      {
        name: "entity",
        required: true,
        selector: {
          entity: { domain: "media_player", integration: DOMAIN },
        },
      },
      {
        name: "title",
        selector: { text: {} },
      },
      {
        name: "sections",
        selector: {
          select: {
            multiple: true,
            reorder: true,
            mode: "list",
            options: ALL_SECTIONS.map((value) => ({
              value,
              label: SECTION_LABELS[value],
            })),
          },
        },
      },
    ];

    if (showInputTabs) {
      schema.push({
        name: "input_tabs",
        selector: {
          select: {
            multiple: true,
            reorder: true,
            mode: "list",
            options: DEFAULT_INPUT_TABS.map((value) => ({
              value,
              label: INPUT_TAB_LABELS[value],
            })),
          },
        },
      });
    }

    if (showHiddenApps) {
      schema.push({
        name: "hidden_apps",
        selector: {
          select: {
            multiple: true,
            custom_value: true,
            mode: "dropdown",
            options: appOptions.map((value) => ({ value, label: value })),
          },
        },
      });
    }

    return schema;
  }

  _ensureForm() {
    if (this._form) return this._form;
    const form = document.createElement("ha-form");
    form.computeLabel = (field) => {
      if (field.name === "entity") return "Samsung TV (media player)";
      if (field.name === "title") return "Custom Title (optional)";
      if (field.name === "sections") return "Visible Sections & Order";
      if (field.name === "input_tabs") return "Input Section Tabs & Order";
      if (field.name === "hidden_apps") return "Hidden Apps (optional)";
      return undefined;
    };
    form.computeHelper = (field) => {
      if (field.name === "sections") {
        return "Toggle or drag to reorder card sections. Frame Art Mode requires a Samsung The Frame TV.";
      }
      if (field.name === "input_tabs") {
        return 'Select and drag-reorder the tabs shown in the "Input & Actions" section.';
      }
      if (field.name === "hidden_apps") {
        return "Choose installed TV apps (or type custom names / app IDs) to hide from the Apps & Inputs grid.";
      }
      return undefined;
    };
    form.addEventListener("value-changed", (ev) => {
      ev.stopPropagation();
      const incoming = ev.detail?.value || {};
      const next = { ...this._config, ...incoming };
      const cleanedHidden = normalizeHiddenApps(next.hidden_apps);
      if (cleanedHidden.length) {
        next.hidden_apps = cleanedHidden;
      } else {
        delete next.hidden_apps;
      }
      if (!next.title) {
        delete next.title;
      }
      this._config = next;
      this._syncForm(true);
      this.dispatchEvent(
        new CustomEvent("config-changed", {
          detail: { config: next },
          bubbles: true,
          composed: true,
        })
      );
    });
    this.shadowRoot.appendChild(form);
    this._form = form;
    return form;
  }

  _syncForm(forceData) {
    if (!this.isConnected && !this._form) return;
    const form = this._ensureForm();
    const sections = normalizeSections(this._config?.sections);
    const showInputTabs = sections.includes("input");
    const showHiddenApps = sections.includes("apps");
    const appOptions = showHiddenApps ? this._collectAppOptions() : [];
    const schemaKey = `${showInputTabs ? 1 : 0}|${showHiddenApps ? 1 : 0}|${appOptions.join("\u001f")}`;

    if (this._hass) {
      form.hass = this._hass;
    }
    if (schemaKey !== this._lastSchemaKey) {
      this._lastSchemaKey = schemaKey;
      form.schema = this._buildSchema(showInputTabs, showHiddenApps, appOptions);
    }
    if (forceData || !form.data) {
      form.data = {
        ...this._config,
        sections,
        input_tabs: normalizeInputTabs(this._config?.input_tabs),
        hidden_apps: normalizeHiddenApps(this._config?.hidden_apps),
      };
    }
  }
}

if (!customElements.get(EDITOR_TYPE)) {
  customElements.define(EDITOR_TYPE, SamsungTizenLocalCardEditor);
}

if (!customElements.get(CARD_TYPE)) {
  customElements.define(CARD_TYPE, SamsungTizenLocalCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === CARD_TYPE)) {
  window.customCards.push({
    type: CARD_TYPE,
    name: "Samsung Tizen Local",
    description:
      "All-in-one local remote, touchpad, keyboard, URL/YouTube launcher, TV alerts & live cameras, app logo grid, TV settings, Frame Art Mode, and linked Q-Series soundbar controls.",
    preview: true,
  });
}
