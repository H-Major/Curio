import { readFileSync } from 'node:fs';
import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vite';
import { developmentOnly } from './vitePublicDomains';
import { productionReceipt } from './productionReceipt';
import vue from '@vitejs/plugin-vue';
import tailwindcss from '@tailwindcss/vite';

const pkg = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf-8')) as {
  version: string;
};

function parsePort(raw: string | undefined, fallback: number): number {
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed > 0 && parsed <= 65535 ? parsed : fallback;
}

export default defineConfig(({ command }) => ({
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
    __MOCK_WORKSPACE__: command === 'serve',
  },
  plugins: [developmentOnly(), productionReceipt(pkg.version), vue(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: parsePort(process.env.CURIOTREE_FRONTEND_PORT, 5173),
    cors: false,
    fs: { deny: ['.env', '.env.*', '*.{crt,pem,key}', '**/.git/**', '**/public-domains.json'] },
  },
  build: { target: 'es2022', sourcemap: false },
}));
