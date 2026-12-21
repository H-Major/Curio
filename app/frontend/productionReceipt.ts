import { createHash } from 'node:crypto';
import { lstatSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import type { Plugin } from 'vite';
import publicAssets from './publicAssets.json' with { type: 'json' };

const receipt = 'curiotree-build.json';

// Hash final emitted bytes (including copied public assets), never the source inputs.
// Do not bless stale files in a reused output directory.
export function productionReceipt(version: string): Plugin {
  let root: string;
  return {
    name: 'curiotree-production-receipt',
    apply: 'build',
    enforce: 'post',
    configResolved(config) {
      root = config.root;
      if (
        !config.isProduction ||
        config.define?.__RUN_MODE__ !== JSON.stringify('production') ||
        config.base !== '/' ||
        config.build.sourcemap ||
        config.env.VITE_API_BASE_URL ||
        ![undefined, 'false', '0'].includes(config.env.VITE_USE_MOCK)
      ) {
        throw new Error('生产构建要求同源 API 和 VITE_USE_MOCK=false。');
      }
    },
    writeBundle: {
      order: 'post',
      sequential: true,
      handler(options, bundle) {
        if (!options.dir) throw new Error('缺少前端构建目录');
        const dir = resolve(root, options.dir);
        const expected = new Set([...Object.keys(bundle), ...publicAssets]);
        const assets: Record<string, string> = {};
        for (const name of readdirSync(dir, { recursive: true, encoding: 'utf8' }).sort()) {
          const file = join(dir, name);
          const stat = lstatSync(file);
          if (stat.isDirectory()) continue;
          const key = name.replaceAll('\\', '/');
          if (!stat.isFile() || stat.nlink !== 1 || !expected.delete(key))
            throw new Error('构建目录含意外文件');
          assets[key] = createHash('sha256').update(readFileSync(file)).digest('hex');
        }
        if (expected.size || !assets['index.html']) throw new Error('前端构建不完整');
        writeFileSync(join(dir, receipt), JSON.stringify({ version, mock: false, assets }), {
          flag: 'wx',
        });
      },
    },
  };
}
