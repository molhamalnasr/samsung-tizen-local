"use strict";

var fs = require("fs");
var http = require("http");
var url = require("url");

var PLAYBACK_DECODER_LINES = ["sdp_dv", "sdp_ovde", "sdp_dvde", "imvq-mfc-dec", "sdp_mfc"];
var PLAYBACK_DISPLAY_LINE = "sdp_dp_sysi";
var PLAYBACK_SECOND_DECODER = "sdp_mfc";
var BUILTIN_STORE_ALIASES = {
    "com.samsung.tv.cobalt-yt": "111299001912",
    "9Ur5IzDKqV.TizenYouTube": "111299001912",
    "evKhCgZelL.AmazonIgnitionLauncher2": "3201512006785"
};
var PLAYBACK_POLL_MS = 500;
var PLAYBACK_THRESHOLDS = {
    dvPlaying: 38,
    dvPaused: 14,
    ovdePlaying: 10,
    sysiPaused: 20,
    mfcPlaying: 10
};

function escapeRegExp(str) {
    return String(str).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function splitWords(line) {
    var trimmed = String(line || "").replace(/^\s+|\s+$/g, "");
    if (!trimmed) {
        return [];
    }
    return trimmed.split(/\s+/);
}

function countCpuColumns(headerLine) {
    var words = splitWords(headerLine);
    var count = 0;
    var i;
    for (i = 0; i < words.length; i += 1) {
        if (words[i].indexOf("CPU") === 0) {
            count += 1;
        }
    }
    return count;
}

function countInterruptLine(lines, name) {
    if (!lines || !lines.length || !name) {
        return -1;
    }
    var cpus = countCpuColumns(lines[0]);
    if (cpus <= 0) {
        return -1;
    }
    var matcher = new RegExp(escapeRegExp(name) + "(?![A-Za-z])");
    var total = -1;
    var i;
    var j;
    for (i = 1; i < lines.length; i += 1) {
        var row = lines[i];
        if (!matcher.test(row)) {
            continue;
        }
        var words = splitWords(row);
        var rowSum = 0;
        for (j = 1; j <= cpus && j < words.length; j += 1) {
            var n = parseInt(words[j], 10);
            if (!isNaN(n)) {
                rowSum += n;
            }
        }
        total = (total < 0 ? 0 : total) + rowSum;
    }
    return total;
}

function detectDecoderLine(lines) {
    var i;
    for (i = 0; i < PLAYBACK_DECODER_LINES.length; i += 1) {
        if (countInterruptLine(lines, PLAYBACK_DECODER_LINES[i]) >= 0) {
            return PLAYBACK_DECODER_LINES[i];
        }
    }
    return "";
}

function classifyPlayback(line, rate, displayRate) {
    if (line === "sdp_dv") {
        if (rate >= PLAYBACK_THRESHOLDS.dvPlaying) {
            return "playing";
        }
        if (rate >= PLAYBACK_THRESHOLDS.dvPaused) {
            return "paused";
        }
        return "none";
    }
    if (line === "imvq-mfc-dec") {
        return rate >= PLAYBACK_THRESHOLDS.mfcPlaying ? "playing" : "paused";
    }
    if (rate >= PLAYBACK_THRESHOLDS.ovdePlaying) {
        return "playing";
    }
    if (displayRate >= PLAYBACK_THRESHOLDS.sysiPaused) {
        return "paused";
    }
    return "none";
}

function summarizeInterruptLines(lines) {
    if (!lines || lines.length < 2) {
        return [];
    }
    var cpus = countCpuColumns(lines[0]);
    if (cpus <= 0) {
        return [];
    }
    var entries = [];
    var i;
    var j;
    for (i = 1; i < lines.length; i += 1) {
        var words = splitWords(lines[i]);
        if (words.length <= cpus + 1) {
            continue;
        }
        var sum = 0;
        for (j = 1; j <= cpus; j += 1) {
            var n = parseInt(words[j], 10);
            if (!isNaN(n)) {
                sum += n;
            }
        }
        if (sum <= 0) {
            continue;
        }
        var label = words.slice(cpus + 1).join(" ");
        entries.push({ irq: words[0].replace(/:$/, ""), name: label, total: sum });
    }
    return entries;
}

var IGNORED_APP_PREFIXES = [
    "org.tizen.",
    "com.samsung.tv.sdk",
    "com.samsung.tv.csfs",
    "com.samsung.tv.ipcontrol-",
    "com.samsung.tv.pdss-client",
    "com.samsung.tv.billing-helper",
    "com.samsung.tv.csa",
    "com.samsung.tv.bixbycapsuleviewer",
    "com.samsung.tv.ifw-thing",
    "com.samsung.tv.waapp-contents-provider",
    "com.samsung.tv.preview-updater",
    "com.samsung.tv.farfieldvoice",
    "com.samsung.tv.aoc-enabler",
    "stlAgent01."
];

var IGNORED_APP_IDS = [
    "ise-default-tv",
    "empADAgent",
    "ContentServiceManager",
    "rcr-device",
    "comss"
];

var IGNORED_APP_SUFFIXES = [
    ".agentservice",
    ".samsungtizenlocalagent",
    ".sdbservice",
    ".standaloneservice",
    ".installerservice",
    ".cwservice",
    ".tilesservice"
];

var ALLOWED_SYSTEM_APP_IDS = {
    "org.tizen.browser": true
};

function endsWithIgnoreCase(str, suffix) {
    var lowerStr = str.toLowerCase();
    return lowerStr.length >= suffix.length && lowerStr.lastIndexOf(suffix) === lowerStr.length - suffix.length;
}

function isIgnoredAppId(appId) {
    var i;
    if (!appId) {
        return true;
    }
    if (ALLOWED_SYSTEM_APP_IDS[appId]) {
        return false;
    }
    for (i = 0; i < IGNORED_APP_IDS.length; i += 1) {
        if (appId === IGNORED_APP_IDS[i]) {
            return true;
        }
    }
    for (i = 0; i < IGNORED_APP_PREFIXES.length; i += 1) {
        if (appId.indexOf(IGNORED_APP_PREFIXES[i]) === 0) {
            return true;
        }
    }
    for (i = 0; i < IGNORED_APP_SUFFIXES.length; i += 1) {
        if (endsWithIgnoreCase(appId, IGNORED_APP_SUFFIXES[i])) {
            return true;
        }
    }
    return false;
}

function httpGetJson(baseUrl, reqPath, timeoutMs, cb) {
    var parsed = url.parse(baseUrl);
    var opts = {
        hostname: parsed.hostname || "127.0.0.1",
        port: parsed.port ? parseInt(parsed.port, 10) : 8001,
        path: reqPath,
        method: "GET"
    };
    var done = false;
    function finish(err, data) {
        if (done) return;
        done = true;
        cb(err, data);
    }

    var req = http.request(opts, function (res) {
        var chunks = [];
        res.on("data", function (c) { chunks.push(c); });
        res.on("end", function () {
            var body = Buffer.concat(chunks).toString("utf8");
            if (res.statusCode < 200 || res.statusCode >= 300) {
                finish(new Error("HTTP " + res.statusCode), null);
                return;
            }
            try {
                finish(null, JSON.parse(body));
            } catch (e) {
                finish(e, null);
            }
        });
    });
    req.setTimeout(timeoutMs || 1500, function () {
        req.abort();
        finish(new Error("Request timeout"), null);
    });
    req.on("error", function (err) {
        finish(err, null);
    });
    req.end();
}

function createWatcher(options) {
    var opts = options || {};
    var restBaseUrl = opts.restBaseUrl || "http://127.0.0.1:8001";
    var pollIntervalMs = opts.pollIntervalMs || 1000;
    var playbackPollMs = typeof opts.playbackPollMs === "number" ? opts.playbackPollMs : PLAYBACK_POLL_MS;
    var interruptsPath = opts.interruptsPath || "/proc/interrupts";
    var readInterruptsFn = typeof opts.readInterrupts === "function" ? opts.readInterrupts : null;
    var onEvent = opts.onEvent || function () {};
    var timer = null;
    var playbackTimer = null;
    var polling = false;
    var stopped = true;
    var playbackLine = "";
    var playbackBefore = null;
    var playbackLast = null;
    var playbackSeen = "";
    var storeAppsByName = {};
    var numericStoreApps = [];
    var currentPlayback = {
        state: "",
        line: "",
        rate: 0
    };
    var currentState = {
        power: "unknown",
        foreground_app: null,
        running_apps: [],
        tv_info: null,
        playback: {
            state: "",
            line: "",
            rate: 0
        },
        ts: Date.now()
    };

    function readInterruptLines() {
        var raw = null;
        try {
            if (readInterruptsFn) {
                raw = readInterruptsFn();
            } else if (fs.existsSync(interruptsPath)) {
                raw = fs.readFileSync(interruptsPath, "utf8");
            }
        } catch (e) {
            return null;
        }
        if (!raw || typeof raw !== "string") {
            return null;
        }
        return raw.split(/\r?\n/);
    }

    function samplePlayback(lines, line, atMs) {
        var decoder = countInterruptLine(lines, line);
        if (line === "sdp_ovde" || line === "sdp_dvde") {
            var extra = countInterruptLine(lines, PLAYBACK_SECOND_DECODER);
            if (extra > 0) {
                decoder += extra;
            }
        }
        var display = countInterruptLine(lines, PLAYBACK_DISPLAY_LINE);
        return {
            decoder: decoder < 0 ? 0 : decoder,
            display: display < 0 ? 0 : display,
            at: atMs
        };
    }

    function setStoreApps(appsList) {
        var nextMap = {};
        var nextNumeric = [];
        var seenNumeric = {};
        var i;
        if (Array.isArray(appsList)) {
            for (i = 0; i < appsList.length; i += 1) {
                var entry = appsList[i];
                if (!entry || typeof entry !== "object") {
                    continue;
                }
                var aid = entry.appId || entry.id || "";
                var nm = entry.name || "";
                if (aid && nm) {
                    var aidStr = String(aid);
                    var nmStr = String(nm);
                    nextMap[nmStr.toLowerCase()] = aidStr;
                    if (/^\d{8,}$/.test(aidStr) && !seenNumeric[aidStr]) {
                        seenNumeric[aidStr] = true;
                        nextNumeric.push({ id: aidStr, name: nmStr });
                    }
                }
            }
        }
        storeAppsByName = nextMap;
        numericStoreApps = nextNumeric;
        return Object.keys(storeAppsByName).length;
    }

    function resolveStoreId(item) {
        if (!item) {
            return "";
        }
        if (BUILTIN_STORE_ALIASES[item.id]) {
            return BUILTIN_STORE_ALIASES[item.id];
        }
        var lowerName = item.name ? String(item.name).toLowerCase() : "";
        if (lowerName && storeAppsByName[lowerName]) {
            return storeAppsByName[lowerName];
        }
        return "";
    }

    function setPlaybackState(nextState, line, rate) {
        var changed = currentPlayback.state !== nextState || currentPlayback.line !== line;
        currentPlayback = {
            state: nextState,
            line: line,
            rate: rate
        };
        currentState.playback = {
            state: nextState,
            line: line,
            rate: rate
        };
        if (changed) {
            onEvent({
                v: 1,
                type: "playback_changed",
                playback: {
                    state: nextState,
                    line: line,
                    rate: rate
                },
                ts: Date.now()
            });
        }
    }

    function tickPlayback() {
        if (stopped) {
            return;
        }
        if (currentState.power !== "on") {
            playbackBefore = null;
            playbackLast = null;
            playbackSeen = "";
            if (currentPlayback.state !== "") {
                setPlaybackState("", playbackLine, 0);
            }
            return;
        }
        var lines = readInterruptLines();
        if (!lines) {
            return;
        }
        if (!playbackLine) {
            playbackLine = detectDecoderLine(lines);
            if (!playbackLine) {
                return;
            }
        }
        var now = samplePlayback(lines, playbackLine, Date.now());
        if (!playbackBefore) {
            playbackBefore = now;
            playbackLast = now;
            return;
        }
        var span = now.at - playbackBefore.at;
        if (span > 0 && playbackLast && playbackLast.at > playbackBefore.at) {
            var rate = Math.floor(((now.decoder - playbackBefore.decoder) * 1000) / span);
            var displayRate = Math.floor(((now.display - playbackBefore.display) * 1000) / span);
            if (rate < 0) rate = 0;
            if (displayRate < 0) displayRate = 0;
            var candidate = classifyPlayback(playbackLine, rate, displayRate);
            if (candidate === playbackSeen) {
                setPlaybackState(candidate, playbackLine, rate);
            } else {
                currentPlayback.rate = rate;
                currentState.playback.rate = rate;
            }
            playbackSeen = candidate;
        }
        playbackBefore = playbackLast;
        playbackLast = now;
    }

    function startPlaybackMonitor() {
        if (playbackTimer || playbackPollMs <= 0) {
            return;
        }
        var lines = readInterruptLines();
        if (lines) {
            playbackLine = detectDecoderLine(lines);
            if (playbackLine) {
                currentPlayback.line = playbackLine;
                currentState.playback.line = playbackLine;
            }
        }
        if (!playbackLine && !readInterruptsFn) {
            return;
        }
        playbackTimer = setInterval(tickPlayback, playbackPollMs);
        if (playbackTimer.unref) {
            playbackTimer.unref();
        }
    }

    function stopPlaybackMonitor() {
        if (playbackTimer) {
            clearInterval(playbackTimer);
            playbackTimer = null;
        }
        playbackBefore = null;
        playbackLast = null;
        playbackSeen = "";
    }

    function probeInterrupts() {
        var lines = readInterruptLines();
        if (!lines) {
            return {
                available: false,
                line: "",
                playback: currentPlayback,
                entries: []
            };
        }
        var detected = playbackLine || detectDecoderLine(lines);
        return {
            available: true,
            line: detected,
            playback: currentPlayback,
            entries: summarizeInterruptLines(lines)
        };
    }

    function getTizen() {
        return opts.tizenApi || (typeof global.tizen !== "undefined" ? global.tizen : null);
    }

    function probeCapabilities() {
        var t = getTizen();
        var w = typeof global.webapis !== "undefined" ? global.webapis : null;
        var caps = {
            tizen_version: null,
            model: null,
            has_tizen: Boolean(t),
            has_application: Boolean(t && t.application),
            has_systeminfo: Boolean(t && t.systeminfo),
            has_power: Boolean(t && t.power),
            has_tvaudiocontrol: Boolean(t && t.tvaudiocontrol),
            has_tvwindow: Boolean(t && t.tvwindow),
            has_webapis: typeof global.webapis !== "undefined",
            tizen_keys: [],
            webapis_keys: []
        };
        if (t) {
            try {
                caps.tizen_keys = Object.keys(t);
            } catch (ek) {}
        }
        if (w) {
            try {
                caps.webapis_keys = Object.keys(w);
            } catch (ew) {}
        }
        if (t && t.systeminfo && typeof t.systeminfo.getCapability === "function") {
            try {
                caps.tizen_version = t.systeminfo.getCapability("http://tizen.org/feature/platform.version");
            } catch (e) {}
            try {
                caps.model = t.systeminfo.getCapability("http://tizen.org/system/model_name");
            } catch (e2) {}
        }
        return caps;
    }

    function readAppInfo(t, appId) {
        var info = { id: appId, package_id: "", name: appId, show: true };
        if (t && t.application && typeof t.application.getAppInfo === "function") {
            try {
                var raw = t.application.getAppInfo(appId);
                if (raw) {
                    info.package_id = raw.packageId || "";
                    info.name = raw.name || appId;
                    info.show = typeof raw.show === "boolean" ? raw.show : true;
                }
            } catch (e) {}
        }
        return info;
    }

    function checkAppsVisibility(apps, idx, cb) {
        if (idx >= apps.length) {
            cb(apps);
            return;
        }
        var item = apps[idx];
        var storeId = resolveStoreId(item);
        var primaryId = storeId || item.id;
        httpGetJson(restBaseUrl, "/api/v2/applications/" + encodeURIComponent(primaryId), 800, function (err, data) {
            if (!err && data && typeof data.visible === "boolean") {
                item.visible = data.visible;
                item.running = typeof data.running === "boolean" ? data.running : true;
                if (storeId) {
                    item.store_id = storeId;
                    if (data.name) {
                        item.name = String(data.name);
                    }
                }
                checkAppsVisibility(apps, idx + 1, cb);
                return;
            }
            if (storeId && primaryId !== item.id) {
                httpGetJson(restBaseUrl, "/api/v2/applications/" + encodeURIComponent(item.id), 800, function (err2, data2) {
                    if (!err2 && data2 && typeof data2.visible === "boolean") {
                        item.visible = data2.visible;
                        item.running = typeof data2.running === "boolean" ? data2.running : true;
                    } else {
                        item.visible = null;
                        item.running = true;
                    }
                    checkAppsVisibility(apps, idx + 1, cb);
                });
                return;
            }
            item.visible = null;
            item.running = true;
            checkAppsVisibility(apps, idx + 1, cb);
        });
    }

    function getRunningApps(cb) {
        var t = getTizen();
        if (!t || !t.application || typeof t.application.getAppsContext !== "function") {
            cb([]);
            return;
        }
        try {
            t.application.getAppsContext(function (contexts) {
                var list = [];
                var seen = {};
                var i;
                for (i = 0; i < (contexts || []).length; i += 1) {
                    var ctx = contexts[i];
                    var appId = ctx && ctx.appId ? String(ctx.appId) : "";
                    if (!appId || isIgnoredAppId(appId) || seen[appId]) {
                        continue;
                    }
                    seen[appId] = true;
                    var info = readAppInfo(t, appId);
                    if (info.show === false) {
                        continue;
                    }
                    info.context_id = ctx.id ? String(ctx.id) : "";
                    list.push(info);
                }
                checkAppsVisibility(list, 0, cb);
            }, function () {
                cb([]);
            });
        } catch (e) {
            cb([]);
        }
    }

    function pickForegroundApp(runningApps, power) {
        var i;
        if (power !== "on") {
            return null;
        }
        for (i = 0; i < runningApps.length; i += 1) {
            if (runningApps[i].visible === true) {
                return {
                    id: runningApps[i].store_id || runningApps[i].id,
                    package_id: runningApps[i].package_id,
                    name: runningApps[i].name
                };
            }
        }
        return null;
    }

    function sameApp(a, b) {
        if (!a && !b) return true;
        if (!a || !b) return false;
        return a.id === b.id && a.name === b.name;
    }

    function sameRunningList(a, b) {
        if (a.length !== b.length) return false;
        var i;
        for (i = 0; i < a.length; i += 1) {
            if (a[i].id !== b[i].id || a[i].visible !== b[i].visible) {
                return false;
            }
        }
        return true;
    }

    function checkNumericStoreFallback(runningApps, idx, cb) {
        if (idx >= numericStoreApps.length) {
            cb(null);
            return;
        }
        var candidate = numericStoreApps[idx];
        var i;
        for (i = 0; i < runningApps.length; i += 1) {
            if (runningApps[i].store_id === candidate.id || runningApps[i].id === candidate.id) {
                checkNumericStoreFallback(runningApps, idx + 1, cb);
                return;
            }
        }
        httpGetJson(restBaseUrl, "/api/v2/applications/" + encodeURIComponent(candidate.id), 500, function (err, data) {
            if (!err && data && data.visible === true) {
                cb({
                    id: candidate.id,
                    package_id: "",
                    name: data.name ? String(data.name) : candidate.name
                });
                return;
            }
            checkNumericStoreFallback(runningApps, idx + 1, cb);
        });
    }

    function pollOnce(doneCb) {
        httpGetJson(restBaseUrl, "/api/v2/", 1500, function (restErr, restData) {
            var dev = (!restErr && restData && restData.device) ? restData.device : null;
            var power = "unknown";
            var tvInfo = currentState.tv_info;

            if (dev) {
                power = dev.PowerState ? String(dev.PowerState).toLowerCase() : "on";
                tvInfo = {
                    name: dev.name || "",
                    model: dev.model || "",
                    model_name: dev.modelName || "",
                    os: dev.OS || "Tizen",
                    power_state: power
                };
            } else if (restErr) {
                power = "unreachable";
            }

            getRunningApps(function (runningApps) {
                function finishPoll(fg) {
                    var prev = currentState;
                    var now = Date.now();
                    var powerChanged = prev.power !== power;
                    var appChanged = !sameApp(prev.foreground_app, fg) || !sameRunningList(prev.running_apps, runningApps);

                    currentState = {
                        power: power,
                        foreground_app: fg,
                        running_apps: runningApps,
                        tv_info: tvInfo,
                        playback: power === "on"
                            ? {
                                state: currentPlayback.state,
                                line: currentPlayback.line,
                                rate: currentPlayback.rate
                            }
                            : {
                                state: "",
                                line: playbackLine,
                                rate: 0
                            },
                        ts: now
                    };
                    if (power !== "on" && currentPlayback.state !== "") {
                        currentPlayback = { state: "", line: playbackLine, rate: 0 };
                        playbackBefore = null;
                        playbackLast = null;
                        playbackSeen = "";
                    }

                    if (powerChanged) {
                        onEvent({
                            v: 1,
                            type: "power_changed",
                            power: power,
                            previous_power: prev.power,
                            ts: now
                        });
                    }
                    if (appChanged) {
                        onEvent({
                            v: 1,
                            type: "app_changed",
                            foreground_app: fg,
                            previous_app: prev.foreground_app,
                            running_apps: runningApps,
                            ts: now
                        });
                    }
                    if (doneCb) {
                        doneCb(currentState);
                    }
                }

                var directFg = pickForegroundApp(runningApps, power);
                if (directFg || power !== "on" || !numericStoreApps.length) {
                    finishPoll(directFg);
                    return;
                }
                checkNumericStoreFallback(runningApps, 0, function (storeFg) {
                    finishPoll(storeFg);
                });
            });
        });
    }

    function scheduleNext() {
        if (stopped) {
            return;
        }
        timer = setTimeout(function () {
            if (stopped || polling) {
                scheduleNext();
                return;
            }
            polling = true;
            pollOnce(function () {
                polling = false;
                scheduleNext();
            });
        }, pollIntervalMs);
        if (timer.unref) {
            timer.unref();
        }
    }

    function start() {
        if (!stopped) {
            return;
        }
        stopped = false;
        polling = true;
        pollOnce(function () {
            polling = false;
            scheduleNext();
        });
        startPlaybackMonitor();
    }

    function stop() {
        stopped = true;
        if (timer) {
            clearTimeout(timer);
            timer = null;
        }
        stopPlaybackMonitor();
    }

    function listInstalledApps(cb) {
        var t = getTizen();
        if (!t || !t.application || typeof t.application.getAppsInfo !== "function") {
            cb(new Error("tizen.application.getAppsInfo unavailable"), null);
            return;
        }
        try {
            t.application.getAppsInfo(function (apps) {
                var result = [];
                var i;
                for (i = 0; i < (apps || []).length; i += 1) {
                    var a = apps[i];
                    if (!a || !a.id || isIgnoredAppId(a.id)) {
                        continue;
                    }
                    result.push({
                        id: String(a.id),
                        package_id: a.packageId ? String(a.packageId) : "",
                        name: a.name ? String(a.name) : String(a.id),
                        show: typeof a.show === "boolean" ? a.show : true
                    });
                }
                cb(null, result);
            }, function (err) {
                cb(new Error(err && err.message ? err.message : "getAppsInfo failed"), null);
            });
        } catch (e) {
            cb(e, null);
        }
    }

    function buildAppControlData(t, rawItems) {
        var out = [];
        var i;
        var j;
        if (!rawItems || !rawItems.length || typeof t.ApplicationControlData !== "function") {
            return null;
        }
        for (i = 0; i < rawItems.length; i += 1) {
            var item = rawItems[i];
            if (!item || typeof item.key !== "string" || !item.key) {
                continue;
            }
            var vals = [];
            if (Array.isArray(item.value)) {
                for (j = 0; j < item.value.length; j += 1) {
                    vals.push(String(item.value[j]));
                }
            } else if (typeof item.value !== "undefined" && item.value !== null) {
                vals.push(String(item.value));
            }
            out.push(new t.ApplicationControlData(item.key, vals));
        }
        return out.length ? out : null;
    }

    function launchApp(appId, launchOptsOrCb, maybeCb) {
        var launchOpts = {};
        var cb = maybeCb;
        if (typeof launchOptsOrCb === "function") {
            cb = launchOptsOrCb;
        } else if (launchOptsOrCb && typeof launchOptsOrCb === "object") {
            launchOpts = launchOptsOrCb;
        }
        var t = getTizen();
        if (!appId || typeof appId !== "string") {
            cb(new Error("app_id is required"), null);
            return;
        }
        if (!t || !t.application) {
            cb(new Error("tizen.application unavailable"), null);
            return;
        }
        var hasExtra = Boolean(launchOpts.uri || (launchOpts.app_control_data && launchOpts.app_control_data.length));
        var operation = typeof launchOpts.operation === "string" && launchOpts.operation
            ? launchOpts.operation
            : (hasExtra
                ? "http://tizen.org/appcontrol/operation/view"
                : "http://tizen.org/appcontrol/operation/default");
        var uri = typeof launchOpts.uri === "string" && launchOpts.uri ? launchOpts.uri : null;
        var dataItems = buildAppControlData(t, launchOpts.app_control_data);

        if (typeof t.application.launchAppControl === "function" && typeof t.ApplicationControl === "function") {
            try {
                var appControl = hasExtra
                    ? new t.ApplicationControl(operation, uri, null, null, dataItems)
                    : new t.ApplicationControl(operation);
                t.application.launchAppControl(
                    appControl,
                    appId,
                    function () { cb(null, { launched: appId, method: "launchAppControl" }); },
                    function (err) {
                        if (!hasExtra && typeof t.application.launch === "function") {
                            t.application.launch(
                                appId,
                                function () { cb(null, { launched: appId, method: "launch" }); },
                                function (err2) { cb(new Error(err2 && err2.message ? err2.message : "launch failed"), null); }
                            );
                        } else {
                            cb(new Error(err && err.message ? err.message : "launchAppControl failed"), null);
                        }
                    }
                );
                return;
            } catch (e) {}
        }
        if (!hasExtra && typeof t.application.launch === "function") {
            try {
                t.application.launch(
                    appId,
                    function () { cb(null, { launched: appId, method: "launch" }); },
                    function (err3) { cb(new Error(err3 && err3.message ? err3.message : "launch failed"), null); }
                );
                return;
            } catch (e2) {
                cb(e2, null);
                return;
            }
        }
        cb(new Error("No launch API available"), null);
    }

    function killApp(appId, cb) {
        var t = getTizen();
        if (!appId || typeof appId !== "string") {
            cb(new Error("app_id is required"), null);
            return;
        }
        if (!t || !t.application || typeof t.application.getAppsContext !== "function" || typeof t.application.kill !== "function") {
            cb(new Error("tizen.application.kill unavailable"), null);
            return;
        }
        try {
            t.application.getAppsContext(function (contexts) {
                var killed = 0;
                var i;
                for (i = 0; i < (contexts || []).length; i += 1) {
                    if (contexts[i] && contexts[i].appId === appId) {
                        try {
                            t.application.kill(contexts[i].id);
                            killed += 1;
                        } catch (e) {}
                    }
                }
                cb(null, { app_id: appId, killed_contexts: killed });
            }, function (err) {
                cb(new Error(err && err.message ? err.message : "getAppsContext failed"), null);
            });
        } catch (e) {
            cb(e, null);
        }
    }

    return {
        start: start,
        stop: stop,
        pollOnce: pollOnce,
        tickPlayback: tickPlayback,
        getState: function () { return currentState; },
        probeCapabilities: probeCapabilities,
        probeInterrupts: probeInterrupts,
        setStoreApps: setStoreApps,
        listInstalledApps: listInstalledApps,
        launchApp: launchApp,
        killApp: killApp
    };
}

module.exports = {
    createWatcher: createWatcher,
    isIgnoredAppId: isIgnoredAppId,
    countInterruptLine: countInterruptLine,
    detectDecoderLine: detectDecoderLine,
    classifyPlayback: classifyPlayback
};
