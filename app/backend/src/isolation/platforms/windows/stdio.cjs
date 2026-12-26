// Only for the paired CLI and explicitly staged tools inside this AppContainer.
// libuv's default child pipes use the global namespace. Open LOCAL pipes here
// and pass their connected file descriptors to the unmodified native spawn.
"use strict";

const cp = require("node:child_process");
const { randomUUID } = require("node:crypto");
const fs = require("node:fs");
const { syncBuiltinESMExports } = require("node:module");
const net = require("node:net");
const { PassThrough, pipeline } = require("node:stream");
const { paired, nodeProfile } = require("./plan.json");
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

function pipeModes(file, args, options) {
  if (!Array.isArray(args) || options?.shell) return null;
  const modes = options?.stdio;
  if (paired && file === paired && (modes === undefined || modes === "pipe")) {
    return ["pipe", "pipe", "pipe"];
  }
  if (!Array.isArray(modes) || modes.length !== 3 ||
      modes[0] !== "pipe" || modes[1] !== "pipe" ||
      !["pipe", "ignore", "inherit"].includes(modes[2])) return null;
  const declared = nodeProfile?.commands.some(([executable, ...expected]) =>
    file === executable && args.length === expected.length &&
    args.every((arg, i) => arg === expected[i]));
  return declared ? modes : null;
}

cp.spawn = function (file, args, options) {
  const modes = pipeModes(file, args, options);
  if (!modes) return spawn.apply(this, arguments);
  const resources = { fds: [], servers: [], sockets: [] };
  function abort() {
    for (const server of resources.servers) server.close();
    for (const socket of resources.sockets) socket.destroy();
  }
  try {
    const stdio = modes.map((mode, i) =>
      mode === "pipe" ? connect(i === 0, resources) : null);
    const descriptors = modes.map((mode, i) =>
      mode === "pipe" ? resources.fds[i] : mode);
    const child = spawn(file, args, { ...options, stdio: descriptors });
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
