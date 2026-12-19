import type { ClientRequest, IncomingMessage, ServerResponse } from 'node:http';
import { readFileSync } from 'node:fs';
import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vite';
import { publicDomains, publicHosts } from './vitePublicDomains';
import vue from '@vitejs/plugin-vue';
import tailwindcss from '@tailwindcss/vite';

const pkg = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf-8')) as {
  version: string;
};

function parsePort(raw: string | undefined, fallback: number): number {
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed > 0 && parsed <= 65535 ? parsed : fallback;
}

const backendPort = parsePort(process.env.CURIOTREE_PORT, 8000);
const frontendPort = parsePort(process.env.CURIOTREE_FRONTEND_PORT, 5173);

function attachRemoteHeader(outgoing: ClientRequest, incoming: IncomingMessage) {
  const domain = publicHosts.get(incoming);
  if (domain) outgoing.setHeader('Host', domain);
  const local =
    !domain &&
    ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(incoming.socket.remoteAddress ?? '');
  outgoing.setHeader('X-Curio-Remote', local ? '0' : '1');
}

const hopByHopHeaders = [
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'proxy-connection',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
];

function forwardApiResponse(upstream: IncomingMessage, req: IncomingMessage, res: ServerResponse) {
  if (res.destroyed) {
    upstream.destroy();
    return;
  }

  // Connection can name additional hop-by-hop fields (RFC 9110 §7.6.1).
  const headers = { ...upstream.headers };
  for (const name of headers.connection?.split(',') ?? []) {
    delete headers[name.trim().toLowerCase()];
  }
  for (const name of hopByHopHeaders) delete headers[name];

  // Node chooses framing and persistence for the client. Never reuse a truncated response.
  if (req.httpVersion === '1.0') res.shouldKeepAlive = false;
  res.writeHead(upstream.statusCode ?? 502, upstream.statusMessage, headers);
  upstream.once('error', () => res.destroy());
  upstream.pipe(res);
}

export default defineConfig({
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
  plugins: [
    publicDomains(),
    vue(),
    tailwindcss(),
    {
      name: 'curiotree-http-keep-alive',
      configureServer({ httpServer }) {
        if (httpServer && 'keepAliveTimeout' in httpServer) httpServer.keepAliveTimeout = 60_000;
      },
    },
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: frontendPort,
    // Keep Vite 6's defaults when adding the host-only settings file.
    fs: { deny: ['.env', '.env.*', '*.{crt,pem}', '**/.git/**', '**/public-domains.json'] },
    proxy: {
      '/api/v1/ws': {
        target: `ws://127.0.0.1:${backendPort}`,
        ws: true,
        // Node still calls other upgrade listeners after the host guard rejects a socket.
        bypass: (req) => (req.socket.destroyed ? false : undefined),
        changeOrigin: true,
        configure(proxy) {
          proxy.on('proxyReq', attachRemoteHeader);
          proxy.on('proxyReqWs', attachRemoteHeader);
        },
      },
      '/api': {
        target: `http://127.0.0.1:${backendPort}`,
        changeOrigin: true,
        // http-proxy would otherwise recreate Connection after the proxyRes hook.
        selfHandleResponse: true,
        configure(proxy) {
          proxy.on('proxyReq', attachRemoteHeader);
          proxy.on('proxyRes', forwardApiResponse);
        },
      },
    },
  },
  build: {
    target: 'es2022',
    sourcemap: false,
  },
});
