// @vitest-environment node
import { createHash } from 'node:crypto';
import { EventEmitter } from 'node:events';
import { mkdtempSync, mkdirSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { build as viteBuild } from 'vite';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fingerprint, prepareBundle } from '../launcherBundle.mjs';
import { sourceWatch, watchBundle } from '../watchBundle.mjs';
import publicAssets from '../publicAssets.json' with { type: 'json' };

const script = 'assets/index-012345ab.js';
const style = 'assets/index-012345ab.css';
const lazy = 'assets/lazy-012345ab.js';
const body = '<head><script src="/' + script + '"></script><link href="/' + style + '"></head>';
const inputs = [
  'src/main.ts',
  'public/favicon.svg',
  'index.html',
  'package.json',
  'pnpm-lock.yaml',
  'vite.config.ts',
  'vitePublicDomains.ts',
  'pageShell.mjs',
  'productionReceipt.ts',
  'publicAssets.json',
  'tsconfig.app.json',
  'build-launcher.mjs',
  'launcherBundle.mjs',
  ...['vite', '@vitejs/plugin-vue', '@tailwindcss/vite', 'tailwindcss'].map(
    (p) => 'node_modules/' + p + '/package.json',
  ),
];
let root;
let sandbox;
let options;

function put(dir, name, value) {
  mkdirSync(join(dir, name, '..'), { recursive: true });
  writeFileSync(join(dir, name), value);
}
function build(_, dir) {
  put(dir, 'index.html', body);
  put(dir, 'favicon.svg', '<svg></svg>');
  put(dir, script, 'const data=1;'.repeat(100));
  put(dir, style, 'body{}');
  put(dir, lazy, 'export default 1;');
  put(
    dir,
    '.vite/manifest.json',
    JSON.stringify({
      'index.html': { isEntry: true, file: script, css: [style], dynamicImports: ['lazy'] },
      lazy: { file: lazy },
    }),
  );
}
beforeEach(() => {
  sandbox = mkdtempSync(join(realpathSync(tmpdir()), 'curio-bundle-'));
  root = join(sandbox, 'frontend');
  for (const name of inputs) put(root, name, 'fixture');
  put(root, 'package.json', '{}');
  options = { root, cache: join(sandbox, 'dist/frontend'), build: vi.fn(build) };
});
afterEach(() => {
  vi.unstubAllEnvs();
  rmSync(sandbox, { recursive: true, force: true });
});

