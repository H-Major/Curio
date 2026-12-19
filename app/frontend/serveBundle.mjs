import { extname } from 'node:path';
import { gzipSync } from 'node:zlib';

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

export function serveBundle(files) {
  return {
    name: 'curiotree-verified-bundle',
    enforce: 'post',
    configureServer({ config, middlewares, httpServer }) {
      const proxy = config.server.proxy;
      if (
        !config.plugins.some((p) => p.name === 'curiotree-public-domains') ||
        !proxy?.['/api'] ||
        !proxy['/api/v1/ws']?.ws ||
        !httpServer
      ) {
        throw new Error('前端缺少域名检查或同源代理，已停止启动');
      }
      if (!files) return; // The fallback must have exactly the same Host and proxy checks.
      httpServer.prependListener('upgrade', (req, socket) => {
        if (!businessSocket.test(req.url)) socket.destroy();
      });
      // Registered after the live Host check, before Vite's dev server middlewares.
      middlewares.use((req, res, next) => {
        const path = req.url.split('?', 1)[0];
        if (path === '/api' || path.startsWith('/api/')) return next();
        if (req.method !== 'GET' && req.method !== 'HEAD') {
          res.writeHead(405, { Allow: 'GET, HEAD' }).end();
          return;
        }
        const name = pagePath.test(path) ? 'index.html' : path.slice(1);
        const mime = mimeTypes.get(extname(name));
        const file = files.get(name);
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
        const immutable = /^assets\/[^/]+-[\w$-]{8,}\.[a-z0-9]+$/i.test(name);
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
