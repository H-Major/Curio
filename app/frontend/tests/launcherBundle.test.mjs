// @vitest-environment node
import { EventEmitter, once } from 'node:events';
import { mkdtempSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { request, createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { buffer } from 'node:stream/consumers';
import { gunzipSync } from 'node:zlib';
import { createServer as createViteServer } from 'vite';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fingerprint, prepareBundle } from '../launcherBundle.mjs';
import { serveBundle } from '../serveBundle.mjs';
import { sourceWatch, watchBundle } from '../watchBundle.mjs';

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
  sandbox = mkdtempSync(join(tmpdir(), 'curio-bundle-'));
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
    vi.stubEnv('CURIOTREE_PORT', '9999');
    vi.stubEnv('CURIOTREE_DATA', 'local-test');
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

describe('guarded production resources', () => {
  it('checks Host on every request, serves only public resources and keeps same-origin API and WS', async () => {
    const host = '127.0.0.1';
    const domain = 'chat.example.org';
    const setHosts = (domains) => put(root, 'public-domains.json', JSON.stringify({ domains }));
    const backend = createServer((req, res) => {
      res.setHeader('Set-Cookie', 'session=test; HttpOnly');
      res.end(req.headers.host + ' ' + req.headers['x-curio-remote'] + ' ' + req.url);
    });
    const upgrades = [];
    backend.on('upgrade', (req, socket) => {
      upgrades.push(req.headers.host);
      socket.end('HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n');
    });
    backend.listen(0, host);
    await once(backend, 'listening');
    vi.stubEnv('CURIOTREE_PORT', String(backend.address().port));
    vi.stubEnv('CURIOTREE_DATA', root);
    const bundle = await prepareBundle(options);
    const { files, version } = bundle;
    const vite = await createViteServer({
      root,
      configFile: resolve('vite.config.ts'),
      appType: 'custom',
      plugins: [serveBundle(bundle)],
      server: { hmr: false, watch: sourceWatch(root) },
      optimizeDeps: { noDiscovery: true },
    });
    try {
      const server = vite.httpServer;
      server.listen(0, host);
      await once(server, 'listening');
      const get = async (path, headers = {}, method = 'GET') => {
        const req = request({
          host,
          port: server.address().port,
          method,
          path,
          agent: headers.Upgrade ? false : undefined,
          headers: { Host: domain, ...headers },
        });
        req.end();
        const [res] = await once(req, 'response');
        return { status: res.statusCode, headers: res.headers, body: await buffer(res) };
      };
      const upgrade = () => get('/api/v1/ws', { Connection: 'Upgrade', Upgrade: 'websocket' });
      expect((await get('/')).status).toBe(403);
      const updates = '/__curiotree/updates';
      expect((await get(updates)).status).toBe(403);
      setHosts([domain]);
      expect((await get(updates, {}, 'POST')).status).toBe(405);
      const events = request({
        host,
        port: server.address().port,
        path: updates,
        headers: { Host: domain },
      });
      events.end();
      const [stream] = await once(events, 'response');
      expect(stream.headers['content-type']).toContain('text/event-stream');
      expect(stream.headers['cache-control']).toContain('no-store');
      expect(stream.headers['x-accel-buffering']).toBe('no');
      const [first] = await once(stream, 'data');
      expect(first.toString()).toBe(`retry: 5000\ndata: ${version}\n\n`);
      for (const path of ['/', '/projects/example', '/trees/t/branches/b?draft=d']) {
        const res = await get(path);
        expect(res.body.toString()).toBe(
          body.replace('<head>', `<head><meta name="curiotree-bundle" content="${version}">`),
        );
        expect(res.headers['cache-control']).toBe('no-cache');
        expect((await get(path, { 'If-None-Match': res.headers.etag })).status).toBe(304);
        expect((await get(path, {}, 'HEAD')).body.length).toBe(0);
      }
      expect((await get('/', {}, 'POST')).status).toBe(405);
      const asset = await get('/' + script, { 'Accept-Encoding': 'gzip' });
      expect(asset.headers['cache-control']).toContain('immutable');
      expect(asset.headers['content-type']).toContain('javascript');
      expect(gunzipSync(asset.body)).toEqual(files.get(script).bytes);
      expect((await get('/' + style)).headers['content-type']).toContain('text/css');
      expect((await get('/favicon.svg')).headers['cache-control']).toBe('no-cache');
      for (const path of [
        '/apiary',
        '/src/main.ts',
        '/@vite/client',
        '/assets/unknown.js',
        '/.curiotree.json',
        '/.vite/manifest.json',
        '/../vite.config.ts',
        '/public-domains.json',
        '/.env',
      ]) {
        expect((await get(path)).status, path).toBe(404);
      }
      const api = await get('/api/v1/settings', { 'X-Curio-Remote': '0' });
      expect(api.body.toString()).toBe(domain + ' 1 /api/v1/settings');
      expect(api.headers['set-cookie']).toEqual(['session=test; HttpOnly']);
      expect(api.headers['cache-control']).toBeUndefined();
      await upgrade();
      // Simulate a second launcher winning publication during the debounce.
      const update = once(stream, 'data');
      put(root, 'src/main.ts', 'changed');
      const next = await prepareBundle({
        ...options,
        build(src, dir) {
          build(src, dir);
          put(dir, 'index.html', body + 'updated');
          rmSync(join(dir, lazy));
          const newer = 'assets/lazy-abcdef12.js';
          put(dir, newer, 'export default 2;');
          const manifest = '.vite/manifest.json';
          put(dir, manifest, readFileSync(join(dir, manifest), 'utf8').replace(lazy, newer));
        },
      });
      expect((await update)[0].toString()).toBe(`data: ${next.version}\n\n`);
      expect((await get('/')).body.toString()).toContain(next.version);
      expect((await get('/' + lazy)).body.toString()).toBe('export default 1;');
      expect((await get('/src/main.ts')).status).toBe(404);
      const revoked = once(stream, 'end');
      setHosts([]);
      await revoked;
      expect((await get(updates)).status).toBe(403);
      expect((await get('/' + script, { 'If-None-Match': asset.headers.etag })).status).toBe(403);
      expect((await get('/')).status).toBe(403);
      expect((await get('/api/v1/settings')).status).toBe(403);
      await expect(upgrade()).rejects.toMatchObject({ code: 'ECONNRESET' });
      expect(upgrades).toEqual([domain]);
    } finally {
      await vite.close();
      backend.close();
    }
  });
});
