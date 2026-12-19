import { extname } from 'node:path';
import { clearInterval, setInterval } from 'node:timers';
import { gzipSync } from 'node:zlib';
import { watchBundle } from './watchBundle.mjs';

const mimeTypes = new Map([
  ['.html', 'text/html; charset=utf-8'],
  ['.js', 'text/javascript; charset=utf-8'],
  ['.css', 'text/css; charset=utf-8'],
  ['.svg', 'image/svg+xml'],
  ['.png', 'image/png'],
  ['.webp', 'image/webp'],
  ['.ico', 'image/x-icon'],
  ['.woff', 'font/woff'],
  ['.woff2', 'font/woff2'],
  ['.ttf', 'font/ttf'],
]);

const pagePath = /^\/(?:projects\/[^/]+\/?|trees\/[^/]+\/branches\/[^/]+\/?)?$/;
const businessSocket = /^\/api\/v1\/ws(?:\?|$)/;

function allowsGzip(header) {
  return header?.split(',').some((token) => {
    const [name, quality] = token.trim().split(/\s*;\s*q=/i);
    return name.toLowerCase() === 'gzip' && (quality === undefined || Number(quality) > 0);
  });
}

export function serveBundle(bundle) {
  let stop;
  return {
    name: 'curiotree-verified-bundle',
    enforce: 'post',
    closeBundle() {
      // Vite awaits this hook on SIGTERM, including child exit and lock release.
      return stop?.();
    },
    transformIndexHtml() {
      // Only the startup fallback passes through Vite's HTML pipeline. Give it
      // the same safe transition to a verified build as any other open tab.
      return [{ tag: 'meta', attrs: { name: 'curiotree-bundle', content: 'pending' } }];
    },
    configureServer(server) {
      const { config, middlewares, httpServer } = server;
      const proxy = config.server.proxy;
      const guard = config.plugins.find((p) => p.name === 'curiotree-public-domains');
      if (!guard?.api?.track || !proxy?.['/api'] || !proxy['/api/v1/ws']?.ws || !httpServer) {
        throw new Error('前端缺少域名检查或同源代理，已停止启动');
      }
      const clients = new Set();
      let previous;
      function broadcast(message) {
        for (const res of clients) {
          if (res.writableNeedDrain) res.destroy();
          else res.write(message);
        }
      }
      const heartbeat = setInterval(() => broadcast(': keep-alive\n\n'), 25_000);
      heartbeat.unref();
      stop = watchBundle(server, bundle?.id, (next) => {
        if (next.version === bundle?.version) return;
        if (!bundle) config.server.hmr = false;
        previous = bundle?.files;
        bundle = next;
        config.logger.info('前端构建已更新，正在通知页面刷新。');
        broadcast(`data: ${bundle.version}\n\n`);
      });
      httpServer.once('close', () => {
        clearInterval(heartbeat);
        for (const res of clients) res.end();
      });
      httpServer.prependListener('upgrade', (req, socket) => {
        if (bundle && !businessSocket.test(req.url)) socket.destroy();
      });
      // Registered after the live Host check, before Vite's dev server middlewares.
      middlewares.use((req, res, next) => {
        const path = req.url.split('?', 1)[0];
        if (path === '/api' || path.startsWith('/api/')) return next();
        if (path === '/__curiotree/updates') {
          if (req.method !== 'GET') {
            res.writeHead(405, { Allow: 'GET' }).end();
            return;
          }
          res.writeHead(200, {
            'Content-Type': 'text/event-stream; charset=utf-8',
            'Cache-Control': 'no-store, no-transform',
            'X-Accel-Buffering': 'no',
          });
          clients.add(res);
          const untrack = guard.api.track(req, () => res.end());
          res.once('close', () => {
            untrack();
            clients.delete(res);
          });
          res.write(bundle ? `retry: 5000\ndata: ${bundle.version}\n\n` : 'retry: 5000\n\n');
          return;
        }
        if (!bundle) return next();
        if (req.method !== 'GET' && req.method !== 'HEAD') {
          res.writeHead(405, { Allow: 'GET, HEAD' }).end();
          return;
        }
        const name = pagePath.test(path) ? 'index.html' : path.slice(1);
        const mime = mimeTypes.get(extname(name));
        const immutable = /^assets\/[^/]+-[\w$-]{8,}\.[a-z0-9]+$/i.test(name);
        const file = bundle.files.get(name) ?? (immutable && previous?.get(name));
        if (
          !path.startsWith('/') ||
          !file ||
          !mime ||
          name.startsWith('.') ||
          name.includes('/.') ||
          (name.endsWith('.html') && name !== 'index.html')
        ) {
          res.writeHead(404, { 'Cache-Control': 'no-store' }).end('Not Found');
          return;
        }
        const tag = 'W/"' + file.hash + '"';
        res.setHeader('X-Content-Type-Options', 'nosniff');
        res.setHeader(
          'Cache-Control',
          immutable ? 'public, max-age=31536000, immutable' : 'no-cache',
        );
        res.setHeader('Content-Type', mime);
        res.setHeader('Vary', 'Accept-Encoding');
        res.setHeader('ETag', tag);
        if (req.headers['if-none-match']?.split(/,\s*/).includes(tag)) {
          res.writeHead(304).end();
          return;
        }
        let bytes = file.bytes;
        if (
          bytes.length > 1024 &&
          !mime.startsWith('font/') &&
          allowsGzip(req.headers['accept-encoding'])
        ) {
          bytes = file.gzip ??= gzipSync(bytes, { level: 4 });
          res.setHeader('Content-Encoding', 'gzip');
        }
        res.setHeader('Content-Length', bytes.length);
        res.end(req.method === 'HEAD' ? undefined : bytes);
      });
    },
  };
}
