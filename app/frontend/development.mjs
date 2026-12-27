// Private loopback worker. Both modes require the request credential sent
// over stdin. In HTTPS mode the supervisor also pins the ephemeral TLS leaf.
import { Buffer } from 'node:buffer';
import { timingSafeEqual } from 'node:crypto';
import { once } from 'node:events';
import { lstatSync, realpathSync } from 'node:fs';
import { Server } from 'node:http';
import { createServer as createTlsServer } from 'node:https';
import { resolve } from 'node:path';
import process from 'node:process';
import { Worker } from 'node:worker_threads';
import { createServer as createVite, loadConfigFromFile } from 'vite';
import publicAssets from './publicAssets.json' with { type: 'json' };

const host = '127.0.0.1';
const base = '/__dev/';
const accessBase = base + 'access/';

// Only the public listener uses the compiled snapshot. Keep Vite live locally.
async function accessFiles({ define, resolve, build }) {
  const worker = new Worker(new URL('./developmentAccess.mjs', import.meta.url), {
    workerData: { define, resolve, accessBase, build },
    env: { ...process.env, NODE_ENV: 'production' },
  });
  try {
    const [bundle] = await once(worker, 'message');
    return bundle;
  } finally {
    await worker.terminate();
  }
}

async function publicBuilds(server, config) {
  let current;
  let previous;
  let revision = 0;
  let timer;
  let building = false;

  // A save during compilation invalidates that result. Publish atomically and
  // retain one generation for clients already fetching lazy chunks.
  async function rebuild() {
    if (building) return;
    building = true;
    const started = revision;
    try {
      const next = await accessFiles(config);
      if (started !== revision && current) return;
      if (next.version !== current?.version) {
        previous = current;
        current = next;
        server.ws.send('curio:bundle', current.version);
      }
    } catch (error) {
      if (!current) throw error;
      // Local Vite reports source errors. Leave the last usable snapshot live.
    } finally {
      building = false;
      if (started !== revision) schedule();
    }
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(rebuild, 350);
  }
  server.watcher.on('all', (event) => {
    if (['add', 'change', 'unlink'].includes(event)) {
      revision++;
      schedule();
    }
  });
  await rebuild();
  server.ws.on('connection', (socket) => {
    socket.send(
      JSON.stringify({ type: 'custom', event: 'curio:bundle', data: current.version }),
    );
  });
  return (url) => current.files.get(url) ?? previous?.files.get(url);
}

const assets = [
  /^src\/[\w./-]+\.(?:vue|[cm]?[jt]s|css|svg|png|jpg|webp|woff2?|ttf|wasm)$/,
  /^node_modules\/\.vite-dev\/deps\/[\w.@$+-]+\.js$/,
  /^node_modules\/\.pnpm\/vite@[^/]+\/node_modules\/vite\/dist\/client\/env\.mjs$/,
  /^node_modules\/(?:\.pnpm\/katex@[^/]+\/node_modules\/)?katex\/dist\/fonts\/KaTeX_[\w-]+\.(?:woff2?|ttf)$/,
];

function allowed(path) {
  if (!path.startsWith(base)) return false;
  const file = path.slice(base.length);
  if (['@vite/client', '@vite/env', '@id/__x00__plugin-vue:export-helper'].includes(file))
    return true;
  if (
    !/^[\w.@$+/-]+$/.test(file) ||
    file.split('/').some((part) => !part || part === '..' || part === '.') ||
    (!['index.html', ...publicAssets, 'src/lib/harnessIndex.json'].includes(file) &&
      !assets.some((r) => r.test(file)))
  )
    return false;
  const target = resolve(publicAssets.includes(file) ? 'public/' + file : file);
  try {
    // Vite resolves a dependency import before esbuild publishes its cache.
    // Let Vite wait for that file, but reject any link along the way.
    if (file.startsWith('node_modules/.vite-dev/deps/')) {
      let prefix = process.cwd();
      for (const part of file.split('/')) {
        prefix = resolve(prefix, part);
        if (lstatSync(prefix, { throwIfNoEntry: false })?.isSymbolicLink()) return false;
      }
      return true;
    }
    return realpathSync(target) === target;
  } catch {
    return false;
  }
}

