import { type CurioApiClient, RealHttpClient } from './http';
import { type CurioWsClient, RealWsClient } from './ws';
import { useAuthStore } from '@/stores/auth';
import { reloadLibrary } from '@/lib/workspaceAccess';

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
    ws: new RealWsClient({
      current() {
        const view = useAuthStore().client.view;
        if (view?.state !== 'authenticated' || !api.libraryId) return null;
        return {
          session_id: view.session.id,
          csrf_token: view.csrf_token,
          library_id: api.libraryId,
        };
      },
      async revalidate(code, previous) {
        const auth = useAuthStore().client;
        const next = await auth.check();
        if (code === 4403 || next.state === 'anonymous' || next.session.id !== previous.session_id)
          return false;
        if (next.state === 'refresh_required') {
          if (document.hidden) return false;
          await auth.refresh();
        }
        return true;
      },
      libraryChanged: reloadLibrary,
    }),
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
