"use strict";

var crypto = require("crypto");

var WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
var HAS_SAFE_BUFFER_FROM = (typeof Buffer.from === "function" && Buffer.from !== Uint8Array.from);

function bufFrom(val, enc) {
    if (HAS_SAFE_BUFFER_FROM) {
        return enc ? Buffer.from(val, enc) : Buffer.from(val);
    }
    return enc ? new Buffer(val, enc) : new Buffer(val);
}

function bufAlloc(size) {
    if (typeof Buffer.alloc === "function") {
        return Buffer.alloc(size);
    }
    var b = new Buffer(size);
    b.fill(0);
    return b;
}

function buildFrame(opcode, payloadBuf) {
    var payload = payloadBuf || bufAlloc(0);
    var len = payload.length;
    var header;
    if (len < 126) {
        header = bufAlloc(2);
        header[0] = 0x80 | (opcode & 0x0f);
        header[1] = len;
    } else if (len < 65536) {
        header = bufAlloc(4);
        header[0] = 0x80 | (opcode & 0x0f);
        header[1] = 126;
        header[2] = (len >> 8) & 0xff;
        header[3] = len & 0xff;
    } else {
        header = bufAlloc(10);
        header[0] = 0x80 | (opcode & 0x0f);
        header[1] = 127;
        header.writeUInt32BE(0, 2);
        header.writeUInt32BE(len, 6);
    }
    return Buffer.concat([header, payload]);
}

