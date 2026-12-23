// Build in a separate worker so Vue's descriptor cache never touches local HMR.
import { createHash } from 'node:crypto';
import { extname } from 'node:path';
import { parentPort, workerData } from 'node:worker_threads';
import { build } from 'vite';
import vue from '@vitejs/plugin-vue';
import tailwindcss from '@tailwindcss/vite';

const { define, resolve, accessBase, build: options } = workerData;
const types = new Map([
  ['.html', 'text/html'],
  ['.js', 'text/javascript'],
  ['.css', 'text/css'],
  ['.woff2', 'font/woff2'],
  ['.woff', 'font/woff'],
  ['.ttf', 'font/ttf'],
  ['.svg', 'image/svg+xml'],
  ['.png', 'image/png'],
  ['.webp', 'image/webp'],
  ['.jpg', 'image/jpeg'],
  ['.wasm', 'application/wasm'],
]);

const { output } = await build({
  configFile: false,
  envFile: false,
  logLevel: 'silent',
  base: accessBase,
  define,
  resolve,
  plugins: [vue(), tailwindcss()],
  build: { ...options, write: false },
});

const files = new Map();
const digest = createHash('sha256');
for (const asset of output) {
  const { fileName } = asset;
  const type = types.get(extname(fileName));
  if (!type || (fileName !== 'index.html' && !fileName.startsWith('assets/')))
    throw new Error('Unsupported public bundle asset');
  const data = asset.type === 'chunk' ? asset.code : asset.source;
  digest.update(fileName).update(data);
  files.set(accessBase + fileName, { type, data });
}
const version = digest.digest('hex');
const page = files.get(accessBase + 'index.html');
// This worker builds without vite.config.ts and its HTML transforms.
page.data = page.data
  .replace('<title>Curio</title>', `<title>Curio·v${JSON.parse(define.__APP_VERSION__)}</title>`)
  .replace('</head>', `<meta name="curio-bundle" content="${version}"></head>`);
parentPort.postMessage({ files, version });
