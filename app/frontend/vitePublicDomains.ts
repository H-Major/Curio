import { lstatSync, readFileSync, unwatchFile, watchFile } from 'node:fs';
import type { IncomingMessage } from 'node:http';
import { isIP } from 'node:net';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { Plugin } from 'vite';
import { isPublicDomain, maxPublicDomains } from './src/lib/publicDomains';

// Match Settings.data (platformdirs.user_data_path) and the launcher's backend cwd.
function dataDirectory() {
  const data = process.env.CURIOTREE_DATA;
  if (data) return resolve(fileURLToPath(new URL('../backend/', import.meta.url)), data);
  if (process.platform === 'win32') {
    return join(
      process.env.LOCALAPPDATA || join(homedir(), 'AppData/Local'),
      'CurioTree/CurioTree',
    );
  }
  if (process.platform === 'darwin')
    return join(homedir(), 'Library/Application Support/CurioTree');
  return join(process.env.XDG_DATA_HOME || join(homedir(), '.local/share'), 'CurioTree');
}

function readDomains(file: string): string[] {
  try {
    const stat = lstatSync(file);
    if (!stat.isFile() || stat.size > 16384) return [];
    const config = JSON.parse(readFileSync(file, 'utf8'));
    const domains = config.domains;
    if (
      Object.keys(config).length === 1 &&
      Array.isArray(domains) &&
      domains.length <= maxPublicDomains &&
      domains.every(isPublicDomain) &&
      new Set(domains).size === domains.length
    )
      return domains;
  } catch {
    // Missing or invalid host settings must leave only local/LAN access.
  }
  return [];
}

export const publicHosts = new WeakMap<IncomingMessage, string>();

export function publicDomains(): Plugin {
  const file = join(dataDirectory(), 'public-domains.json');
  const hosts: string[] = [];
  function refreshHosts() {
    hosts.splice(0, hosts.length, ...readDomains(file));
    return hosts;
  }
  // FastAPI owns the business sockets. Track only public HMR and launcher streams here.
  const connections = new Map<() => void, string>();
  function revokeRemoved() {
    const domains = refreshHosts();
    for (const [close, name] of connections) {
      if (!domains.includes(name)) close();
    }
  }
  function track(req: IncomingMessage, close: () => void) {
    const name = publicHosts.get(req);
    if (name) {
      connections.set(close, name);
      if (connections.size === 1)
        watchFile(file, { interval: 500, persistent: false }, revokeRemoved);
    }
    return () => {
      if (connections.delete(close) && !connections.size) unwatchFile(file, revokeRemoved);
    };
  }
  return {
    name: 'curiotree-public-domains',
    api: { track },
    apply: 'serve',
    configureServer({ config, middlewares, httpServer, ws }) {
      config.server.allowedHosts = refreshHosts();

      ws.on('connection', (socket, req) => {
        socket.once(
          'close',
          track(req, () => socket.close(1008)),
        );
      });

      // Vite caches successful Host checks. Recheck public requests before that
      // cache and before WebSocket upgrades, which skip Connect middleware.
      function allowed(req: IncomingMessage) {
        const host = req.headers.host?.toLowerCase();
        if (!host) return false;
        const name = host.replace(/:\d+$/, '');
        if (
          isIP(name.replace(/^\[(.*)\]$/, '$1')) ||
          name === 'localhost' ||
          name.endsWith('.localhost')
        ) {
          // A tunnel configured to overwrite Host must not look like a local browser.
          return !req.headers['cf-connecting-ip'];
        }
        if (host !== name && host !== name + ':443') return false;
        const domains = refreshHosts();
        if (!domains.includes(name)) return false;
        const proto = req.headers['x-forwarded-proto'];
        if (proto && proto !== 'https') return false;
        req.headers.host = name;
        publicHosts.set(req, name);
        return true;
      }

      middlewares.use((req, res, next) => {
        if (allowed(req)) return next();
        res.writeHead(403).end('Host not allowed');
      });
      httpServer?.prependListener('upgrade', (req, socket) => {
        if (!allowed(req)) socket.destroy();
      });
    },
  };
}