describe('launcher preparation', () => {
  it('watches only page inputs, skips no-ops and version-tags public-only changes', async () => {
    const { ignored } = sourceWatch(root);
    for (const path of ['', 'src', 'src/views/Page.vue', 'public/favicon.svg', 'index.html']) {
      expect(ignored(join(root, path)), path).toBe(false);
    }
    for (const path of [
      'tests',
      'src-backup/app.ts',
      'dist/index.html',
      '../dist',
      'node_modules',
      '.env',
    ]) {
      expect(ignored(join(root, path)), path).toBe(true);
    }
    const first = await prepareBundle(options);
    await expect(prepareBundle({ ...options, currentId: first.id })).resolves.toBeUndefined();
    expect(options.build).toHaveBeenCalledTimes(1);
    put(root, 'src/main.ts', 'comment');
    expect((await prepareBundle(options)).version).toBe(first.version);
    put(root, 'public/favicon.svg', 'new');
    const next = await prepareBundle({
      ...options,
      build(src, dir) {
        build(src, dir);
        put(dir, 'favicon.svg', 'new');
      },
    });
    expect(next.version).not.toBe(first.version);
    expect(next.files.get('index.html').hash).not.toBe(first.files.get('index.html').hash);
    expect((await prepareBundle(options)).version).toBe(next.version);
  });

  it('serializes saves, skips stale results, recovers after failure and cancels on close', async () => {
    const watcher = new EventEmitter();
    const publish = vi.fn();
    const logger = { error: vi.fn() };
    let finish;
    const pending = () => new Promise((resolve) => (finish = resolve));
    const prepare = vi
      .fn()
      .mockImplementationOnce(pending)
      .mockRejectedValueOnce(new Error('invalid source'))
      .mockResolvedValueOnce({ id: 'ready' })
      .mockImplementationOnce(pending);
    const stop = watchBundle({ watcher, config: { logger, root } }, 'original', publish, prepare);
    const save = () => watcher.emit('all', 'change', join(root, 'src/main.ts'));
    const until = (test) => vi.waitFor(test, { timeout: 2500 });
    try {
      save();
      save();
      await until(() => expect(prepare).toHaveBeenCalledTimes(1));
      save();
      save();
      expect(prepare.mock.calls[0][0].signal.aborted).toBe(true);
      finish({ id: 'stale' });
      await until(() => expect(logger.error).toHaveBeenCalledTimes(1));
      expect(publish).not.toHaveBeenCalled();
      save();
      await until(() => expect(publish).toHaveBeenCalledWith({ id: 'ready' }));
      save();
      await until(() => expect(prepare).toHaveBeenCalledTimes(4));
      expect(prepare.mock.calls[3][0].currentId).toBe('ready');
    } finally {
      stop();
    }
    expect(prepare.mock.calls[3][0].signal.aborted).toBe(true);
    finish({ id: 'after-close' });
    await Promise.resolve();
    expect(publish).toHaveBeenCalledTimes(1);
    expect(watcher.listenerCount('all')).toBe(0);
  });

  it('keys only production inputs and ignores machine and proxy settings', () => {
    const id = fingerprint(root);
    vi.stubEnv('CURIO_PORT', '9999');
    vi.stubEnv('CURIO_DATA', 'local-test');
    vi.stubEnv('VITE_USE_MOCK', 'true');
    put(root, 'public-domains.json', 'test');
    expect(fingerprint(root)).toBe(id);
    for (const file of inputs) {
      const original = readFileSync(join(root, file));
      put(root, file, 'updated');
      expect(fingerprint(root), file).not.toBe(id);
      put(root, file, original);
    }
  });
  it('publishes once, repairs missing or altered chunks and never modifies running snapshots', async () => {
    const [first, second] = await Promise.all([prepareBundle(options), prepareBundle(options)]);
    expect(first.reused).toBe(false);
    expect(second.reused).toBe(true);
    expect(options.build).toHaveBeenCalledTimes(1);
    const dir = join(options.cache, first.id);
    rmSync(join(dir, lazy));
    await expect(prepareBundle({ ...options, reuseOnly: true })).rejects.toThrow();
    expect((await prepareBundle(options)).reused).toBe(false);
    put(dir, script, 'broken');
    expect((await prepareBundle(options)).reused).toBe(false);
    expect(first.files.get(script).bytes).toEqual(readFileSync(join(dir, script)));
    put(root, 'src/main.ts', 'version 2');
    const next = await prepareBundle(options);
    expect(next.id).not.toBe(first.id);
    expect(readdirSync(options.cache).sort()).toEqual([first.id, next.id].sort());
  });
  it('recovers from a dead builder and removes partial output even when inputs change', async () => {
    const dir = options.cache;
    put(dir, '.preparing/99999999-abcd', '');
    put(dir, '.build-99999999-dead/file', '');
    await expect(
      prepareBundle({
        ...options,
        build: (src, path) => {
          build(src, path);
          put(src, 'src/main.ts', 'v2');
        },
      }),
    ).rejects.toThrow(/已更新/);
    await expect(
      prepareBundle({
        ...options,
        build: (src, path) => {
          build(src, path);
          rmSync(join(path, lazy));
        },
      }),
    ).rejects.toThrow(/缺少/);
    await expect(
      prepareBundle({
        ...options,
        build: () => {
          throw new Error('build error');
        },
      }),
    ).rejects.toThrow(/build error/);
    expect(readdirSync(dir)).toEqual([]);
  });
});

