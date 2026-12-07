"use strict";

var http = require("http");
var url = require("url");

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

function endsWithIgnoreCase(str, suffix) {
    var lowerStr = str.toLowerCase();
    return lowerStr.length >= suffix.length && lowerStr.lastIndexOf(suffix) === lowerStr.length - suffix.length;
}

function isIgnoredAppId(appId) {
    var i;
    if (!appId) {
        return true;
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
    var onEvent = opts.onEvent || function () {};
    var timer = null;
    var polling = false;
    var stopped = true;
    var currentState = {
        power: "unknown",
        foreground_app: null,
        running_apps: [],
        tv_info: null,
        ts: Date.now()
    };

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
        httpGetJson(restBaseUrl, "/api/v2/applications/" + encodeURIComponent(item.id), 500, function (err, data) {
            if (!err && data && typeof data.visible === "boolean") {
                item.visible = data.visible;
                item.running = typeof data.running === "boolean" ? data.running : true;
            } else {
                item.visible = null;
                item.running = true;
            }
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
                    id: runningApps[i].id,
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
                var fg = pickForegroundApp(runningApps, power);
                var prev = currentState;
                var now = Date.now();
                var powerChanged = prev.power !== power;
                var appChanged = !sameApp(prev.foreground_app, fg) || !sameRunningList(prev.running_apps, runningApps);

                currentState = {
                    power: power,
                    foreground_app: fg,
                    running_apps: runningApps,
                    tv_info: tvInfo,
                    ts: now
                };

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
    }

    function stop() {
        stopped = true;
        if (timer) {
            clearTimeout(timer);
            timer = null;
        }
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

    function launchApp(appId, cb) {
        var t = getTizen();
        if (!appId || typeof appId !== "string") {
            cb(new Error("app_id is required"), null);
            return;
        }
        if (!t || !t.application) {
            cb(new Error("tizen.application unavailable"), null);
            return;
        }
        if (typeof t.application.launchAppControl === "function" && typeof t.ApplicationControl === "function") {
            try {
                t.application.launchAppControl(
                    new t.ApplicationControl("http://tizen.org/appcontrol/operation/default"),
                    appId,
                    function () { cb(null, { launched: appId, method: "launchAppControl" }); },
                    function (err) {
                        if (typeof t.application.launch === "function") {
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
        if (typeof t.application.launch === "function") {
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
        getState: function () { return currentState; },
        probeCapabilities: probeCapabilities,
        listInstalledApps: listInstalledApps,
        launchApp: launchApp,
        killApp: killApp
    };
}

module.exports = {
    createWatcher: createWatcher,
    isIgnoredAppId: isIgnoredAppId
};