function authenticate(req, secret, upgrade = false) {
  const authority = host + ':' + req.socket.localPort;
  const headers = req.headersDistinct;
  const proof = headers['x-curio-upstream'];
  if (
    req.method !== 'GET' ||
    req.socket.remoteAddress !== host ||
    headers.host?.length !== 1 ||
    headers.host[0] !== authority ||
    proof?.length !== 1 ||
    !/^[a-f0-9]{64}$/.test(proof[0]) ||
    !timingSafeEqual(Buffer.from(proof[0]), secret)
  )
    return false;

  if (upgrade) {
    const origin = (req.socket.encrypted ? 'https://' : 'http://') + authority;
    if (headers.origin?.length !== 1 || headers.origin[0] !== origin) return false;
    const protocol = headers['sec-websocket-protocol'];
    return (
      protocol?.length === 1 &&
      ((access && protocol[0] === 'vite-hmr' && req.url === '/__dev/hmr') ||
        (protocol[0] === 'vite-hmr' && /^\/__dev\/hmr\?token=[\w-]+$/.test(req.url)) ||
        (protocol[0] === 'vite-ping' && req.url === '/__dev/hmr'))
    );
  }
  return !headers.origin && (access?.(req.url) || allowed(req.url.split('?', 1)[0]));
}

function handshake() {
  return new Promise((accept, reject) => {
    if (process.stdin.isTTY) return reject();
    let line = '';
    const timeout = setTimeout(reject, 10000);
    let received = false;
    process.stdin.setEncoding('utf8');
    process.stdin.on('data', (chunk) => {
      if (received) return void stop(1);
      line += chunk;
      if (line.length > 32768) return reject();
      if (!line.includes('\n')) return;
      clearTimeout(timeout);
      received = true;
      try {
        const { port, secret, https, cert, key, public: tunnel } = JSON.parse(line);
        line = '';
        if (
          !Number.isInteger(port) ||
          port < 1 ||
          port > 65535 ||
          typeof tunnel !== 'boolean' ||
          typeof secret !== 'string' ||
          !/^[a-f0-9]{64}$/.test(secret) ||
          typeof https !== 'boolean' ||
          (https
            ? typeof cert !== 'string' || !cert || typeof key !== 'string' || !key
            : cert !== null || key !== null || tunnel)
        )
          return reject();
        accept({ port, secret: Buffer.from(secret), https, cert, key, tunnel });
      } catch {
        reject();
      }
    });
  });
}

let vite;
let site;
let access;
async function stop(status) {
  site?.close();
  site?.closeAllConnections();
  setTimeout(() => process.exit(status), 2000).unref();
  try {
    await vite?.close();
  } finally {
    process.exit(status);
  }
}
process.stdin.on('end', () => stop(site ? 0 : 1));
process.stdin.on('error', () => stop(1));
process.on('SIGTERM', () => stop(0));
process.on('SIGINT', () => stop(0));

try {
  const { port, secret, https, cert, key, tunnel } = await handshake();
  // No listener on this server. Even upgrades rejected before parsing must
  // never reach Vite's own WebSocket handler.
  const upgrades = new Server();
  const { config } = await loadConfigFromFile(
    { command: 'serve', mode: 'development', gateway: { port, upgrades } },
    'vite.config.ts',
    process.cwd(),
    'silent',
  );
  if (!config.server.middlewareMode || config.base !== base) throw new Error();
  vite = await createVite({ ...config, configFile: false, envFile: false, logLevel: 'silent' });
  if (tunnel) access = await publicBuilds(vite, config);
  site = https ? createTlsServer({ cert, key }) : new Server();
  site.on('request', (req, res) => {
    if (!authenticate(req, secret)) return res.writeHead(403).end();
    delete req.headers['x-curio-upstream'];
    if (req.url.startsWith(accessBase)) {
      const file = access?.(req.url);
      if (!file) return res.writeHead(404).end();
      return res.writeHead(200, { 'Content-Type': file.type }).end(file.data);
    }
    vite.middlewares(req, res);
  });
  site.on('upgrade', (req, socket, head) => {
    if (!authenticate(req, secret, true)) return socket.destroy();
    delete req.headers['x-curio-upstream'];
    // The backend admits only authenticated public devices on the queryless
    // build channel. Keep Vite's private token off the public page and URL.
    if (access && req.url === '/__dev/hmr' && req.headers['sec-websocket-protocol'] === 'vite-hmr')
      req.url += '?token=' + vite.config.webSocketToken;
    upgrades.emit('upgrade', req, socket, head);
  });
  site.listen(0, host);
  await once(site, 'listening');
  process.stdout.write(JSON.stringify({ port: site.address().port }) + '\n');
} catch {
  await stop(1);
}
