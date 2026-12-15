"use strict";

var crypto = require("crypto");
var fs = require("fs");
var http = require("http");
var path = require("path");

var wsLib = require("./ws.js");
var watcherLib = require("./watcher.js");

var DEFAULT_PKG_ID = "stlAgent01";
var MAX_HTTP_BODY_BYTES = 4096;
var PAIR_MAX_ATTEMPTS = 5;

function generateTokenHex() {
    return crypto.randomBytes(32).toString("hex");
}

function generatePairingCode() {
    var num = crypto.randomBytes(4).readUInt32BE(0) % 1000000;
    var s = String(num);
    while (s.length < 6) {
        s = "0" + s;
    }
    return s;
}

function ensureDirSync(dirPath) {
    if (!dirPath || fs.existsSync(dirPath)) {
        return;
    }
    var parent = path.dirname(dirPath);
    if (parent && parent !== dirPath && !fs.existsSync(parent)) {
        ensureDirSync(parent);
    }
    fs.mkdirSync(dirPath);
}

function readJsonBody(req, maxBytes, cb) {
    var chunks = [];
    var total = 0;
    var aborted = false;
    req.on("data", function (chunk) {
        if (aborted) {
            return;
        }
        total += chunk.length;
        if (total > maxBytes) {
            aborted = true;
            cb(new Error("too_large"));
            return;
        }
        chunks.push(chunk.toString("utf8"));
    });
    req.on("end", function () {
        if (aborted) {
            return;
        }
        var raw = chunks.join("");
        if (!raw) {
            cb(null, {});
            return;
        }
        try {
            cb(null, JSON.parse(raw));
        } catch (e) {
            cb(new Error("invalid_json"));
        }
    });
}

function normalizeIp(raw) {
    if (!raw || typeof raw !== "string") {
        return "";
    }
    if (raw.indexOf("::ffff:") === 0) {
        return raw.slice(7);
    }
    return raw;
}

function isLoopbackIp(ip) {
    var norm = normalizeIp(ip);
    return norm === "127.0.0.1" || norm === "::1";
}

function isIpAllowed(remoteIp, allowedIps) {
    var norm = normalizeIp(remoteIp);
    var i;
    if (!norm || !allowedIps || !allowedIps.length) {
        return false;
    }
    for (i = 0; i < allowedIps.length; i += 1) {
        if (normalizeIp(allowedIps[i]) === norm) {
            return true;
        }
    }
    return false;
}

function constantTimeEqual(a, b) {
    var strA = typeof a === "string" ? a : "";
    var strB = typeof b === "string" ? b : "";
    var maxLen = Math.max(strA.length, strB.length);
    var diff = strA.length ^ strB.length;
    var i;
    for (i = 0; i < maxLen; i += 1) {
        var ca = i < strA.length ? strA.charCodeAt(i) : 0;
        var cb = i < strB.length ? strB.charCodeAt(i) : 0;
        diff |= ca ^ cb;
    }
    return diff === 0 && strA.length > 0;
}

function extractBearerToken(req) {
    var auth = req && req.headers ? req.headers.authorization : "";
    if (!auth || typeof auth !== "string") {
        return "";
    }
    if (auth.indexOf("Bearer ") === 0 || auth.indexOf("bearer ") === 0) {
        return auth.slice(7).replace(/^\s+|\s+$/g, "");
    }
    return "";
}

function maskToken(token) {
    if (!token || typeof token !== "string") {
        return "(unset)";
    }
    if (token.length <= 8) {
        return "****";
    }
    return token.slice(0, 6) + "...(" + token.length + " chars)";
}

function readAgentVersion(configXmlPath) {
    var xmlPath = configXmlPath || path.join(__dirname, "..", "config.xml");
    try {
        if (!fs.existsSync(xmlPath)) {
            return null;
        }
        var raw = fs.readFileSync(xmlPath, "utf8");
        var match = /<widget\b[^>]*\bversion="([^"]+)"/.exec(raw);
        return match && match[1] ? String(match[1]) : null;
    } catch (e) {
        return null;
    }
}

