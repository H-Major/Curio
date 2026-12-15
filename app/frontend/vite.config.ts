import type { ClientRequest, IncomingMessage } from 'node:http';
import { readFileSync } from 'node:fs';
import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vite';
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
  const local = ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(
    incoming.socket.remoteAddress ?? '',
  );
  outgoing.setHeader('X-Curio-Remote', local ? '0' : '1');
}

export default defineConfig({
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
  plugins: [vue(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: frontendPort,
    proxy: {
      '/api/v1/ws': {
        target: `ws://127.0.0.1:${backendPort}`,
        ws: true,
        changeOrigin: true,
        configure(proxy) {
          proxy.on('proxyReqWs', attachRemoteHeader);
        },
      },
      '/api': {
        target: `http://127.0.0.1:${backendPort}`,
        changeOrigin: true,
        configure(proxy) {
          proxy.on('proxyReq', attachRemoteHeader);
        },
      },
    },
  },
  build: {
    target: 'es2022',
    sourcemap: false,
  },
});
