// Loaded only in a paired Node adapter inside this invocation's AppContainer.
// libuv's default child pipes use the global namespace. Open LOCAL pipes here
// and pass their connected file descriptors to the unmodified native spawn.
"use strict";

const cp = require("node:child_process");
const { randomUUID } = require("node:crypto");
const fs = require("node:fs");
const { syncBuiltinESMExports } = require("node:module");
const net = require("node:net");
const { PassThrough, pipeline } = require("node:stream");
const { paired } = require("./plan.json");
const spawn = cp.spawn;

function connect(input, resources) {
  const address = "\\\\.\\pipe\\LOCAL\\curio-" + randomUUID();
  const stream = new PassThrough();
  const server = net.createServer((socket) => {
    server.close();
    resources.sockets.push(socket);
    const ends = input ? [stream, socket] : [socket, stream];
    pipeline(...ends, () => socket.destroy());
  });
  resources.servers.push(server);
  server.maxConnections = 1;
  server.on("error", (err) => stream.destroy(err));
  server.listen(address);
  if (!server.listening) throw new Error("Private child pipe unavailable");
  resources.fds.push(fs.openSync(address, "r+"));
  return stream;
}

cp.spawn = function (file, args, options) {
  if (file !== paired || !Array.isArray(args) || options?.shell ||
      (options?.stdio !== undefined && options.stdio !== "pipe")) {
    return spawn.apply(this, arguments);
  }
  const resources = { fds: [], servers: [], sockets: [] };
  function abort() {
    for (const server of resources.servers) server.close();
    for (const socket of resources.sockets) socket.destroy();
  }
  try {
    const stdio = [true, false, false].map((input) => connect(input, resources));
    const child = spawn(file, args, { ...options, stdio: resources.fds });
    child.stdio = stdio;
    [child.stdin, child.stdout, child.stderr] = stdio;
    child.once("error", abort);
    return child;
  } catch (err) {
    abort();
    throw err;
  } finally {
    for (const fd of resources.fds) fs.closeSync(fd);
  }
};
syncBuiltinESMExports();
