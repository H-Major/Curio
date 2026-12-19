// This process is isolated from the running proxy and has no local Vite env files.
import process from 'node:process';
import { build } from 'vite';

await build({
  envFile: false,
  mode: 'production',
  logLevel: 'error',
  build: { outDir: process.argv[2], emptyOutDir: true, manifest: true },
  plugins: [
    {
      name: 'curiotree-launcher-build',
      configResolved(config) {
        if (
          !config.isProduction ||
          config.env.VITE_USE_MOCK !== 'false' ||
          config.env.VITE_API_BASE_URL !== ''
        )
          throw new Error('前端构建必须使用真实服务和同源 API');
      },
      // Let the HTML shell paint while CSS is in flight. Deferred modules still wait for CSS.
      transformIndexHtml: {
        order: 'post',
        handler(html) {
          const styles = [];
          const page = html.replace(/<link rel="stylesheet"[^>]*>/g, (tag) => {
            styles.push(tag);
            return '';
          });
          return page.replace('</body>', styles.join('\n') + '\n</body>');
        },
      },
    },
  ],
});
