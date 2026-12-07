"use strict";

var http = require("http");

var ERROR_PORT = 8766;
var errors = [];
var status = { state: "starting", loadMs: null };
var errorServer = null;
var agentInstance = null;

function describe(err, stage) {
    return {
        stage: stage,
        time: new Date().toISOString(),
        name: err && err.name ? String(err.name) : typeof err,
        message: err && err.message ? String(err.message) : String(err),
        stack: err && err.stack ? String(err.stack) : "",
        node: process.version
    };
}

function record(err, stage) {
    errors.push(describe(err, stage));
    if (errors.length > 25) {
        errors.shift();
    }
}

function startErrorServer() {
    if (errorServer) {
        return;
    }
    try {
        errorServer = http.createServer(function (req, res) {
            res.setHeader("Access-Control-Allow-Origin", "*");
            res.setHeader("Content-Type", "application/json");
            if (req.url && req.url.indexOf("clear=1") !== -1) {
                errors.length = 0;
            }
            res.end(JSON.stringify({
                node: process.version,
                status: status,
                errors: errors
            }));
        });
        errorServer.on("error", function (e) {
            record(e, "error-server");
        });
        errorServer.listen(ERROR_PORT, "127.0.0.1");
    } catch (e) {
        record(e, "error-server-init");
    }
}

function bootAgent() {
    if (agentInstance) {
        return;
    }
    status.state = "loading";
    var startedAt = Date.now();
    try {
        var createAgent = require("./agent.js").createAgent;
        agentInstance = createAgent({
            onError: record
        });
        agentInstance.start(function (err) {
            if (err) {
                status.state = "failed";
                record(err, "agent-start");
                return;
            }
            status.state = "running";
        });
    } catch (e) {
        status.state = "failed";
        record(e, "startup");
    }
    status.loadMs = Date.now() - startedAt;
}

function shutdownAll() {
    if (agentInstance) {
        try {
            agentInstance.stop();
        } catch (e) {
            record(e, "agent-stop");
        }
        agentInstance = null;
    }
    if (errorServer) {
        try {
            errorServer.close();
        } catch (e2) {}
        errorServer = null;
    }
    status.state = "stopped";
}

process.on("uncaughtException", function (e) {
    record(e, "uncaughtException");
});
process.on("unhandledRejection", function (e) {
    record(e, "unhandledRejection");
});

startErrorServer();
setTimeout(bootAgent, 0);

module.exports = {
    onStart: function () {
        startErrorServer();
        setTimeout(bootAgent, 0);
    },
    onRequest: function () {},
    onStop: function () {
        shutdownAll();
    },
    onExit: function () {
        shutdownAll();
    }
};
