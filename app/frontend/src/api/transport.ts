import { type CurioApiClient, RealHttpClient } from './http';
import { MockCurioServer } from './mock/mockServer';
import { type CurioWsClient, RealWsClient } from './ws';

export interface CurioTransport {
  api: CurioApiClient;
  ws: CurioWsClient;
}

let activeTransport: CurioTransport | null = null;

function shouldUseMock(): boolean {
  const flag = import.meta.env.VITE_USE_MOCK;
  return flag === 'true' || flag === '1';
}

function initTransport(): CurioTransport {
  if (activeTransport) return activeTransport;
  if (shouldUseMock()) {
    const mock = new MockCurioServer({ persist: true });
    activeTransport = {
      api: mock.api,
      ws: mock.ws,
    };
  } else {
    const api = new RealHttpClient();
    activeTransport = {
      api,
      ws: new RealWsClient(() => api.refreshSession()),
    };
  }
  return activeTransport;
}

export function getApiClient(): CurioApiClient {
  return initTransport().api;
}

export function getWsClient(): CurioWsClient {
  return initTransport().ws;
}

/**
 * 仅供单元测试注入隔离的通信实例，业务代码严禁调用
 */
export function setTransportForTest(transport: CurioTransport | null): void {
  activeTransport = transport;
}
