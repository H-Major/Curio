import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MockCurioServer } from '@/api/mock/mockServer';
import { RealWsClient } from '@/api/ws';
import type { WsProof } from '@/types/ws';

const credentials: WsProof = {
  session_id: 'device-a',
  csrf_token: 'session-bound-token',
  library_id: 'library-a',
};
const ok = { type: 'auth.ok', library_id: credentials.library_id };
const changed = { type: 'capabilities.changed' } as const;
class Socket {
  static OPEN = 1;
  readyState = 1;
  close = vi.fn();
  send = vi.fn();
  onopen?: () => void;
  onmessage?: (evt: { data: string }) => void;
  onclose?: (evt: { code: number }) => void;

  constructor(readonly url: string) {
    sockets.push(this);
  }
  receive(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }
}
const sockets: Socket[] = [];

function setup() {
  const current = vi.fn<() => WsProof | null>(() => credentials);
  const revalidate = vi.fn(async () => true);
  const libraryChanged = vi.fn();
  const client = new RealWsClient({ current, revalidate, libraryChanged });
  const events = vi.fn();
  client.onEvent(events);
  return { client, current, revalidate, libraryChanged, events };
}

describe('会话与库绑定的实时客户端', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal('WebSocket', Socket);
    vi.stubGlobal('location', new URL('https://localhost:8000'));
    sockets.length = 0;
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('缺少任何认证项均不连接，确认前只发送认证帧，地址无票据', () => {
    const { client, current, events } = setup();
    for (const proof of [
      null,
      { ...credentials, library_id: '' },
      { ...credentials, csrf_token: '' },
      { ...credentials, session_id: '' },
    ]) {
      current.mockReturnValueOnce(proof);
      client.connect();
      expect(sockets).toHaveLength(0);
    }
    client.connect();
    client.subscribe(['a', 'b']);
    const socket = sockets[0];
    expect(socket.url).toBe('wss://' + location.host + '/api/v1/ws');
    socket.onopen?.();
    client.unsubscribe(['b']);
    expect(client.getState()).toBe('connecting');
    expect(socket.send).toHaveBeenCalledExactlyOnceWith(
      JSON.stringify({ type: 'auth', ...credentials }),
    );
    socket.receive({ ...ok, question_queue: 1, branch_viewing: 1 });
    expect(client.getState()).toBe('connected');
    expect(socket.send).toHaveBeenLastCalledWith(
      JSON.stringify({ type: 'subscribe', branch_ids: ['a'], question_queue: 1 }),
    );
    client.setViewing(['a']);
    expect(socket.send).toHaveBeenLastCalledWith(
      JSON.stringify({ type: 'branch.viewing', branch_ids: ['a'] }),
    );
    socket.receive({ type: 'subscribed', branch_ids: ['a', 'b'] });
    socket.receive({ type: 'run.delta', branch_id: 'b' });
    expect(events).toHaveBeenCalledExactlyOnceWith({ type: 'subscribed', branch_ids: ['a'] });
    client.disconnect();
  });

  it('拒绝确认前的事件，丢弃旧连接与换号后的帧', () => {
    const { client, current, events } = setup();
    client.connect();
    sockets[0].onopen?.();
    sockets[0].receive(changed);
    expect(client.getState()).toBe('disconnected');
    client.connect();
    sockets[1].onopen?.();
    sockets[1].receive(ok);
    sockets[0].receive(changed);
    expect(events).not.toHaveBeenCalled();
    sockets[1].receive(changed);
    expect(events).toHaveBeenCalledExactlyOnceWith(changed);
    current.mockReturnValue({ ...credentials, session_id: 'device-b' });
    sockets[1].receive(changed);
    expect(events).toHaveBeenCalledTimes(1);
    expect(client.getState()).toBe('disconnected');
  });

  it('认证确认超时会关闭连接', async () => {
    const { client } = setup();
    client.connect();
    sockets[0].onopen?.();
    await vi.advanceTimersByTimeAsync(5000);
    expect(sockets[0].close).toHaveBeenCalledOnce();
    sockets[0].receive(ok);
    expect(client.getState()).toBe('reconnecting');
    client.disconnect();
  });

  it.each(['localhost:8000', 'curio-dev.localhost:8100'])('本机 HTTP 使用同源 WS · %s', (host) => {
    vi.stubGlobal('location', new URL('http://' + host));
    const { client } = setup();
    client.connect();
    expect(sockets[0].url).toBe('ws://' + host + '/api/v1/ws');
    client.disconnect();
  });

  it('远程 HTTP 页面不发送任何身份信息', () => {
    vi.stubGlobal('location', new URL('http://service.example.invalid'));
    const { client } = setup();
    client.connect();
    expect(sockets).toHaveLength(0);
  });

  it.each([4401, 1006, 1012, 1013])('断开 %i 后重查会话，拒绝或换号均不重连', async (code) => {
    const { client, current, revalidate } = setup();
    client.connect();
    sockets[0].onclose?.({ code });
    revalidate.mockResolvedValueOnce(false);
    await vi.advanceTimersByTimeAsync(5000);
    expect(revalidate).toHaveBeenCalledExactlyOnceWith(code, credentials);
    expect(sockets).toHaveLength(1);
    client.connect();
    sockets[1].onclose?.({ code });
    revalidate.mockImplementationOnce(async () => {
      current.mockReturnValue({ ...credentials, session_id: 'other' });
      return true;
    });
    await vi.advanceTimersByTimeAsync(5000);
    expect(sockets).toHaveLength(2);
    expect(client.getState()).toBe('disconnected');
  });

  it('权限禁止只复核一次，换库或确认库不符必须清理', async () => {
    const { client, libraryChanged, revalidate } = setup();
    client.connect();
    sockets[0].onclose?.({ code: 4403 });
    await vi.advanceTimersByTimeAsync(5000);
    expect(revalidate).toHaveBeenCalledExactlyOnceWith(4403, credentials);
    expect(sockets).toHaveLength(1);
    client.connect();
    sockets[1].onopen?.();
    sockets[1].receive({ ...ok, library_id: 'wrong' });
    expect(libraryChanged).toHaveBeenCalledTimes(1);
    client.connect();
    sockets[2].onclose?.({ code: 4409 });
    expect(libraryChanged).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(5000);
    expect(sockets).toHaveLength(3);
    expect(client.getState()).toBe('disconnected');
  });

  it('重试前优先复核，重试中的网络失败退避后再核验', async () => {
    const { client, revalidate } = setup();
    client.connect();
    sockets[0].onclose?.({ code: 1006 });
    revalidate.mockRejectedValueOnce(new TypeError('offline'));
    await vi.advanceTimersByTimeAsync(600);
    expect(sockets).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1200);
    expect(revalidate).toHaveBeenCalledTimes(2);
    expect(sockets).toHaveLength(2);
    client.disconnect();
  });
});

it('隔离 Mock 仅确认可见分支，迟到的握手、订阅及换号消息无效', async () => {
  let proof: WsProof | null = null;
  const server = new MockCurioServer({ persist: false, wsProof: () => proof });
  const { ws } = server;
  const events = vi.fn();
  ws.onEvent(events);
  ws.connect();
  expect(ws.getState()).toBe('disconnected');
  const library_id = (await server.api.listProjects()).library_id;
  proof = { ...credentials, library_id };
  ws.connect();
  ws.disconnect();
  await Promise.resolve();
  expect(ws.getState()).toBe('disconnected');
  const branch = Object.keys(server.state.branches)[0];
  ws.connect();
  ws.subscribe(['unknown', branch]);
  await Promise.resolve();
  expect(events).toHaveBeenCalledExactlyOnceWith({ type: 'subscribed', branch_ids: [branch] });
  ws.subscribe(['missing']);
  proof = { ...proof, session_id: 'other' };
  await Promise.resolve();
  server.emitRawWsEvent(changed);
  expect(ws.getState()).toBe('disconnected');
  expect(events).toHaveBeenCalledTimes(1);
  server.clearAllTimers();
});