function readUiAppId(configXmlPath, pkgId) {
    var xmlPath = configXmlPath || path.join(__dirname, "..", "config.xml");
    try {
        if (fs.existsSync(xmlPath)) {
            var raw = fs.readFileSync(xmlPath, "utf8");
            var match = /<tizen:application\b[^>]*\bid="([^"]+)"/.exec(raw);
            if (match && match[1]) {
                return String(match[1]);
            }
        }
    } catch (e) { }
    return (pkgId || DEFAULT_PKG_ID) + ".SamsungTizenLocalAgent";
}

function readJsonFile(filePath) {
    try {
        if (!fs.existsSync(filePath)) {
            return null;
        }
        return JSON.parse(fs.readFileSync(filePath, "utf8"));
    } catch (e) {
        return null;
    }
}

function resolvePkgId(tizenApi) {
    var t = tizenApi || (typeof global.tizen !== "undefined" ? global.tizen : null);
    if (t && t.application && typeof t.application.getCurrentApplication === "function") {
        try {
            var app = t.application.getCurrentApplication();
            if (app && app.appInfo && app.appInfo.packageId) {
                return String(app.appInfo.packageId);
            }
        } catch (e) { }
    }
    return DEFAULT_PKG_ID;
}

function resolveDataPaths(opts) {
    var pkgId = resolvePkgId(opts.tizenApi);
    var dataDir = opts.dataDir || ("/opt/usr/home/owner/apps_rw/" + pkgId + "/data");
    return {
        dataDir: dataDir,
        dataCfgPath: path.join(dataDir, "config.json")
    };
}

function isPairedConfig(cfg) {
    var i;
    if (!cfg || typeof cfg !== "object") {
        return false;
    }
    if (cfg.paired === false) {
        return false;
    }
    if (cfg.paired === true) {
        return true;
    }
    if (!cfg.allowed_ips || !cfg.allowed_ips.length) {
        return false;
    }
    for (i = 0; i < cfg.allowed_ips.length; i += 1) {
        if (!isLoopbackIp(cfg.allowed_ips[i])) {
            return true;
        }
    }
    return false;
}

function persistConfig(dataPaths, cfg) {
    try {
        ensureDirSync(dataPaths.dataDir);
        fs.writeFileSync(dataPaths.dataCfgPath, JSON.stringify(cfg, null, 2), "utf8");
        return true;
    } catch (e) {
        return false;
    }
}

function makeUnpairedConfig(opts) {
    return {
        port: typeof opts.port === "number" ? opts.port : 8765,
        error_port: typeof opts.errorPort === "number" ? opts.errorPort : 8766,
        token: generateTokenHex(),
        allowed_ips: ["127.0.0.1"],
        poll_interval_ms: typeof opts.pollIntervalMs === "number" ? opts.pollIntervalMs : 1000,
        rest_base_url: opts.restBaseUrl || "http://127.0.0.1:8001",
        max_ws_clients: 2,
        paired: false
    };
}

function loadConfig(options) {
    var opts = options || {};
    if (opts.config) {
        return opts.config;
    }
    var dataPaths = resolveDataPaths(opts);
    var dataDir = dataPaths.dataDir;
    var dataCfgPath = dataPaths.dataCfgPath;
    var localCfgPath = opts.bundledCfgPath || path.join(__dirname, "config.local.json");
    var parentLocalCfgPath = path.join(__dirname, "..", "config.local.json");

    var dataCfg = readJsonFile(dataCfgPath);
    if (dataCfg && dataCfg.source === "tv_ui") {
        return dataCfg;
    }

    var bundledCfg = readJsonFile(localCfgPath) || (opts.bundledCfgPath ? null : readJsonFile(parentLocalCfgPath));
    if (bundledCfg) {
        try {
            if (fs.existsSync(dataDir)) {
                fs.writeFileSync(dataCfgPath, JSON.stringify(bundledCfg, null, 2), "utf8");
            }
        } catch (e) { }
        return bundledCfg;
    }

    if (dataCfg) {
        return dataCfg;
    }

    return null;
}

function validateConfig(cfg) {
    if (!cfg || typeof cfg !== "object") {
        return "Configuration file not found";
    }
    if (!cfg.token || typeof cfg.token !== "string" || cfg.token.length < 16 || cfg.token.indexOf("REPLACE_WITH") === 0) {
        return "Valid Bearer token (>= 16 chars) is required; refusing fail-open start";
    }
    if (!cfg.allowed_ips || !cfg.allowed_ips.length) {
        return "allowed_ips list is empty; refusing fail-open start";
    }
    return null;
}