function createWebSocketHandler(options) {
    var opts = options || {};
    var maxClients = opts.maxClients || 2;
    var maxFrameBytes = opts.maxFrameBytes || 16384;
    var heartbeatMs = typeof opts.heartbeatMs === "number" ? opts.heartbeatMs : 25000;
    var onConnection = opts.onConnection || function () {};
    var onMessage = opts.onMessage || function () {};
    var onClose = opts.onClose || function () {};
    var onError = opts.onError || function () {};
    var clients = [];
    var heartbeatTimer = null;

    function removeClient(client) {
        var idx = clients.indexOf(client);
        if (idx !== -1) {
            clients.splice(idx, 1);
        }
        if (clients.length === 0 && heartbeatTimer) {
            clearInterval(heartbeatTimer);
            heartbeatTimer = null;
        }
    }

    function ensureHeartbeat() {
        if (heartbeatTimer || heartbeatMs <= 0) {
            return;
        }
        heartbeatTimer = setInterval(function () {
            var i;
            var snapshot = clients.slice();
            for (i = 0; i < snapshot.length; i += 1) {
                var c = snapshot[i];
                if (!c.isAlive) {
                    c.terminate();
                } else {
                    c.isAlive = false;
                    c.ping();
                }
            }
        }, heartbeatMs);
        if (heartbeatTimer.unref) {
            heartbeatTimer.unref();
        }
    }

    function handleUpgrade(req, socket, head) {
        var key = req.headers["sec-websocket-key"];
        if (!key || typeof key !== "string") {
            socket.write("HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n");
            socket.destroy();
            return;
        }
        if (clients.length >= maxClients) {
            socket.write("HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n");
            socket.destroy();
            return;
        }

        var accept = crypto.createHash("sha1").update(key + WS_GUID).digest("base64");
        var headers = [
            "HTTP/1.1 101 Switching Protocols",
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Accept: " + accept,
            "",
            ""
        ].join("\r\n");

        socket.write(headers);
        if (socket.setNoDelay) {
            socket.setNoDelay(true);
        }

        var client = {
            socket: socket,
            remoteAddress: socket.remoteAddress || "",
            isAlive: true,
            closed: false,
            sendText: function (text) {
                if (client.closed || !socket.writable) {
                    return false;
                }
                try {
                    socket.write(buildFrame(0x1, bufFrom(String(text), "utf8")));
                    return true;
                } catch (e) {
                    onError(e, "ws-send");
                    return false;
                }
            },
            sendJson: function (obj) {
                return client.sendText(JSON.stringify(obj));
            },
            ping: function () {
                if (client.closed || !socket.writable) {
                    return;
                }
                try {
                    socket.write(buildFrame(0x9, bufAlloc(0)));
                } catch (e) {}
            },
            close: function (code) {
                if (client.closed) {
                    return;
                }
                client.closed = true;
                removeClient(client);
                try {
                    var body = bufAlloc(2);
                    body.writeUInt16BE(code || 1000, 0);
                    socket.end(buildFrame(0x8, body));
                } catch (e) {
                    try { socket.destroy(); } catch (e2) {}
                }
                onClose(client);
            },
            terminate: function () {
                if (client.closed) {
                    return;
                }
                client.closed = true;
                removeClient(client);
                try { socket.destroy(); } catch (e) {}
                onClose(client);
            }
        };

        var recvBuf = (head && head.length) ? head : bufAlloc(0);
        var fragOpcode = null;
        var fragChunks = [];
        var fragTotal = 0;

        function processBuffer() {
            while (recvBuf.length >= 2) {
                var b0 = recvBuf[0];
                var b1 = recvBuf[1];
                var fin = (b0 & 0x80) !== 0;
                var opcode = b0 & 0x0f;
                var masked = (b1 & 0x80) !== 0;
                var payloadLen = b1 & 0x7f;
                var offset = 2;

                if (payloadLen === 126) {
                    if (recvBuf.length < 4) return;
                    payloadLen = recvBuf.readUInt16BE(2);
                    offset = 4;
                } else if (payloadLen === 127) {
                    if (recvBuf.length < 10) return;
                    var hi = recvBuf.readUInt32BE(2);
                    var lo = recvBuf.readUInt32BE(6);
                    if (hi !== 0 || lo > maxFrameBytes) {
                        client.close(1009);
                        return;
                    }
                    payloadLen = lo;
                    offset = 10;
                }

                if (payloadLen > maxFrameBytes) {
                    client.close(1009);
                    return;
                }
                if (!masked) {
                    client.close(1002);
                    return;
                }

                var frameTotal = offset + 4 + payloadLen;
                if (recvBuf.length < frameTotal) {
                    return;
                }

                var mask = recvBuf.slice(offset, offset + 4);
                var payload = bufAlloc(payloadLen);
                var i;
                for (i = 0; i < payloadLen; i += 1) {
                    payload[i] = recvBuf[offset + 4 + i] ^ mask[i % 4];
                }
                recvBuf = recvBuf.slice(frameTotal);
                client.isAlive = true;

                if (opcode === 0x8) {
                    client.close(1000);
                    return;
                }
                if (opcode === 0x9) {
                    try {
                        socket.write(buildFrame(0xA, payload));
                    } catch (e) {}
                    continue;
                }
                if (opcode === 0xA) {
                    continue;
                }

                if (opcode !== 0x0) {
                    fragOpcode = opcode;
                    fragChunks = [payload];
                    fragTotal = payload.length;
                } else {
                    fragTotal += payload.length;
                    if (fragTotal > maxFrameBytes) {
                        client.close(1009);
                        return;
                    }
                    fragChunks.push(payload);
                }

                if (fin) {
                    var full = fragChunks.length === 1 ? fragChunks[0] : Buffer.concat(fragChunks);
                    var msgOpcode = fragOpcode;
                    fragOpcode = null;
                    fragChunks = [];
                    fragTotal = 0;
                    if (msgOpcode === 0x1) {
                        onMessage(client, full.toString("utf8"));
                    }
                }
            }
        }

        socket.on("data", function (chunk) {
            if (client.closed) return;
            recvBuf = recvBuf.length ? Buffer.concat([recvBuf, chunk]) : chunk;
            processBuffer();
        });
        socket.on("close", function () {
            if (!client.closed) {
                client.closed = true;
                removeClient(client);
                onClose(client);
            }
        });
        socket.on("error", function () {
            client.terminate();
        });

        clients.push(client);
        ensureHeartbeat();
        onConnection(client);
        if (recvBuf.length > 0) {
            processBuffer();
        }
    }

    function broadcastJson(obj) {
        var text = JSON.stringify(obj);
        var i;
        var snapshot = clients.slice();
        for (i = 0; i < snapshot.length; i += 1) {
            snapshot[i].sendText(text);
        }
    }

    function closeAll() {
        if (heartbeatTimer) {
            clearInterval(heartbeatTimer);
            heartbeatTimer = null;
        }
        var snapshot = clients.slice();
        var i;
        for (i = 0; i < snapshot.length; i += 1) {
            snapshot[i].close(1001);
        }
        clients.length = 0;
    }

    return {
        handleUpgrade: handleUpgrade,
        broadcastJson: broadcastJson,
        closeAll: closeAll,
        getClientCount: function () {
            return clients.length;
        }
    };
}

module.exports = {
    createWebSocketHandler: createWebSocketHandler,
    bufFrom: bufFrom,
    bufAlloc: bufAlloc
};
