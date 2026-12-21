// Public development requests without a valid device get the usual login UI,
// but no Vite client, module graph or HMR token. Nothing is written to dist.
import { extname } from 'node:path';
import { parentPort, workerData } from 'node:worker_threads';
import { build } from 'vite';
import vue from '@vitejs/plugin-vue';
import tailwindcss from '@tailwindcss/vite';

const types = new Map([
  ['.html', 'text/html'],
  ['.js', 'text/javascript'],
  ['.css', 'text/css'],
  ['.woff2', 'font/woff2'],
  ['.woff', 'font/woff'],
  ['.ttf', 'font/ttf'],
]);

async function accessFiles({ define, resolve, accessBase }) {
  const workspace = '\0curiotree:enter-workspace';
  const result = await build({
    configFile: false,
    envFile: false,
    logLevel: 'silent',
    base: accessBase,
    define,
    resolve,
    plugins: [
      vue(),
      tailwindcss(),
      {
        name: 'curiotree-public-login',
        // App.vue mounts Workspace only after login/renewal and safe routing.
        // Reload that URL once so FastAPI can check the new HttpOnly cookie.
        resolveDynamicImport(id) {
          if (
            id === './Workspace.vue' ||
            (typeof id === 'string' && id.startsWith('@/components/views/'))
          )
            return workspace;
        },
        load(id) {
          if (id === workspace)
            return 'export default {mounted(){window.location.reload()},render(){return null}}';
        },
        transformIndexHtml: (html) => html.replace('<title>', '<title>开发 · '),
      },
    ],
    build: {
      write: false,
      sourcemap: false,
      target: 'es2022',
      rollupOptions: { output: { inlineDynamicImports: true } },
    },
  });
  const files = new Map();
  for (const asset of result.output) {
    const { fileName } = asset;
    const type = types.get(extname(fileName));
    if (!type) throw new Error('Unsupported access page asset');
    if (asset.type === 'chunk') {
      const modules = Object.keys(asset.modules);
      if (
        !modules.includes(workspace) ||
        modules.some(
          (id) => id.endsWith('/Workspace.vue') || id.includes('/src/components/views/'),
        ) ||
        asset.code.includes('vite-hmr')
      )
        throw new Error('Unexpected workspace or development code in the public login page');
    }
    files.set(accessBase + fileName, {
      type,
      data: asset.type === 'chunk' ? asset.code : asset.source,
    });
  }
  return files;
}

parentPort.postMessage(await accessFiles(workerData));