describe('production receipt for same-origin FastAPI delivery', () => {
  let dir;
  function production(override = {}) {
    return viteBuild({
      root,
      envFile: false,
      logLevel: 'silent',
      configFile: resolve('vite.config.ts'),
      build: { outDir: dir, emptyOutDir: false },
      ...override,
    });
  }

  beforeEach(() => {
    dir = join(sandbox, 'dist/app');
    for (const name of publicAssets)
      put(root, 'public/' + name, readFileSync(resolve('public', name)));
    vi.stubEnv('NODE_ENV', 'production');
    vi.stubEnv('VITE_USE_MOCK', 'false');
    vi.stubEnv('VITE_API_BASE_URL', '');
    put(root, 'index.html', readFileSync(resolve('index.html')));
    put(root, 'src/style.css', 'body { margin: 0 }');
    put(
      root,
      'src/main.ts',
      "import './style.css';" +
        "if (__RUN_MODE__ === 'mock') import('./mock'); else import('./lazy');" +
        "if (__RUN_MODE__ === 'development') import('./dev-only');",
    );
    put(root, 'src/dev-only.ts', "document.title='forbidden-development-marker';");
    put(root, 'src/mock.ts', "document.title='forbidden-mock-marker';");
    put(root, 'src/lazy.ts', "document.title='production-marker';");
    put(root, 'tsconfig.app.json', '{}');
  });

  it('hashes every shipped byte including copied files and dynamic chunks in a custom outDir', async () => {
    await production();
    const receipt = 'curio-build.json';
    const { assets, mock, version } = JSON.parse(readFileSync(join(dir, receipt), 'utf8'));
    expect(version).toBe(JSON.parse(readFileSync(resolve('package.json'), 'utf8')).version);
    const html = readFileSync(join(dir, 'index.html'), 'utf8');
    expect(html).toContain(`<title>Curio·v${version}</title>`);
    const icon = readFileSync(join(dir, 'favicon.svg'), 'base64');
    expect(html).toContain(`data:image/svg+xml;base64,${icon}`);
    expect(html.indexOf('<link rel="stylesheet"')).toBeGreaterThan(html.indexOf('id="startup"'));
    expect(mock).toBe(false);
    expect(readdirSync(dir).sort()).toEqual(
      ['assets', receipt, ...publicAssets, 'index.html'].sort(),
    );
    expect(Object.keys(assets).sort()).toEqual(
      [
        ...publicAssets,
        'index.html',
        ...readdirSync(join(dir, 'assets')).map((name) => 'assets/' + name),
      ].sort(),
    );
    expect(Object.keys(assets).some((name) => name.startsWith('assets/lazy-'))).toBe(true);
    for (const [name, hash] of Object.entries(assets)) {
      const bytes = readFileSync(join(dir, name));
      expect(createHash('sha256').update(bytes).digest('hex')).toBe(hash);
      expect(bytes.toString()).not.toMatch(
        /forbidden-(mock|development)-marker|@vite\/client|vite-hmr/,
      );
    }
  });

  it.each([
    ['VITE_USE_MOCK', 'true'],
    ['VITE_API_BASE_URL', 'https://different.invalid'],
  ])('rejects unsafe production configuration %s', async (name, value) => {
    vi.stubEnv(name, value);
    await expect(production()).rejects.toThrow(/同源 API/);
  });

  it('rejects nonproduction modes and injected client mode overrides', async () => {
    await expect(production({ mode: 'development' })).rejects.toThrow(/生产模式/);
    for (const mode of ['mock', 'development'])
      await expect(production({ define: { __RUN_MODE__: JSON.stringify(mode) } })).rejects.toThrow(
        /同源 API/,
      );
  });

  it('refuses to publish unexpected output or extra public files', async () => {
    put(root, 'public/.credentials', 'must not publish');
    await expect(production()).rejects.toThrow(/意外文件/);
  });
});
