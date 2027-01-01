import process from 'node:process';
// All targets are production-only. The station serves the portal, and each
// installed host carries the matching relative-URL, mountable workspace.
import { build } from 'vite';
import { readFileSync, writeFileSync, statSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { resolve, extname } from 'node:path';
import vue from '@vitejs/plugin-vue';
import tailwind from '@tailwindcss/vite';
import { pageShell } from './pageShell.mjs';

const version = JSON.parse(readFileSync('package.json', 'utf8')).version;
const target = process.argv[2];
if (!['mount', 'portal', 'intro'].includes(target)) throw new Error('未知构建目标');
const mount = target === 'mount';
const intro = target === 'intro';
const outDir = intro ? process.argv[3] : mount ? 'portal-mount' : 'portal-dist';
const introId = process.argv[4];
if (intro && (!outDir || !/^[a-f0-9]{16}$/.test(introId))) throw new Error('缺少介绍页发布参数');
const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex');
const mime = {
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
};
const projection = mount
  ? JSON.parse(readFileSync('../remote/protocol/projection.json', 'utf8'))
  : undefined;
const projectionId = mount ? sha256(readFileSync('../remote/protocol/projection.json')) : undefined;
await build({
  configFile: false,
  mode: 'production',
  base: intro ? `/intro/${introId}/` : mount ? './' : '/',
  publicDir: mount ? false : 'public',
  resolve: { alias: { '/favicon.svg': resolve('public/favicon.svg'), '@': resolve('src') } },
  define: { __APP_VERSION__: JSON.stringify(version), __RUN_MODE__: JSON.stringify('production') },
  plugins: [
    vue(),
    tailwind(),
    pageShell(version),
    intro && {
      name: 'curio-intro-preload',
      // Start the matching layout alongside the entry, before Vue runs.
      transformIndexHtml(_, { bundle }) {
        const tags = [];
        for (const chunk of Object.values(bundle)) {
          if (chunk.type !== 'chunk' || !chunk.isDynamicEntry) continue;
          // 预加载只能按媒体特征估计，最终选择由 IntroductionPage 按设备决定。
          const media = {
            MobileIntro: '(width < 640px) and (pointer: coarse)',
            DesktopIntro: '(width >= 640px), (pointer: fine)',
          }[chunk.name];
          if (!media) continue;
          const files = [chunk.fileName, ...chunk.viteMetadata.importedCss];
          for (const file of files) {
            tags.push({
              tag: 'link',
              attrs: {
                rel: 'preload',
                as: file.endsWith('.css') ? 'style' : 'script',
                crossorigin: true,
                media,
                href: `/intro/${introId}/${file}`,
              },
            });
          }
        }
        return tags;
      },
    },
    {
      name: 'curio-portal',
      transformIndexHtml: {
        order: 'pre',
        handler: (html) =>
          html
            .replace('/src/main.ts', intro ? '/src/remote/intro.ts' : '/src/remote/portal.ts')
            .replace('<head>', '<head><meta name="referrer" content="no-referrer">'),
      },
      writeBundle(options, bundle) {
        if (!mount) return;
        const entry = Object.values(bundle).find(
          (item) => item.type === 'chunk' && item.isEntry,
        )?.fileName;
        const assets = Object.keys(bundle)
          .sort()
          .map((path) => {
            if (!/^assets\/[a-zA-Z0-9_.-]+$/.test(path)) throw new Error('兼容包资源路径不合法');
            return {
              path,
              mime: mime[extname(path)] ?? 'application/octet-stream',
              size: statSync(resolve(outDir, path)).size,
            };
          });
        const styles = assets.filter((a) => a.mime === 'text/css').map((a) => a.path);
        if (!entry || !styles.length || !projection.api_protocol_major)
          throw new Error('兼容包不完整');
        const manifest = {
          mount: 1,
          projection_id: projectionId,
          api_protocol_major: projection.api_protocol_major,
          entry,
          styles,
          assets,
        };
        writeFileSync(
          resolve(outDir, 'manifest.json'),
          JSON.stringify({ ...manifest, build_id: sha256(JSON.stringify(manifest)) }),
        );
      },
    },
  ],
  build: {
    outDir,
    emptyOutDir: !intro,
    sourcemap: false,
    cssCodeSplit: !mount,
    target: 'es2022',
    rollupOptions: mount
      ? {
          input: resolve('src/remote/compatibility.ts'),
          preserveEntrySignatures: 'strict',
          output: {
            entryFileNames: 'assets/mount-[hash].js',
            format: 'es',
            experimentalMinChunkSize: 60000,
          },
        }
      : { output: { experimentalMinChunkSize: 60000 } },
  },
});
