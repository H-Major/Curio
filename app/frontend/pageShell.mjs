import { readFileSync } from 'node:fs';
import { URL } from 'node:url';

/**
 * @param {string} version
 * @returns {import('vite').Plugin}
 */
export function pageShell(version) {
  return {
    name: 'curio-page-shell',
    transformIndexHtml: {
      order: 'post',
      handler(html) {
        const icon = readFileSync(new URL('./public/favicon.svg', import.meta.url), 'base64');
        // Let the shell paint while CSS is in flight. Deferred modules still wait for CSS.
        const styles = [];
        const page = html.replace(/<link rel="stylesheet"[^>]*>/g, (tag) => {
          styles.push(tag);
          return '';
        });
        return page
          .replace('<title>Curio</title>', `<title>Curio·v${version}</title>`)
          .replace('__CURIO_ICON__', icon)
          .replace('</body>', styles.join('\n') + '\n</body>');
      },
    },
  };
}
