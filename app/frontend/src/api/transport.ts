import { type CurioApiClient, RealHttpClient } from './http';
import { type CurioWsClient, RealWsClient } from './ws';
import { initialSidebarHint } from '@/composables/useSidebarLists';
import { useAuthStore } from '@/stores/auth';
import { bindTransport, reloadLibrary } from '@/lib/workspaceAccess';

export interface CurioTransport {
  api: CurioApiClient;
  ws: CurioWsClient;
}

let activeTransport: CurioTransport | null = null;

function initTransport(): CurioTransport {
  if (activeTransport) return activeTransport;
  const auth = useAuthStore();
  const api = new RealHttpClient('/api/v1', auth.client);
  activeTransport = {
    api,
    ws: new RealWsClient({
      current() {
        const view = auth.view;
        if (view?.state !== 'authenticated' || !api.libraryId) return null;
        return {
          session_id: view.session.id,
          csrf_token: view.csrf_token,
          library_id: api.libraryId,
        };
      },
      async revalidate(code, previous) {
        await auth.check();
        const next = auth.view;
        if (auth.failed) throw new Error('无法验证登录状态');
        return (
          !auth.masked &&
          code !== 4403 &&
          next?.state === 'authenticated' &&
          next.session.id === previous.session_id &&
          api.libraryId === previous.library_id
        );
      },
      libraryChanged: reloadLibrary,
    }),
  };
  const ws = activeTransport.ws;
  bindTransport(() => {
    api.close();
    ws.disconnect();
  });
  return activeTransport;
}

export function getApiClient(): CurioApiClient {
  return initTransport().api;
}

// The authenticated shell can have the client before it has the view chunks.
// Hand these reads to the stores once, without caching any response globally.
export function startWorkspaceReads() {
  const api = getApiClient();
  const started = performance.now();
  const directory = api.listProjects('active', initialSidebarHint());
  const settings = api.getPersonalSettings();
  const capabilities = api.getAccountCapabilities();
  void Promise.allSettled([directory, settings, capabilities]);
  return { started, directory, settings, capabilities };
}
export type WorkspaceReads = ReturnType<typeof startWorkspaceReads>;

export function getWsClient(): CurioWsClient {
  return initTransport().ws;
}

/** 仅供隔离的开发入口和单元测试注入，生产构建没有调用方。 */
export function setTransportForTest(transport: CurioTransport | null): void {
  activeTransport = transport;
}
