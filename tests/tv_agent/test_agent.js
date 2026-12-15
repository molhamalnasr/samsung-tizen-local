"use strict";

var assert = require("assert");
var crypto = require("crypto");
var fs = require("fs");
var http = require("http");
var path = require("path");

var SERVICE_DIR = path.join(__dirname, "..", "..", "tv-agent", "service");
var agentLib = require(path.join(SERVICE_DIR, "agent.js"));
var wsLib = require(path.join(SERVICE_DIR, "ws.js"));

function checkEs5StaticGuard() {
    var files = fs.readdirSync(SERVICE_DIR).filter(function (f) {
        return f.slice(-3) === ".js";
    });
    assert(files.length >= 4, "Expected at least 4 JS files in service/");
    var checks = [
        { re: /\b(?:const|let)\s+/, label: "const/let" },
        { re: /=>/, label: "arrow function" },
        { re: /`/, label: "template literal" },
        { re: /\basync\s+function\b|\bawait\s+/, label: "async/await" },
        { re: /\btimingSafeEqual\b/, label: "crypto.timingSafeEqual" },
        { re: /Object\.(?:values|entries)\b/, label: "Object.values/entries" }
    ];
    files.forEach(function (file) {
        var content = fs.readFileSync(path.join(SERVICE_DIR, file), "utf8");
        var lines = content.split("\n");
        lines.forEach(function (line, idx) {
            if (line.trim().indexOf("//") === 0) return;
            checks.forEach(function (c) {
                assert(!c.re.test(line), file + ":" + (idx + 1) + " contains forbidden ES6+ " + c.label);
            });
            if (file !== "ws.js") {
                if (line.indexOf("Buffer.from(") !== -1) {
                    assert(line.indexOf("typeof Buffer.from") !== -1, file + ":" + (idx + 1) + " unguarded Buffer.from");
                }
                if (line.indexOf("Buffer.alloc(") !== -1) {
                    assert(line.indexOf("typeof Buffer.alloc") !== -1, file + ":" + (idx + 1) + " unguarded Buffer.alloc");
                }
            }
        });
    });
    console.log("PASS: ES5 static guard (" + files.join(", ") + ")");
}

function httpRequest(port, reqPath, headers, method, bodyObj) {
    return new Promise(function (resolve, reject) {
        var payload = typeof bodyObj !== "undefined" ? JSON.stringify(bodyObj) : null;
        var reqHeaders = Object.assign({}, headers || {});
        if (payload !== null && !reqHeaders["Content-Type"]) {
            reqHeaders["Content-Type"] = "application/json";
            reqHeaders["Content-Length"] = String(Buffer.byteLength(payload, "utf8"));
        }
        var req = http.request({
            hostname: "127.0.0.1",
            port: port,
            path: reqPath,
            method: method || "GET",
            headers: reqHeaders
        }, function (res) {
            var chunks = [];
            res.on("data", function (c) { chunks.push(c); });
            res.on("end", function () {
                resolve({
                    status: res.statusCode,
                    body: Buffer.concat(chunks).toString("utf8")
                });
            });
        });
        req.on("error", reject);
        if (payload !== null) {
            req.write(payload);
        }
        req.end();
    });
}

function encodeClientTextFrame(text) {
    var payload = Buffer.from(text, "utf8");
    var mask = crypto.randomBytes(4);
    var header;
    if (payload.length < 126) {
        header = Buffer.alloc(6);
        header[0] = 0x81;
        header[1] = 0x80 | payload.length;
        mask.copy(header, 2);
    } else {
        header = Buffer.alloc(8);
        header[0] = 0x81;
        header[1] = 0x80 | 126;
        header.writeUInt16BE(payload.length, 2);
        mask.copy(header, 4);
    }
    var masked = Buffer.alloc(payload.length);
    for (var i = 0; i < payload.length; i += 1) {
        masked[i] = payload[i] ^ mask[i % 4];
    }
    return Buffer.concat([header, masked]);
}

function connectWs(port, token) {
    return new Promise(function (resolve, reject) {
        var key = crypto.randomBytes(16).toString("base64");
        var headers = {};
        if (token) {
            headers.Authorization = "Bearer " + token;
        }
        headers.Connection = "Upgrade";
        headers.Upgrade = "websocket";
        headers["Sec-WebSocket-Version"] = "13";
        headers["Sec-WebSocket-Key"] = key;

        var req = http.request({
            hostname: "127.0.0.1",
            port: port,
            path: "/ws",
            headers: headers
        });
        req.on("upgrade", function (res, socket, head) {
            var buf = head && head.length ? head : Buffer.alloc(0);
            var messages = [];
            var waiters = [];

            function pump() {
                while (buf.length >= 2) {
                    var opcode = buf[0] & 0x0f;
                    var len = buf[1] & 0x7f;
                    var offset = 2;
                    if (len === 126) {
                        if (buf.length < 4) return;
                        len = buf.readUInt16BE(2);
                        offset = 4;
                    }
                    if (buf.length < offset + len) return;
                    var payload = buf.slice(offset, offset + len);
                    buf = buf.slice(offset + len);
                    if (opcode === 0x1) {
                        var parsed = JSON.parse(payload.toString("utf8"));
                        if (waiters.length > 0) {
                            waiters.shift()(parsed);
                        } else {
                            messages.push(parsed);
                        }
                    }
                }
            }

            socket.on("data", function (chunk) {
                buf = Buffer.concat([buf, chunk]);
                pump();
            });
            pump();

            resolve({
                socket: socket,
                nextMessage: function (timeoutMs) {
                    if (messages.length > 0) {
                        return Promise.resolve(messages.shift());
                    }
                    return new Promise(function (resMsg, rejMsg) {
                        var t = setTimeout(function () {
                            rejMsg(new Error("Timed out waiting for WS message"));
                        }, timeoutMs || 3000);
                        waiters.push(function (m) {
                            clearTimeout(t);
                            resMsg(m);
                        });
                    });
                },
                sendJson: function (obj) {
                    socket.write(encodeClientTextFrame(JSON.stringify(obj)));
                },
                close: function () {
                    socket.destroy();
                }
            });
        });
        req.on("response", function (res) {
            reject(new Error("WS rejected with HTTP " + res.statusCode));
        });
        req.on("error", reject);
        req.end();
    });
}

function runIntegrationTests() {
    var mockState = {
        powerState: "on",
        foregroundAppId: "11101200001", // Netflix
        running: [
            { id: "ctx-1", appId: "11101200001" },
            { id: "ctx-2", appId: "xvvl3S1TT1.TizenTubeStandalone" },
            { id: "ctx-3", appId: "xvvl3S1TT1.StandaloneService" },
            { id: "ctx-4", appId: "A2STVStore.sdbservice" }
        ],
        killedIds: [],
        launchedIds: []
    };

    var appMeta = {
        "11101200001": { id: "11101200001", packageId: "11101200001", name: "Netflix", show: true },
        "xvvl3S1TT1.TizenTubeStandalone": { id: "xvvl3S1TT1.TizenTubeStandalone", packageId: "xvvl3S1TT1", name: "TizenTube", show: true },
        "xvvl3S1TT1.StandaloneService": { id: "xvvl3S1TT1.StandaloneService", packageId: "xvvl3S1TT1", name: "StandaloneService", show: false },
        "A2STVStore.sdbservice": { id: "A2STVStore.sdbservice", packageId: "A2STVStore", name: "TV-Store service", show: true }
    };

    var mockTizen = {
        ApplicationControl: function (op) { this.operation = op; },
        systeminfo: {
            getCapability: function (uri) {
                if (uri.indexOf("platform.version") !== -1) return "5.0";
                if (uri.indexOf("model_name") !== -1) return "GQ55Q70RGTXZG";
                return "";
            }
        },
        power: {},
        application: {
            getAppsContext: function (ok) { ok(mockState.running.slice()); },
            getAppInfo: function (appId) { return appMeta[appId]; },
            getAppsInfo: function (ok) {
                ok([appMeta["11101200001"], appMeta["xvvl3S1TT1.TizenTubeStandalone"]]);
            },
            launchAppControl: function (ctrl, appId, ok) {
                mockState.launchedIds.push(appId);
                ok();
            },
            kill: function (contextId) {
                mockState.killedIds.push(contextId);
            }
        }
    };

    var mockRest = http.createServer(function (req, res) {
        res.setHeader("Content-Type", "application/json");
        if (req.url === "/api/v2/") {
            res.end(JSON.stringify({
                device: {
                    name: "[TV] Living room TV",
                    model: "19_MUSEM_QTV",
                    modelName: "GQ55Q70RGTXZG",
                    OS: "Tizen",
                    PowerState: mockState.powerState
                }
            }));
            return;
        }
        if (req.url.indexOf("/api/v2/applications/") === 0) {
            var appId = decodeURIComponent(req.url.split("/").pop());
            res.end(JSON.stringify({
                id: appId,
                running: true,
                visible: appId === mockState.foregroundAppId
            }));
            return;
        }
        res.writeHead(404);
        res.end("{}");
    });

    var token = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";

    return new Promise(function (resolve, reject) {
        mockRest.listen(0, "127.0.0.1", function () {
            var restPort = mockRest.address().port;
            var agent = agentLib.createAgent({
                tizenApi: mockTizen,
                bindHost: "127.0.0.1",
                config: {
                    port: 0,
                    token: token,
                    allowed_ips: ["127.0.0.1"],
                    poll_interval_ms: 80,
                    rest_base_url: "http://127.0.0.1:" + restPort,
                    max_ws_clients: 2,
                    heartbeat_ms: 0
                }
            });

            agent.start(function (err) {
                if (err) return reject(err);
                var port = agent.getPort();
                var wsClient = null;

                Promise.resolve()
                    .then(function () {
                        // Helper unit checks
                        assert.strictEqual(agentLib.isIpAllowed("::ffff:192.168.1.50", ["192.168.1.50"]), true);
                        assert.strictEqual(agentLib.isIpAllowed("192.168.1.99", ["192.168.1.50"]), false);
                        assert.strictEqual(agentLib.constantTimeEqual("abc123", "abc123"), true);
                        assert.strictEqual(agentLib.constantTimeEqual("abc123", "abc124"), false);
                        // Unauth HTTP rejected
                        return httpRequest(port, "/health", {});
                    })
                    .then(function (r) {
                        assert.strictEqual(r.status, 401);
                        return httpRequest(port, "/health", { Authorization: "Bearer wrong" });
                    })
                    .then(function (r) {
                        assert.strictEqual(r.status, 401);
                        return httpRequest(port, "/local-status", {});
                    })
                    .then(function (r) {
                        assert.strictEqual(r.status, 200);
                        var body = JSON.parse(r.body);
                        assert.strictEqual(body.ok, true);
                        assert(body.token_preview.indexOf(token) === -1, "local-status must mask token");
                        return httpRequest(port, "/health", { Authorization: "Bearer " + token });
                    })
                    .then(function (r) {
                        assert.strictEqual(r.status, 200);
                        var health = JSON.parse(r.body);
                        assert.strictEqual(health.capabilities.tizen_version, "5.0");
                        return connectWs(port, "wrong-token").then(
                            function () { throw new Error("Expected WS 401"); },
                            function (e) { assert(e.message.indexOf("401") !== -1); }
                        );
                    })
                    .then(function () {
                        return connectWs(port, token);
                    })
                    .then(function (c) {
                        wsClient = c;
                        return wsClient.nextMessage(2000);
                    })
                    .then(function (snap) {
                        assert.strictEqual(wsLib.bufFrom("hello", "utf8").toString("utf8"), "hello");
                        assert.strictEqual(snap.type, "state_snapshot");
                        assert.strictEqual(snap.power, "on");
                        assert.strictEqual(snap.foreground_app.name, "Netflix");
                        assert.strictEqual(snap.running_apps.length, 2);
                        assert(snap.running_apps.every(function (a) {
                            return a.id !== "xvvl3S1TT1.StandaloneService";
                        }), "Headless show:false services must be excluded from running_apps");

                        // Switch foreground app to TizenTube -> expect instant app_changed push
                        mockState.foregroundAppId = "xvvl3S1TT1.TizenTubeStandalone";
                        return wsClient.nextMessage(2000);
                    })
                    .then(function (ev) {
                        assert.strictEqual(ev.type, "app_changed");
                        assert.strictEqual(ev.foreground_app.id, "xvvl3S1TT1.TizenTubeStandalone");

                        // Transition TV to standby -> expect power_changed + app_changed
                        mockState.powerState = "standby";
                        return Promise.all([wsClient.nextMessage(2000), wsClient.nextMessage(2000)]);
                    })
                    .then(function (evs) {
                        var types = evs.map(function (e) { return e.type; });
                        assert(types.indexOf("power_changed") !== -1);
                        assert(types.indexOf("app_changed") !== -1);

                        // RPC: list_apps
                        wsClient.sendJson({ id: "r1", cmd: "list_apps" });
                        return wsClient.nextMessage(2000);
                    })
                    .then(function (rpcRes) {
                        assert.strictEqual(rpcRes.type, "rpc_result");
                        assert.strictEqual(rpcRes.id, "r1");
                        assert.strictEqual(rpcRes.ok, true);
                        assert.strictEqual(rpcRes.result.apps.length, 2);

                        // RPC: launch_app
                        wsClient.sendJson({
                            id: "r2",
                            cmd: "launch_app",
                            params: { app_id: "xvvl3S1TT1.TizenTubeStandalone" }
                        });
                        return wsClient.nextMessage(2000);
                    })
                    .then(function (rpcRes) {
                        assert.strictEqual(rpcRes.ok, true);
                        assert.strictEqual(mockState.launchedIds[0], "xvvl3S1TT1.TizenTubeStandalone");

                        // RPC: kill_app
                        wsClient.sendJson({
                            id: "r3",
                            cmd: "kill_app",
                            params: { app_id: "11101200001" }
                        });
                        return wsClient.nextMessage(2000);
                    })
                    .then(function (rpcRes) {
                        assert.strictEqual(rpcRes.ok, true);
                        assert.strictEqual(rpcRes.result.killed_contexts, 1);
                        assert.strictEqual(mockState.killedIds[0], "ctx-1");

                        wsClient.close();
                        agent.stop(function () {
                            mockRest.close(function () {
                                console.log("PASS: TV Agent HTTP, Auth, WS Push & RPC tests");
                                resolve();
                            });
                        });
                    })
                    .catch(function (testErr) {
                        if (wsClient) wsClient.close();
                        agent.stop(function () {
                            mockRest.close(function () {
                                reject(testErr);
                            });
                        });
                    });
            });
        });
    });
}

function testLoadConfigPrecedence() {
    var os = require("os");
    var tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "stl-cfg-"));
    var dataDir = path.join(tmpRoot, "data");
    var dataCfg = path.join(dataDir, "config.json");
    var bundledCfg = path.join(tmpRoot, "config.local.json");
    try {
        fs.mkdirSync(dataDir);
        fs.writeFileSync(dataCfg, JSON.stringify({
            token: "1111111111111111",
            allowed_ips: ["192.168.1.50", "192.168.1.200"]
        }), "utf8");
        fs.writeFileSync(bundledCfg, JSON.stringify({
            token: "1111111111111111",
            allowed_ips: ["192.168.1.50", "127.0.0.1"]
        }), "utf8");

        var loaded1 = agentLib.loadConfig({ dataDir: dataDir, bundledCfgPath: bundledCfg });
        assert.deepStrictEqual(loaded1.allowed_ips, ["192.168.1.50", "127.0.0.1"]);
        var synced = JSON.parse(fs.readFileSync(dataCfg, "utf8"));
        assert.deepStrictEqual(synced.allowed_ips, ["192.168.1.50", "127.0.0.1"]);

        fs.writeFileSync(dataCfg, JSON.stringify({
            source: "tv_ui",
            token: "2222222222222222",
            allowed_ips: ["192.168.1.99"]
        }), "utf8");
        var loaded2 = agentLib.loadConfig({ dataDir: dataDir, bundledCfgPath: bundledCfg });
        assert.strictEqual(loaded2.source, "tv_ui");
        assert.deepStrictEqual(loaded2.allowed_ips, ["192.168.1.99"]);
        console.log("PASS: loadConfig precedence tests");
    } finally {
        try { fs.unlinkSync(dataCfg); } catch (e1) {}
        try { fs.unlinkSync(bundledCfg); } catch (e2) {}
        try { fs.rmdirSync(dataDir); } catch (e3) {}
        try { fs.rmdirSync(tmpRoot); } catch (e4) {}
    }
}

function testPairModeFlow() {
    var os = require("os");
    var tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "stl-pair-"));
    var dataDir = path.join(tmpRoot, "data");
    var missingBundled = path.join(tmpRoot, "missing.local.json");
    var mockTizen = {
        systeminfo: {
            getCapability: function () { return "5.0"; },
            getPropertyValue: function (k, ok) { ok({ status: "ON" }); }
        },
        application: {
            getCurrentApplication: function () { return { appInfo: { packageId: "stlAgent01" } }; },
            getAppsContext: function (ok) { ok([]); },
            getAppsInfo: function (ok) { ok([]); }
        }
    };
    var agent = agentLib.createAgent({
        tizenApi: mockTizen,
        bindHost: "127.0.0.1",
        port: 0,
        dataDir: dataDir,
        bundledCfgPath: missingBundled,
        pairTtlMs: 30000,
        restBaseUrl: "http://127.0.0.1:1"
    });

    function cleanup() {
        try { fs.unlinkSync(path.join(dataDir, "config.json")); } catch (e1) {}
        try { fs.rmdirSync(dataDir); } catch (e2) {}
        try { fs.rmdirSync(tmpRoot); } catch (e3) {}
    }

    return new Promise(function (resolve, reject) {
        agent.start(function (err) {
            if (err) {
                cleanup();
                return reject(err);
            }
            var port = agent.getPort();
            var issuedCode = "";
            var issuedToken = "";

            httpRequest(port, "/local-status", {})
                .then(function (r) {
                    assert.strictEqual(r.status, 200);
                    var st = JSON.parse(r.body);
                    assert.strictEqual(st.paired, false);
                    assert.deepStrictEqual(st.allowed_ips, ["127.0.0.1"]);
                    assert.strictEqual(st.pairing.active, false);
                    return httpRequest(port, "/pair", {}, "POST", { code: "000000" });
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 403);
                    assert.strictEqual(JSON.parse(r.body).error, "pairing_not_active");
                    return httpRequest(port, "/local-pair/start", {}, "POST", {});
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 200);
                    var started = JSON.parse(r.body);
                    assert.strictEqual(started.ok, true);
                    assert.match(started.code, /^\d{6}$/);
                    issuedCode = started.code;
                    var badCode = issuedCode === "000000" ? "111111" : "000000";
                    return httpRequest(port, "/pair", {}, "POST", { code: badCode })
                        .then(function (b1) {
                            assert.strictEqual(b1.status, 403);
                            assert.strictEqual(JSON.parse(b1.body).error, "invalid_pairing_code");
                            return httpRequest(port, "/pair", {}, "POST", { code: badCode });
                        })
                        .then(function () { return httpRequest(port, "/pair", {}, "POST", { code: badCode }); })
                        .then(function () { return httpRequest(port, "/pair", {}, "POST", { code: badCode }); })
                        .then(function () { return httpRequest(port, "/pair", {}, "POST", { code: badCode }); });
                })
                .then(function () {
                    // 5th bad attempt locks out and closes the pairing window
                    return httpRequest(port, "/local-status", {});
                })
                .then(function (r) {
                    assert.strictEqual(JSON.parse(r.body).pairing.active, false);
                    return httpRequest(port, "/local-pair/start", {}, "POST", {});
                })
                .then(function (r) {
                    issuedCode = JSON.parse(r.body).code;
                    return httpRequest(port, "/pair", {}, "POST", { code: issuedCode });
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 200);
                    var pairedRes = JSON.parse(r.body);
                    assert.strictEqual(pairedRes.ok, true);
                    assert.strictEqual(pairedRes.allowed_ip, "127.0.0.1");
                    assert.strictEqual(pairedRes.token.length, 64);
                    issuedToken = pairedRes.token;
                    return httpRequest(port, "/health", { Authorization: "Bearer " + issuedToken });
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 200);
                    assert.strictEqual(JSON.parse(r.body).ok, true);
                    var saved = JSON.parse(fs.readFileSync(path.join(dataDir, "config.json"), "utf8"));
                    assert.strictEqual(saved.source, "tv_ui");
                    assert.strictEqual(saved.paired, true);
                    assert.strictEqual(saved.token, issuedToken);
                    return httpRequest(port, "/local-status", {});
                })
                .then(function (r) {
                    assert.strictEqual(JSON.parse(r.body).paired, true);
                    // Unauthenticated POST /unpair must be rejected (401)
                    return httpRequest(port, "/unpair", { Authorization: "Bearer wrong" }, "POST", {});
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 401);
                    // Authenticated POST /unpair clears pairing, rotates token, and resets allowlist
                    return httpRequest(port, "/unpair", { Authorization: "Bearer " + issuedToken }, "POST", {});
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 200);
                    assert.strictEqual(JSON.parse(r.body).paired, false);
                    var afterUnpair = JSON.parse(fs.readFileSync(path.join(dataDir, "config.json"), "utf8"));
                    assert.strictEqual(afterUnpair.paired, false);
                    assert.strictEqual(afterUnpair.source, "tv_ui");
                    assert.deepStrictEqual(afterUnpair.allowed_ips, ["127.0.0.1"]);
                    assert.notStrictEqual(afterUnpair.token, issuedToken);
                    // Old Bearer token must immediately be rejected
                    return httpRequest(port, "/health", { Authorization: "Bearer " + issuedToken });
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 401);
                    return httpRequest(port, "/local-status", {});
                })
                .then(function (r) {
                    var st = JSON.parse(r.body);
                    assert.strictEqual(st.paired, false);
                    assert.deepStrictEqual(st.allowed_ips, ["127.0.0.1"]);
                    // Re-pair and verify TV UI loopback POST /local-pair/unpair also resets cleanly
                    return httpRequest(port, "/local-pair/start", {}, "POST", {});
                })
                .then(function (r) {
                    issuedCode = JSON.parse(r.body).code;
                    return httpRequest(port, "/pair", {}, "POST", { code: issuedCode });
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 200);
                    issuedToken = JSON.parse(r.body).token;
                    return httpRequest(port, "/local-pair/unpair", {}, "POST", {});
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 200);
                    assert.strictEqual(JSON.parse(r.body).paired, false);
                    return httpRequest(port, "/local-status", {});
                })
                .then(function (r) {
                    assert.strictEqual(JSON.parse(r.body).paired, false);
                    return httpRequest(port, "/health", { Authorization: "Bearer " + issuedToken });
                })
                .then(function (r) {
                    assert.strictEqual(r.status, 401);
                    agent.stop(function () {
                        cleanup();
                        console.log("PASS: TV Agent 60s Pair Mode, lockout & two-way unpair tests");
                        resolve();
                    });
                })
                .catch(function (e) {
                    agent.stop(function () {
                        cleanup();
                        reject(e);
                    });
                });
        });
    });
}

function testPlaybackAndAppControl() {
    var watcherLib = require(path.join(SERVICE_DIR, "watcher.js"));

    // 1. Interrupt line counting & classification across known Samsung SoC families
    var sampleDv = [
        "           CPU0       CPU1       CPU2       CPU3",
        " 42:        100        200        300        400   GIC-0  sdp_dv",
        " 43:        999          0          0          0   GIC-0  sdp_dvx"
    ];
    assert.strictEqual(watcherLib.countInterruptLine(sampleDv, "sdp_dv"), 1000);
    assert.strictEqual(watcherLib.detectDecoderLine(sampleDv), "sdp_dv");
    assert.strictEqual(watcherLib.classifyPlayback("sdp_dv", 50, 0), "playing");
    assert.strictEqual(watcherLib.classifyPlayback("sdp_dv", 24, 0), "paused");
    assert.strictEqual(watcherLib.classifyPlayback("sdp_dv", 0, 0), "none");

    assert.strictEqual(watcherLib.classifyPlayback("sdp_ovde", 60, 0), "playing");
    assert.strictEqual(watcherLib.classifyPlayback("sdp_ovde", 0, 45), "paused");
    assert.strictEqual(watcherLib.classifyPlayback("sdp_ovde", 0, 0), "none");

    var sampleDvde = [
        "           CPU0       CPU1       CPU2       CPU3",
        " 57:        100          0          0          0   GIC 72 Edge a40000.sdp_mfc",
        " 60:        250        250          0          0   GIC 123 Edge 800000.sdp_dvde"
    ];
    assert.strictEqual(watcherLib.detectDecoderLine(sampleDvde), "sdp_dvde");
    assert.strictEqual(watcherLib.countInterruptLine(sampleDvde, "sdp_dvde"), 500);
    assert.strictEqual(watcherLib.classifyPlayback("sdp_dvde", 30, 0), "playing");
    assert.strictEqual(watcherLib.classifyPlayback("sdp_dvde", 0, 0), "none");

    assert.strictEqual(watcherLib.isIgnoredAppId("org.tizen.browser"), false);
    assert.strictEqual(watcherLib.isIgnoredAppId("org.tizen.volume"), true);
    assert.strictEqual(watcherLib.classifyPlayback("imvq-mfc-dec", 25, 0), "playing");
    assert.strictEqual(watcherLib.classifyPlayback("imvq-mfc-dec", 0, 0), "paused");

    // 2. End-to-end playback_changed WS push, probe_interrupts RPC, app_control_data, and version
    return new Promise(function (resolve, reject) {
        var launchedAppControls = [];
        var irqCount = 1000;
        var irqStep = 50;
        var mockRest = http.createServer(function (req, res) {
            res.writeHead(200, { "Content-Type": "application/json" });
            res.end(JSON.stringify({
                device: { PowerState: "on", name: "Test TV", model: "19_MUSEM_QTV", modelName: "GQ55Q70R" }
            }));
        });
        mockRest.listen(0, "127.0.0.1", function () {
            var restPort = mockRest.address().port;
            var token = "b".repeat(64);
            var mockTizen = {
                ApplicationControl: function (op, uri, mime, cat, data) {
                    this.operation = op;
                    this.uri = uri;
                    this.data = data;
                },
                ApplicationControlData: function (key, value) {
                    this.key = key;
                    this.value = value;
                },
                application: {
                    getAppsContext: function (ok) { ok([]); },
                    launchAppControl: function (ctrl, appId, ok) {
                        launchedAppControls.push({ appId: appId, ctrl: ctrl });
                        ok();
                    }
                }
            };
            var agent = agentLib.createAgent({
                bindHost: "127.0.0.1",
                tizenApi: mockTizen,
                playbackPollMs: 40,
                readInterrupts: function () {
                    irqCount += irqStep;
                    return [
                        "           CPU0       CPU1",
                        " 42: " + irqCount + " 0 GIC-0 sdp_dv"
                    ].join("\n");
                },
                config: {
                    port: 0,
                    token: token,
                    allowed_ips: ["127.0.0.1"],
                    poll_interval_ms: 50,
                    rest_base_url: "http://127.0.0.1:" + restPort
                }
            });

            agent.start(function (err) {
                if (err) return reject(err);
                var port = agent.getPort();
                var wsClient = null;
                var sawPlaying = false;

                function waitForPlaybackEvent(deadlineMs) {
                    if (Date.now() > deadlineMs) {
                        return Promise.reject(new Error("Timed out waiting for playback_changed"));
                    }
                    return wsClient.nextMessage(1000).then(function (msg) {
                        if (msg.type === "playback_changed" && msg.playback && msg.playback.state === "playing") {
                            sawPlaying = true;
                            return msg;
                        }
                        return waitForPlaybackEvent(deadlineMs);
                    });
                }

                httpRequest(port, "/health", { Authorization: "Bearer " + token })
                    .then(function (r) {
                        var health = JSON.parse(r.body);
                        assert.strictEqual(health.ok, true);
                        assert(typeof health.version === "string" && health.version.length >= 5, "health must include config.xml version");
                        return connectWs(port, token);
                    })
                    .then(function (c) {
                        wsClient = c;
                        return wsClient.nextMessage(2000);
                    })
                    .then(function (snap) {
                        assert.strictEqual(snap.type, "state_snapshot");
                        assert(typeof snap.version === "string" && snap.version.length >= 5);
                        return waitForPlaybackEvent(Date.now() + 2500);
                    })
                    .then(function () {
                        assert.strictEqual(sawPlaying, true);
                        wsClient.sendJson({ id: "pi1", cmd: "probe_interrupts" });
                        return wsClient.nextMessage(2000);
                    })
                    .then(function (res) {
                        while (res.type !== "rpc_result") {
                            return wsClient.nextMessage(2000);
                        }
                        return res;
                    })
                    .then(function (res) {
                        assert.strictEqual(res.ok, true);
                        assert.strictEqual(res.result.available, true);
                        assert.strictEqual(res.result.line, "sdp_dv");
                        assert(res.result.entries.length >= 1);

                        wsClient.sendJson({
                            id: "la1",
                            cmd: "launch_app",
                            params: {
                                app_id: "xvvl3S1TT1.TizenTubeStandalone",
                                app_control_data: [
                                    { key: "module", value: ["{\"args\":\"v=dQw4w9WgXcQ\"}"] }
                                ]
                            }
                        });
                        return wsClient.nextMessage(2000);
                    })
                    .then(function (res) {
                        while (res.type !== "rpc_result") {
                            return wsClient.nextMessage(2000);
                        }
                        return res;
                    })
                    .then(function (res) {
                        assert.strictEqual(res.ok, true);
                        assert.strictEqual(launchedAppControls.length, 1);
                        assert.strictEqual(launchedAppControls[0].appId, "xvvl3S1TT1.TizenTubeStandalone");
                        assert.strictEqual(
                            launchedAppControls[0].ctrl.operation,
                            "http://tizen.org/appcontrol/operation/view"
                        );
                        assert.strictEqual(launchedAppControls[0].ctrl.data[0].key, "module");
                        assert.strictEqual(
                            launchedAppControls[0].ctrl.data[0].value[0],
                            "{\"args\":\"v=dQw4w9WgXcQ\"}"
                        );

                        wsClient.close();
                        agent.stop(function () {
                            mockRest.close(function () {
                                console.log("PASS: TV Agent playback IRQ, version & appControl tests");
                                resolve();
                            });
                        });
                    })
                    .catch(function (testErr) {
                        if (wsClient) wsClient.close();
                        agent.stop(function () {
                            mockRest.close(function () {
                                reject(testErr);
                            });
                        });
                    });
            });
        });
    });
}

function testDisplayModeRpcAndLocalEndpoints() {
    return new Promise(function (resolve, reject) {
        var token = "display_mode_test_token_1234567890abcdef";
        var mockRest = http.createServer(function (req, res) {
            res.writeHead(200, { "Content-Type": "application/json" });
            res.end(JSON.stringify({
                device: { PowerState: "on", name: "Test TV", model: "19_MUSEM_QTV", modelName: "GQ55Q70R" }
            }));
        });
        var launchedUiIds = [];
        var mockTizen = {
            application: {
                getCurrentApplication: function () {
                    return { appInfo: { packageId: "stlAgent01" } };
                },
                getAppsInfo: function (onOk) { onOk([]); },
                getAppsContext: function (onOk) { onOk([]); },
                launch: function (appId, onOk) {
                    launchedUiIds.push(appId);
                    if (onOk) onOk();
                }
            }
        };

        mockRest.listen(0, "127.0.0.1", function () {
            var restPort = mockRest.address().port;
            var agent = agentLib.createAgent({
                config: {
                    port: 0,
                    token: token,
                    allowed_ips: ["127.0.0.1"],
                    poll_interval_ms: 5000,
                    rest_base_url: "http://127.0.0.1:" + restPort
                },
                tizenApi: mockTizen
            });
            agent.start(function (err) {
                if (err) {
                    mockRest.close();
                    return reject(err);
                }
                var port = agent.getPort();
                var wsClient = null;
                function waitForType(expectedType) {
                    return wsClient.nextMessage(2000).then(function (msg) {
                        if (msg && msg.type === expectedType) {
                            return msg;
                        }
                        return waitForType(expectedType);
                    });
                }
                connectWs(port, token)
                    .then(function (client) {
                        wsClient = client;
                        return waitForType("state_snapshot");
                    })
                    .then(function () {
                        wsClient.sendJson({
                            id: "d1",
                            cmd: "show_display",
                            params: {
                                mode: "message",
                                id: "doorbell",
                                title: "Doorbell",
                                message: "Motion detected",
                                severity: "alert",
                                duration: 30,
                                ui_app_id: "stlAgent01.SamsungTizenLocalAgent"
                            }
                        });
                        return waitForType("rpc_result");
                    })
                    .then(function (res) {
                        assert.strictEqual(res.ok, true);
                        assert.strictEqual(res.result.launched_ui, true);
                        assert.strictEqual(launchedUiIds[0], "stlAgent01.SamsungTizenLocalAgent");
                        return httpRequest(port, "/local-display", {}, "GET");
                    })
                    .then(function (resp) {
                        assert.strictEqual(resp.status, 200);
                        var body = JSON.parse(resp.body);
                        assert.strictEqual(body.display.active, true);
                        assert.strictEqual(body.display.mode, "message");
                        assert.strictEqual(body.display.title, "Doorbell");
                        assert.strictEqual(body.display.severity, "alert");
                        wsClient.sendJson({
                            id: "d2",
                            cmd: "update_display",
                            params: {
                                id: "doorbell",
                                message: "Courier left a package",
                                severity: "success"
                            }
                        });
                        return waitForType("rpc_result");
                    })
                    .then(function (res) {
                        assert.strictEqual(res.ok, true);
                        assert.strictEqual(res.result.updated, true);
                        assert.strictEqual(res.result.display.message, "Courier left a package");
                        assert.strictEqual(res.result.display.severity, "success");
                        return httpRequest(port, "/local-display/dismiss", {}, "POST");
                    })
                    .then(function (resp) {
                        assert.strictEqual(resp.status, 200);
                        var body = JSON.parse(resp.body);
                        assert.strictEqual(body.display.active, false);
                        return waitForType("display_closed");
                    })
                    .then(function (ev) {
                        assert.strictEqual(ev.type, "display_closed");
                        assert.strictEqual(ev.reason, "dismissed");
                        // Test camera mode + auto-expiry broadcast
                        wsClient.sendJson({
                            id: "d3",
                            cmd: "show_display",
                            params: {
                                mode: "camera",
                                title: "Front Door",
                                cameras: [{ title: "Front", stream_url: "http://127.0.0.1/mjpeg" }],
                                duration: 0.15,
                                launch_ui: false
                            }
                        });
                        return waitForType("rpc_result");
                    })
                    .then(function (res) {
                        assert.strictEqual(res.ok, true);
                        assert.strictEqual(res.result.display.mode, "camera");
                        assert.strictEqual(res.result.display.cameras.length, 1);
                        return waitForType("display_closed");
                    })
                    .then(function (ev) {
                        assert.strictEqual(ev.type, "display_closed");
                        assert.strictEqual(ev.reason, "expired");
                        wsClient.close();
                        agent.stop(function () {
                            mockRest.close(function () {
                                console.log("PASS: TV Agent display alert, camera & auto-expiry tests");
                                resolve();
                            });
                        });
                    })
                    .catch(function (testErr) {
                        if (wsClient) wsClient.close();
                        agent.stop(function () {
                            mockRest.close(function () {
                                reject(testErr);
                            });
                        });
                    });
            });
        });
    });
}

checkEs5StaticGuard();
testLoadConfigPrecedence();
testPairModeFlow()
    .then(runIntegrationTests)
    .then(testPlaybackAndAppControl)
    .then(testDisplayModeRpcAndLocalEndpoints)
    .catch(function (err) {
        console.error("FAIL:", err);
        process.exit(1);
    });
