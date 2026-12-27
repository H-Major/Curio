// @vitest-environment node
import { once } from 'node:events';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { Agent, createServer, request, type IncomingMessage } from 'node:http';
import type { AddressInfo } from 'node:net';
import { text } from 'node:stream/consumers';
import { createServer as createViteServer, preview, type ViteDevServer } from 'vite';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

describe('isolated Vite development entry', () => {
  const host = '127.0.0.1';
  const data = mkdtempSync(join(tmpdir(), 'curio-vite-'));
  let agent: Agent;
  beforeEach(() => {
    // Reuse connections within a case without queuing behind an earlier timeout.
    agent = new Agent({ keepAlive: true, maxSockets: 1 });
    return () => agent.destroy();
  });
  const received = vi.fn();
  const backend = createServer((req, res) => {
    received(req.url);
    res.end('unexpected upstream request');
  });
  let vite: ViteDevServer;
  let port: number;

  beforeAll(async () => {
    vi.stubEnv('CURIO_DATA', data);
    backend.on('upgrade', (req, socket) => {
      received(req.url);
      socket.end();
    });
    backend.listen(0, host);
    await once(backend, 'listening');
    vi.stubEnv('CURIO_PORT', String((backend.address() as AddressInfo).port));
    vite = await createViteServer({
      server: { hmr: false, watch: null, preTransformRequests: false },
      optimizeDeps: { noDiscovery: true },
    });
    const server = vite.httpServer!;
    server.listen(0, host);
    await once(server, 'listening');
    port = (server.address() as AddressInfo).port;
  });

  afterAll(async () => {
    await vite?.close();
    backend.close();
    rmSync(data, { recursive: true, force: true });
    vi.unstubAllEnvs();
  });

  async function probe(path: string, headers: Record<string, string> = {}, method = 'GET') {
    const req = request({
      host,
      port,
      path,
      method,
      headers,
      agent: headers.Upgrade ? false : agent,
    });
    if (method === 'PUT') {
      req.write('first');
      req.end('last');
    } else req.end();
    const [res] = (await once(req, 'response')) as [IncomingMessage];
    return { res, body: await text(res), socket: req.socket, reused: req.reusedSocket };
  }

  it('selects only the simulation for a standalone server, regardless of Vite mode', async () => {
    expect(vite.config.mode).toBe('development');
    expect(JSON.parse(vite.config.define!.__RUN_MODE__)).toBe('mock');
    expect((await probe('/')).body).toContain(`<title>Curio·v${__APP_VERSION__}</title>`);
  });

  it('only serves local static resources, including on a reused connection', async () => {
    const first = await probe('/favicon.svg');
    expect(first.res.statusCode).toBe(200);
    expect(first.body).toContain('<svg');
    expect(first.res.headers.connection).toBe('keep-alive');
    const next = await probe('/favicon.svg', { Connection: 'close' });
    expect(next.reused).toBe(true);
    expect(next.socket).toBe(first.socket);
    expect(next.res.headers.connection).toBe('close');
  });

  it('never trusts public-domain data, forwarded headers, IP aliases, or foreign origins', async () => {
    const name = 'chat.example.org';
    writeFileSync(join(data, 'public-domains.json'), JSON.stringify({ domains: [name] }));
    for (const Host of [
      name,
      name + ':443',
      'sub.' + name,
      '192.168.1.10:' + port,
      'localhost',
      host + ':1',
    ]) {
      for (const path of [
        '/',
        '/@vite/client',
        '/favicon.svg',
        '/api/v1/settings',
        '/__curio/updates',
      ]) {
        expect((await probe(path, { Host })).res.statusCode).toBe(403);
      }
    }
    for (const field of [
      'Forwarded',
      'CF-Connecting-IP',
      'X-Curio-Remote',
      'X-Forwarded-Proto',
      'X-Forwarded-Host',
    ]) {
      expect((await probe('/', { [field]: '0' })).res.statusCode).toBe(403);
    }
    for (const Origin of ['https://' + name, 'null', 'http://127.0.0.1:1']) {
      const { res } = await probe('/', { Origin });
      expect(res.statusCode).toBe(403);
      expect(res.headers['access-control-allow-origin']).toBeUndefined();
    }
    expect(received).not.toHaveBeenCalled();
  });

  it('never forwards API cookies, uploads, compressed responses or SSE', async () => {
    expect(vite.config.server.proxy).toBeUndefined();
    for (const path of [
      '/api/v1/auth/session',
      '/api/v1/projects',
      '/api/v1/capabilities',
      '/api/compressed',
      '/api/truncated',
      '/api/v1/ws',
      '/__curio/updates',
    ]) {
      const { res, body } = await probe(path, { 'Accept-Encoding': 'gzip' });
      expect(res.statusCode).toBe(404);
      expect(res.headers['set-cookie']).toBeUndefined();
      expect(body).toBe('');
    }
    expect((await probe('/api/echo', {}, 'PUT')).res.statusCode).toBe(404);
    expect(received).not.toHaveBeenCalled();
  });

  it('rejects business upgrades and prohibits cross-site HMR', async () => {
    const valid = {
      Connection: 'Upgrade',
      Upgrade: 'websocket',
      Origin: 'http://' + host + ':' + port,
    };
    for (const [path, headers] of [
      ['/api/v1/ws', valid],
      ['/api/v1/ws', { ...valid, 'X-Curio-Remote': '0' }],
      ['/', { ...valid, Host: 'chat.example.org' }],
      ['/', { ...valid, Origin: 'null' }],
      ['/', { Connection: 'Upgrade', Upgrade: 'websocket' }],
    ] as const) {
      await expect(probe(path, headers)).rejects.toMatchObject({ code: 'ECONNRESET' });
    }
    expect(received).not.toHaveBeenCalled();
  });

  it('fails closed if the caller tries to expose Vite or preview a real bundle over HTTP', async () => {
    await expect(
      createViteServer({ server: { host: '0.0.0.0', watch: null, hmr: false } }),
    ).rejects.toThrow(/回环/);
    await expect(
      createViteServer({
        define: { __RUN_MODE__: JSON.stringify('development') },
        server: { watch: null, hmr: false },
      }),
    ).rejects.toThrow(/回环/);
    await expect(preview({ preview: { host: '127.0.0.1', port: 0 } })).rejects.toThrow(/HTTPS/);
  });
});
