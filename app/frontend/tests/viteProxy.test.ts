// @vitest-environment node
import { once } from 'node:events';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { Agent, createServer, request, type IncomingMessage } from 'node:http';
import type { AddressInfo } from 'node:net';
import { buffer, text } from 'node:stream/consumers';
import { gzipSync, gunzipSync } from 'node:zlib';
import { createServer as createViteServer, type ViteDevServer } from 'vite';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';

describe('Vite API proxy', () => {
  const host = '127.0.0.1';
  const data = mkdtempSync(join(tmpdir(), 'curio-vite-'));
  const file = join(data, 'public-domains.json');
  const agent = new Agent({ keepAlive: true, maxSockets: 1 });
  const backend = createServer((req, res) => {
    res.setHeader('Connection', 'close, X-Upstream-Only');
    res.setHeader('Keep-Alive', 'timeout=1');
    res.setHeader('X-Upstream-Only', 'drop');
    res.setHeader('Set-Cookie', ['session=test; HttpOnly', 'theme=light']);
    res.setHeader('X-Host', req.headers.host!);
    res.setHeader('X-Remote', req.headers['x-curio-remote'] ?? 'missing');
    if (req.url === '/api/compressed') {
      const body = gzipSync('增量数据'.repeat(256));
      res.setHeader('Content-Encoding', 'gzip');
      res.setHeader('Vary', 'Accept-Encoding');
      res.setHeader('Cache-Control', 'no-store');
      res.setHeader('X-Curio-Branch-Sync', '1');
      res.setHeader('Content-Length', body.length);
      res.end(body);
    } else if (req.url === '/api/truncated') {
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
    vi.stubEnv('CURIOTREE_DATA', data);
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
    rmSync(data, { recursive: true, force: true });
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

  it('forwards encoded bytes, capability and private headers on a reusable socket', async () => {
    const req = request({
      host,
      port,
      path: '/api/compressed',
      agent,
      headers: { 'Accept-Encoding': 'gzip' },
    });
    req.end();
    const [res] = (await once(req, 'response')) as [IncomingMessage];
    const body = await buffer(res);
    expect(res.headers['content-encoding']).toBe('gzip');
    expect(res.headers['content-length']).toBe(String(body.length));
    expect(res.headers.vary).toBe('Accept-Encoding');
    expect(res.headers['cache-control']).toBe('no-store');
    expect(res.headers['x-curio-branch-sync']).toBe('1');
    expect(gunzipSync(body).toString()).toBe('增量数据'.repeat(256));
    expect((await get('/api/check', 'keep-alive')).socket).toBe(req.socket);
  });

  it('applies exact public hosts live, including revocation after a Vite cache hit', async () => {
    const name = 'chat.example.org';
    async function probe(domain: string, path = '/api/check', extra = {}) {
      const req = request({
        host,
        port,
        path,
        agent,
        headers: { Host: domain, 'X-Curio-Remote': '0', ...extra },
      });
      req.end();
      const [res] = (await once(req, 'response')) as [IncomingMessage];
      await text(res);
      return res;
    }
    expect((await probe(name)).statusCode).toBe(403);
    writeFileSync(file, JSON.stringify({ domains: [name] }));
    const res = await probe(name);
    expect(res.statusCode).toBe(200);
    expect(res.headers['x-host']).toBe(name);
    expect(res.headers['x-remote']).toBe('1');
    expect(vite.config.server.allowedHosts).toEqual([name]);
    expect((await probe(name.toUpperCase() + ':443', '/favicon.svg')).statusCode).toBe(200);
    for (const bad of ['sub.' + name, name + '.evil.test', name + ':8080']) {
      expect((await probe(bad)).statusCode).toBe(403);
    }
    expect((await probe(name, '/', { 'X-Forwarded-Proto': 'http' })).statusCode).toBe(403);
    expect((await probe('localhost', '/', { 'CF-Connecting-IP': '192.0.2.1' })).statusCode).toBe(
      403,
    );
    writeFileSync(file, JSON.stringify({ domains: ['other.example.org'] }));
    expect((await probe(name)).statusCode).toBe(403);
    expect((await probe(name, '/favicon.svg')).statusCode).toBe(403);
    expect((await probe('other.example.org')).statusCode).toBe(200);
    for (const invalid of ['{', '{"domains":[".example.org"]}', '{"domains":true}']) {
      writeFileSync(file, invalid);
      expect((await probe('other.example.org')).statusCode).toBe(403);
    }
    expect((await probe('localhost:5173')).statusCode).toBe(200);
    expect((await probe('192.168.1.10:5173')).statusCode).toBe(200);
  });

  it('checks upgrade hosts before forwarding the public host and remote flag', async () => {
    const name = 'chat.example.org';
    const upgrades: unknown[] = [];
    backend.on('upgrade', (req, socket) => {
      upgrades.push([req.headers.host, req.headers['x-curio-remote']]);
      socket.end('HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n');
    });
    async function upgrade() {
      const req = request({
        host,
        port,
        path: '/api/v1/ws',
        headers: { Host: name, Connection: 'Upgrade', Upgrade: 'websocket', 'X-Curio-Remote': '0' },
      });
      req.end();
      return once(req, 'response');
    }
    writeFileSync(file, JSON.stringify({ domains: [name] }));
    await upgrade();
    writeFileSync(file, JSON.stringify({ domains: [] }));
    await expect(upgrade()).rejects.toMatchObject({ code: 'ECONNRESET' });
    expect(upgrades).toEqual([[name, '1']]);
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
