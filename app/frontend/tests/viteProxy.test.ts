// @vitest-environment node
import { once } from 'node:events';
import { Agent, createServer, request, type IncomingMessage } from 'node:http';
import type { AddressInfo } from 'node:net';
import { text } from 'node:stream/consumers';
import { createServer as createViteServer, type ViteDevServer } from 'vite';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';

describe('Vite API proxy', () => {
  const host = '127.0.0.1';
  const agent = new Agent({ keepAlive: true, maxSockets: 1 });
  const backend = createServer((req, res) => {
    res.setHeader('Connection', 'close, X-Upstream-Only');
    res.setHeader('Keep-Alive', 'timeout=1');
    res.setHeader('X-Upstream-Only', 'drop');
    res.setHeader('Set-Cookie', ['session=test; HttpOnly', 'theme=light']);
    res.setHeader('X-Remote', req.headers['x-curio-remote'] ?? 'missing');
    if (req.url === '/api/truncated') {
      res.setHeader('Content-Length', 100);
      res.end('incomplete');
    } else if (req.method === 'PUT') {
      req.pipe(res);
    } else {
      res.end(req.url);
    }
  });
  let vite: ViteDevServer;
  let port: number;

  beforeAll(async () => {
    backend.listen(0, host);
    await once(backend, 'listening');
    vi.stubEnv('CURIOTREE_PORT', String((backend.address() as AddressInfo).port));
    vite = await createViteServer({
      server: { hmr: false, watch: null },
      optimizeDeps: { noDiscovery: true },
    });
    const server = vite.httpServer!;
    server.listen(0, host);
    await once(server, 'listening');
    port = (server.address() as AddressInfo).port;
  });

  afterAll(async () => {
    agent.destroy();
    await vite?.close();
    backend.close();
    vi.unstubAllEnvs();
  });

  async function get(path: string, connection: string) {
    const req = request({
      host,
      port,
      path,
      agent,
      headers: { connection, 'X-Curio-Remote': '1' },
    });
    req.end();
    const [res] = (await once(req, 'response')) as [IncomingMessage];
    expect(await text(res)).toBe(path);
    return { headers: res.headers, socket: req.socket, reused: req.reusedSocket };
  }

  it('reuses the client socket across short-lived upstream requests', async () => {
    const first = await get('/api/v1/projects', 'keep-alive, X-Client-Only');
    expect(first.headers.connection).toBe('keep-alive');
    expect(first.headers['keep-alive']).toBe('timeout=60');
    expect(first.headers['x-upstream-only']).toBeUndefined();
    expect(first.headers['set-cookie']).toEqual(['session=test; HttpOnly', 'theme=light']);
    expect(first.headers['x-remote']).toBe('0');

    const second = await get('/api/v1/capabilities', 'keep-alive');
    expect(second.reused).toBe(true);
    expect(second.socket).toBe(first.socket);
    expect(second.headers.connection).toBe('keep-alive');
  });

  it('honors an explicit client close', async () => {
    const { headers } = await get('/api/v1/projects', 'close');
    expect(headers.connection).toBe('close');
    expect(headers['keep-alive']).toBeUndefined();
  });

  it('streams the first upload chunk back before the client finishes sending', async () => {
    const req = request({ host, port, agent, method: 'PUT', path: '/api/echo' });
    req.write('first');
    const [res] = (await once(req, 'response')) as [IncomingMessage];
    let body = '';
    for await (const chunk of res) {
      body += chunk;
      if (body === 'first') req.end('last');
    }
    expect(body).toBe('firstlast');
    expect(res.headers.connection).toBe('keep-alive');
  });

  it('discards the client socket when the upstream body is truncated', async () => {
    await expect(get('/api/truncated', 'keep-alive')).rejects.toMatchObject({ code: 'ECONNRESET' });
    const next = await get('/api/v1/projects', 'keep-alive');
    expect(next.reused).toBe(false);
  });
});
