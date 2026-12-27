import { readFileSync } from 'node:fs';
import type { Server } from 'node:http';
import { relative } from 'node:path';
import { fileURLToPath, URL } from 'node:url';
import { defineConfig, type ConfigEnv, type Plugin, type ServerOptions } from 'vite';
import { mockOnly } from './vitePublicDomains';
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

// Only development.mjs supplies this in-memory server. CLI --mode and environment
// variables cannot turn the independent Mock server into a real client.
interface Launcher extends ConfigEnv {
  gateway?: { port: number; upgrades: Server };
}

// Vite 6 uses one clientPort for every origin. Supply the actual page port
// before its client injection, always truthy to prevent a direct-port retry.
function sameOriginHmr(): Plugin {
  return {
    name: 'curio-same-origin-hmr',
    enforce: 'pre',
    transform(code, id) {
      if (!id.endsWith('/vite/dist/client/client.mjs')) return;
      if (!code.includes('__HMR_PORT__')) throw new Error('请检查 Vite 客户端端口配置。');
      return code.replace(
        '__HMR_PORT__',
        'Number(location.port || (location.protocol === "https:" ? 443 : 80))',
      );
    },
  };
}

function privateServer({ port, upgrades }: NonNullable<Launcher['gateway']>): ServerOptions {
  return {
    middlewareMode: true,
    strictPort: true,
    hmr: { server: upgrades, path: 'hmr', clientPort: port },
    watch: {
      followSymlinks: false,
      ignored(file) {
        const path = relative(process.cwd(), file).replaceAll('\\', '/');
        return !!path && !/^(?:src|public)(?:\/|$)|^index\.html$/.test(path);
      },
    },
    fs: { strict: true, allow: ['src', 'index.html', 'public', 'node_modules'] },
  };
}

export default defineConfig(({ command, mode, gateway }: Launcher) => {
  if (command === 'build' && (mode !== 'production' || gateway))
    throw new Error('仅支持生产模式构建。');
  const runMode: RunMode = command === 'build' ? 'production' : gateway ? 'development' : 'mock';
  const server = gateway ? privateServer(gateway) : {};
  return {
    base: gateway ? '/__dev/' : '/',
    cacheDir: gateway ? 'node_modules/.vite-dev' : undefined,
    appType: gateway ? 'mpa' : 'spa',
    define: {
      __APP_VERSION__: JSON.stringify(pkg.version),
      __RUN_MODE__: JSON.stringify(runMode),
    },
    plugins: [
      !gateway && mockOnly(),
      gateway && sameOriginHmr(),
      {
        name: 'curio-page-title',
        transformIndexHtml: (html) =>
          html.replace('<title>Curio</title>', `<title>Curio·v${pkg.version}</title>`),
      },
      productionReceipt(pkg.version),
      vue(),
      tailwindcss(),
    ],
    resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
    server: {
      host: '127.0.0.1',
      port: parsePort(process.env.CURIO_FRONTEND_PORT, 5173),
      cors: false,
      ...server,
      fs: {
        ...server.fs,
        deny: ['.env', '.env.*', '*.{crt,pem,key}', '**/.git/**', '**/public-domains.json'],
      },
    },
    build: {
      target: 'es2022',
      sourcemap: false,
      // Shared icons and controls otherwise create a queue of tiny requests
      // ahead of the session check on HTTP/1.1 tunnels. Keep route splitting.
      rollupOptions: { output: { experimentalMinChunkSize: 60_000 } },
    },
  };
});
