import { type CurioApiClient, RealHttpClient } from './http';
import { type CurioWsClient, RealWsClient } from './ws';

export interface CurioTransport {
  api: CurioApiClient;
  ws: CurioWsClient;
}

let activeTransport: CurioTransport | null = null;

function initTransport(): CurioTransport {
  if (activeTransport) return activeTransport;
  const api = new RealHttpClient();
  activeTransport = {
    api,
    ws: new RealWsClient(() => api.refreshSession()),
  };
  return activeTransport;
}

export function getApiClient(): CurioApiClient {
  return initTransport().api;
}

export function getWsClient(): CurioWsClient {
  return initTransport().ws;
}

/** 仅供隔离的开发入口和单元测试注入，生产构建没有调用方。 */
export function setTransportForTest(transport: CurioTransport | null): void {
  activeTransport = transport;
}