function sendJson(res, code, obj) {
    var body = JSON.stringify(obj);
    res.writeHead(code, {
        "Content-Type": "application/json",
        "Connection": "close"
    });
    res.end(body);
}

function createAgent(options) {
    var opts = options || {};
    var onError = opts.onError || function () { };
    var dataPaths = resolveDataPaths(opts);
    var cfg = loadConfig(opts);
    var cfgErr = null;
    if (!cfg) {
        if (opts.allowUnpaired === false) {
            cfgErr = "Configuration file not found";
        } else {
            cfg = makeUnpairedConfig(opts);
        }
    } else {
        cfgErr = validateConfig(cfg);
    }
    var startedAt = Date.now();
    var agentVersion = opts.agentVersion || readAgentVersion(opts.configXmlPath);
    var uiAppId = opts.uiAppId || readUiAppId(opts.configXmlPath, resolvePkgId(opts.tizenApi));
    var server = null;
    var wsHandler = null;
    var watcher = null;
    var listeningPort = cfg && typeof cfg.port === "number" ? cfg.port : 8765;
    var bindHost = opts.bindHost || "0.0.0.0";
    var pairTtlMs = typeof opts.pairTtlMs === "number" ? opts.pairTtlMs : 60000;
    var pairingState = {
        active: false,
        code: "",
        expiresAt: 0,
        attempts: 0,
        timer: null
    };
    var displayState = {
        active: false,
        mode: null,
        seq: 0,
        id: null,
        title: "",
        message: "",
        severity: "info",
        image_url: null,
        cameras: [],
        caption: "",
        duration_s: 0,
        expiresAt: 0,
        updatedAt: 0,
        timer: null
    };

    function clearDisplayTimer() {
        if (displayState.timer) {
            clearTimeout(displayState.timer);
            displayState.timer = null;
        }
    }

    function normalizeSeverity(raw) {
        var s = typeof raw === "string" ? raw.toLowerCase() : "";
        if (s === "success" || s === "warning" || s === "alert" || s === "info") {
            return s;
        }
        return "info";
    }

    function sanitizeCameras(rawList) {
        var out = [];
        var i;
        var item;
        if (!Array.isArray(rawList)) {
            return out;
        }
        for (i = 0; i < rawList.length && out.length < 4; i += 1) {
            item = rawList[i];
            if (!item || typeof item !== "object") {
                continue;
            }
            if (!item.stream_url && !item.snapshot_url) {
                continue;
            }
            out.push({
                title: item.title ? String(item.title) : ("Camera " + (out.length + 1)),
                stream_url: item.stream_url ? String(item.stream_url) : null,
                snapshot_url: item.snapshot_url ? String(item.snapshot_url) : null,
                refresh_ms: typeof item.refresh_ms === "number" && item.refresh_ms >= 250
                    ? Math.floor(item.refresh_ms)
                    : 1000
            });
        }
        return out;
    }

    function getDisplayPublicState() {
        var now = Date.now();
        if (displayState.active && displayState.expiresAt > 0 && now >= displayState.expiresAt) {
            clearDisplay("expired");
        }
        return {
            active: displayState.active,
            mode: displayState.mode,
            seq: displayState.seq,
            id: displayState.id,
            title: displayState.title,
            message: displayState.message,
            severity: displayState.severity,
            image_url: displayState.image_url,
            cameras: displayState.cameras,
            caption: displayState.caption,
            duration_s: displayState.duration_s,
            remaining_s: (displayState.active && displayState.expiresAt > 0)
                ? Math.max(0, Math.ceil((displayState.expiresAt - now) / 1000))
                : 0,
            updated_at: displayState.updatedAt
        };
    }

    function scheduleDisplayExpiry(durationSec) {
        clearDisplayTimer();
        var secs = typeof durationSec === "number" && isFinite(durationSec) ? durationSec : 0;
        if (secs > 0) {
            displayState.duration_s = secs;
            displayState.expiresAt = Date.now() + Math.round(secs * 1000);
            displayState.timer = setTimeout(function () {
                clearDisplay("expired");
            }, Math.round(secs * 1000));
            if (displayState.timer && typeof displayState.timer.unref === "function") {
                displayState.timer.unref();
            }
        } else {
            displayState.duration_s = 0;
            displayState.expiresAt = 0;
        }
    }

    function clearDisplay(reason) {
        var wasActive = displayState.active;
        var prevId = displayState.id;
        clearDisplayTimer();
        displayState.active = false;
        displayState.mode = null;
        displayState.id = null;
        displayState.title = "";
        displayState.message = "";
        displayState.severity = "info";
        displayState.image_url = null;
        displayState.cameras = [];
        displayState.caption = "";
        displayState.duration_s = 0;
        displayState.expiresAt = 0;
        displayState.updatedAt = Date.now();
        displayState.seq += 1;
        if (wasActive && wsHandler) {
            wsHandler.broadcastJson({
                v: 1,
                type: "display_closed",
                reason: reason || "cleared",
                id: prevId,
                seq: displayState.seq,
                ts: displayState.updatedAt
            });
        }
        return getDisplayPublicState();
    }

    function showDisplay(params) {
        var p = params || {};
        var mode = p.mode === "camera" ? "camera" : "message";
        displayState.active = true;
        displayState.mode = mode;
        displayState.id = p.id ? String(p.id) : null;
        displayState.title = p.title ? String(p.title) : "";
        displayState.message = p.message ? String(p.message) : "";
        displayState.severity = normalizeSeverity(p.severity);
        displayState.image_url = p.image_url ? String(p.image_url) : null;
        displayState.cameras = mode === "camera" ? sanitizeCameras(p.cameras) : [];
        displayState.caption = p.caption ? String(p.caption) : "";
        displayState.updatedAt = Date.now();
        displayState.seq += 1;
        scheduleDisplayExpiry(typeof p.duration === "number" ? p.duration : 0);
        return getDisplayPublicState();
    }

    function updateDisplay(params) {
        var p = params || {};
        if (!displayState.active) {
            if (p.create_if_inactive) {
                return showDisplay(p);
            }
            return null;
        }
        if (p.id && displayState.id && String(p.id) !== displayState.id) {
            return null;
        }
        if (typeof p.title === "string") {
            displayState.title = p.title;
        }
        if (typeof p.message === "string") {
            displayState.message = p.message;
        }
        if (typeof p.severity === "string") {
            displayState.severity = normalizeSeverity(p.severity);
        }
        if (typeof p.image_url === "string") {
            displayState.image_url = p.image_url || null;
        }
        if (typeof p.caption === "string") {
            displayState.caption = p.caption;
        }
        if (Array.isArray(p.cameras) && displayState.mode === "camera") {
            displayState.cameras = sanitizeCameras(p.cameras);
        }
        if (typeof p.duration === "number") {
            scheduleDisplayExpiry(p.duration);
        }
        displayState.updatedAt = Date.now();
        displayState.seq += 1;
        return getDisplayPublicState();
    }

    function clearPairing() {
        if (pairingState.timer) {
            clearTimeout(pairingState.timer);
            pairingState.timer = null;
        }
        pairingState.active = false;
        pairingState.code = "";
        pairingState.expiresAt = 0;
        pairingState.attempts = 0;
    }

    function getPairingPublicStatus() {
        if (pairingState.active && Date.now() >= pairingState.expiresAt) {
            clearPairing();
        }
        return {
            active: pairingState.active,
            code: pairingState.active ? pairingState.code : null,
            expires_in_s: pairingState.active
                ? Math.max(0, Math.ceil((pairingState.expiresAt - Date.now()) / 1000))
                : 0
        };
    }

    function startPairing() {
        clearPairing();
        pairingState.active = true;
        pairingState.code = generatePairingCode();
        pairingState.expiresAt = Date.now() + pairTtlMs;
        pairingState.timer = setTimeout(clearPairing, pairTtlMs);
        if (pairingState.timer && typeof pairingState.timer.unref === "function") {
            pairingState.timer.unref();
        }
        return getPairingPublicStatus();
    }

    function resetPairing() {
        clearPairing();
        cfg.token = generateTokenHex();
        cfg.allowed_ips = ["127.0.0.1"];
        cfg.source = "tv_ui";
        cfg.paired = false;
        persistConfig(dataPaths, cfg);
        if (wsHandler) {
            wsHandler.closeAll();
        }
    }

    if (!cfgErr) {
        watcher = watcherLib.createWatcher({
            tizenApi: opts.tizenApi,
            restBaseUrl: cfg.rest_base_url || "http://127.0.0.1:8001",
            pollIntervalMs: cfg.poll_interval_ms || 1000,
            playbackPollMs: opts.playbackPollMs,
            interruptsPath: opts.interruptsPath,
            readInterrupts: opts.readInterrupts,
            onEvent: function (ev) {
                if (wsHandler) {
                    wsHandler.broadcastJson(ev);
                }
            }
        });
    }

    function buildStatePayload() {
        var st = watcher ? watcher.getState() : { power: "unknown", foreground_app: null, running_apps: [], tv_info: null, playback: null, ts: Date.now() };
        return {
            ok: true,
            v: 1,
            version: agentVersion,
            power: st.power,
            foreground_app: st.foreground_app,
            running_apps: st.running_apps,
            tv_info: st.tv_info,
            playback: st.playback || null,
            ts: st.ts
        };
    }

    function buildHealthPayload() {
        return {
            ok: true,
            v: 1,
            version: agentVersion,
            node: process.version,
            uptime_s: Math.floor((Date.now() - startedAt) / 1000),
            ws_clients: wsHandler ? wsHandler.getClientCount() : 0,
            capabilities: watcher ? watcher.probeCapabilities() : {}
        };
    }

    function handleRpcMessage(client, rawText) {
        var msg;
        try {
            msg = JSON.parse(rawText);
        } catch (e) {
            client.sendJson({ v: 1, type: "rpc_result", id: null, ok: false, error: "Invalid JSON" });
            return;
        }
        var reqId = typeof msg.id !== "undefined" ? msg.id : null;
        var cmd = msg.cmd;
        var params = msg.params || {};

        function replyOk(result) {
            client.sendJson({ v: 1, type: "rpc_result", id: reqId, ok: true, result: result });
        }
        function replyErr(errMsg) {
            client.sendJson({ v: 1, type: "rpc_result", id: reqId, ok: false, error: String(errMsg) });
        }

        if (cmd === "ping") {
            if (reqId !== null) {
                replyOk({ pong: true, ts: Date.now() });
            } else {
                client.sendJson({ v: 1, type: "pong", ts: Date.now() });
            }
            return;
        }
        if (cmd === "get_state") {
            replyOk(buildStatePayload());
            return;
        }
        if (cmd === "probe_capabilities") {
            replyOk(watcher.probeCapabilities());
            return;
        }
        if (cmd === "probe_interrupts") {
            replyOk(watcher.probeInterrupts());
            return;
        }
        if (cmd === "set_store_apps") {
            var mapped = watcher.setStoreApps(params.apps);
            watcher.pollOnce(function () {
                replyOk({ mapped: mapped });
            });
            return;
        }
        if (cmd === "list_apps") {
            watcher.listInstalledApps(function (err, apps) {
                if (err) {
                    replyErr(err.message);
                } else {
                    replyOk({ apps: apps });
                }
            });
            return;
        }
        if (cmd === "launch_app") {
            watcher.launchApp(
                params.app_id,
                {
                    operation: params.operation,
                    uri: params.uri,
                    app_control_data: params.app_control_data
                },
                function (err, res) {
                    if (err) {
                        replyErr(err.message);
                    } else {
                        replyOk(res);
                    }
                }
            );
            return;
        }
        if (cmd === "kill_app") {
            watcher.killApp(params.app_id, function (err, res) {
                if (err) {
                    replyErr(err.message);
                } else {
                    replyOk(res);
                }
            });
            return;
        }
        if (cmd === "show_display") {
            var shown = showDisplay(params);
            if (params.launch_ui === false) {
                replyOk({ display: shown, launched_ui: false });
                return;
            }
            var targetUiAppId = params.ui_app_id ? String(params.ui_app_id) : uiAppId;
            watcher.launchApp(targetUiAppId, {}, function (err) {
                if (err) {
                    replyOk({ display: shown, launched_ui: false, launch_error: err.message });
                } else {
                    replyOk({ display: shown, launched_ui: true });
                }
            });
            return;
        }
        if (cmd === "update_display") {
            var updated = updateDisplay(params);
            if (!updated) {
                replyOk({ updated: false, display: getDisplayPublicState() });
                return;
            }
            replyOk({ updated: true, display: updated });
            return;
        }
        if (cmd === "clear_display") {
            var cleared = clearDisplay(params.reason || "cleared");
            replyOk({ display: cleared });
            return;
        }
        replyErr("Unknown command: " + String(cmd));
    }

    function start(cb) {
        var done = cb || function () { };
        if (cfgErr) {
            done(new Error(cfgErr));
            return;
        }
        if (server) {
            done(null);
            return;
        }

        wsHandler = wsLib.createWebSocketHandler({
            maxClients: cfg.max_ws_clients || 2,
            heartbeatMs: typeof cfg.heartbeat_ms === "number" ? cfg.heartbeat_ms : 25000,
            onConnection: function (client) {
                var snap = buildStatePayload();
                snap.type = "state_snapshot";
                client.sendJson(snap);
            },
            onMessage: handleRpcMessage,
            onError: onError
        });

        server = http.createServer(function (req, res) {
            var remoteIp = req.socket ? req.socket.remoteAddress : "";
            var reqUrl = req.url || "/";
            var pathOnly = reqUrl.split("?")[0];

            if (isLoopbackIp(remoteIp)) {
                if (pathOnly === "/local-status" && req.method === "GET") {
                    var st = buildStatePayload();
                    sendJson(res, 200, {
                        ok: true,
                        v: 1,
                        version: agentVersion,
                        port: listeningPort,
                        node: process.version,
                        uptime_s: Math.floor((Date.now() - startedAt) / 1000),
                        allowed_ips: cfg.allowed_ips,
                        token_preview: maskToken(cfg.token),
                        paired: isPairedConfig(cfg),
                        pairing: getPairingPublicStatus(),
                        ws_clients: wsHandler ? wsHandler.getClientCount() : 0,
                        running_app_count: st.running_apps.length,
                        foreground_app: st.foreground_app,
                        power: st.power,
                        capabilities: watcher.probeCapabilities()
                    });
                    return;
                }
                if (pathOnly === "/local-pair/start" && req.method === "POST") {
                    var startedPair = startPairing();
                    sendJson(res, 200, {
                        ok: true,
                        code: startedPair.code,
                        expires_in_s: startedPair.expires_in_s
                    });
                    return;
                }
                if (pathOnly === "/local-pair/cancel" && req.method === "POST") {
                    clearPairing();
                    sendJson(res, 200, { ok: true });
                    return;
                }
                if (pathOnly === "/local-pair/unpair" && req.method === "POST") {
                    resetPairing();
                    sendJson(res, 200, { ok: true, paired: false });
                    return;
                }
                if (pathOnly === "/local-display" && req.method === "GET") {
                    sendJson(res, 200, { ok: true, display: getDisplayPublicState() });
                    return;
                }
                if (pathOnly === "/local-display/dismiss" && req.method === "POST") {
                    var dismissed = clearDisplay("dismissed");
                    sendJson(res, 200, { ok: true, display: dismissed });
                    return;
                }
            }

            if (pathOnly === "/pair" && req.method === "POST") {
                var pairStatus = getPairingPublicStatus();
                if (!pairStatus.active) {
                    if (!isIpAllowed(remoteIp, cfg.allowed_ips)) {
                        if (req.socket) {
                            req.socket.destroy();
                        }
                        return;
                    }
                    sendJson(res, 403, { ok: false, error: "pairing_not_active" });
                    return;
                }
                readJsonBody(req, 512, function (bodyErr, body) {
                    if (bodyErr) {
                        var errStatus = bodyErr.message === "too_large" ? 413 : 400;
                        sendJson(res, errStatus, { ok: false, error: bodyErr.message });
                        return;
                    }
                    var submitted = body && typeof body.code !== "undefined"
                        ? String(body.code).replace(/\s+/g, "")
                        : "";
                    if (!constantTimeEqual(submitted, pairingState.code)) {
                        pairingState.attempts += 1;
                        if (pairingState.attempts >= PAIR_MAX_ATTEMPTS) {
                            clearPairing();
                        }
                        sendJson(res, 403, { ok: false, error: "invalid_pairing_code" });
                        return;
                    }
                    var clientIp = normalizeIp(remoteIp);
                    if (!clientIp) {
                        sendJson(res, 400, { ok: false, error: "invalid_remote_ip" });
                        return;
                    }
                    var newToken = generateTokenHex();
                    var newAllowed = isLoopbackIp(clientIp) ? ["127.0.0.1"] : [clientIp, "127.0.0.1"];
                    cfg.token = newToken;
                    cfg.allowed_ips = newAllowed;
                    cfg.source = "tv_ui";
                    cfg.paired = true;
                    persistConfig(dataPaths, cfg);
                    clearPairing();
                    if (wsHandler) {
                        wsHandler.closeAll();
                    }
                    sendJson(res, 200, {
                        ok: true,
                        token: newToken,
                        allowed_ip: clientIp,
                        port: listeningPort
                    });
                });
                return;
            }

            if (!isIpAllowed(remoteIp, cfg.allowed_ips)) {
                if (req.socket) {
                    req.socket.destroy();
                }
                return;
            }

            if (!constantTimeEqual(extractBearerToken(req), cfg.token)) {
                sendJson(res, 401, { ok: false, error: "Unauthorized" });
                return;
            }

            var bodyBytes = 0;
            req.on("data", function (chunk) {
                bodyBytes += chunk.length;
                if (bodyBytes > MAX_HTTP_BODY_BYTES) {
                    sendJson(res, 413, { ok: false, error: "Payload too large" });
                    req.socket.destroy();
                }
            });

            if (pathOnly === "/unpair" && req.method === "POST") {
                resetPairing();
                sendJson(res, 200, { ok: true, paired: false });
                return;
            }

            if (req.method !== "GET") {
                sendJson(res, 405, { ok: false, error: "Method not allowed" });
                return;
            }

            if (pathOnly === "/health") {
                sendJson(res, 200, buildHealthPayload());
                return;
            }
            if (pathOnly === "/state") {
                sendJson(res, 200, buildStatePayload());
                return;
            }
            sendJson(res, 404, { ok: false, error: "Not found" });
        });

        server.on("upgrade", function (req, socket, head) {
            var remoteIp = socket ? socket.remoteAddress : "";
            var reqUrl = req.url || "/";
            var pathOnly = reqUrl.split("?")[0];

            if (!isIpAllowed(remoteIp, cfg.allowed_ips)) {
                socket.destroy();
                return;
            }
            if (!constantTimeEqual(extractBearerToken(req), cfg.token)) {
                socket.write("HTTP/1.1 401 Unauthorized\r\nConnection: close\r\n\r\n");
                socket.destroy();
                return;
            }
            if (pathOnly !== "/ws") {
                socket.write("HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n");
                socket.destroy();
                return;
            }
            wsHandler.handleUpgrade(req, socket, head);
        });

        server.on("error", function (err) {
            onError(err, "http-server");
        });

        server.listen(listeningPort, bindHost, function () {
            var addr = server.address();
            if (addr && typeof addr.port === "number") {
                listeningPort = addr.port;
            }
            watcher.start();
            done(null);
        });
    }

    function stop(cb) {
        clearPairing();
        clearDisplayTimer();
        if (watcher) {
            watcher.stop();
        }
        if (wsHandler) {
            wsHandler.closeAll();
            wsHandler = null;
        }
        if (server) {
            var srv = server;
            server = null;
            srv.close(function () {
                if (cb) cb();
            });
        } else if (cb) {
            cb();
        }
    }

    return {
        start: start,
        stop: stop,
        getPort: function () { return listeningPort; },
        getStatus: buildHealthPayload
    };
}

module.exports = {
    createAgent: createAgent,
    loadConfig: loadConfig,
    isIpAllowed: isIpAllowed,
    constantTimeEqual: constantTimeEqual,
    normalizeIp: normalizeIp
};
