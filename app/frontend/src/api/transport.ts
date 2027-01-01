import { getActivePinia, type Pinia } from 'pinia';
import { type CurioApiClient, RealHttpClient } from './http';
import { type CurioWsClient, RealWsClient } from './ws';
import { initialSidebarHint } from '@/composables/useSidebarLists';
import { useAuthStore } from '@/stores/auth';
import { bindTransport, reloadLibrary } from '@/lib/workspaceAccess';

export interface CurioTransport {
  api: CurioApiClient;
  ws: CurioWsClient;
}

const transports = new WeakMap<Pinia, CurioTransport>();

function initTransport(pinia = getActivePinia()): CurioTransport {
  if (!pinia) throw new Error('工作区尚未就绪');
  const previous = transports.get(pinia);
  if (previous) return previous;
  const auth = useAuthStore(pinia);
  const api = new RealHttpClient('/api/v1', auth.client);
  const activeTransport = {
    api,
    ws: new RealWsClient(
      {
        current() {
          const view = auth.view;
          if (view?.state !== 'authenticated' || !api.libraryId) return null;
          return {
            session_id: view.session.id,
            csrf_token: view.csrf_token,
            library_id: api.libraryId,
            ...(view.entry === 'local' && { machine_activity: 1 as const }),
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
        libraryChanged: () => reloadLibrary(pinia),
      },
      auth.client.endpoint,
    ),
  };
  const ws = activeTransport.ws;
  bindTransport(() => {
    api.close();
    ws.disconnect();
  }, pinia);
  transports.set(pinia, activeTransport);
  return activeTransport;
}

export function getApiClient(pinia = getActivePinia()): CurioApiClient {
  return initTransport(pinia).api;
}

// The authenticated shell can have the client before it has the view chunks.
// Hand these reads to the stores once, without caching any response globally.
export function startWorkspaceReads(pinia = getActivePinia()) {
  const api = getApiClient(pinia);
  const started = performance.now();
  const directory = api.listProjects('active', initialSidebarHint(pinia));
  const settings = api.getPersonalSettings();
  const capabilities = api.getAccountCapabilities();
  void Promise.allSettled([directory, settings, capabilities]);
  return { started, directory, settings, capabilities };
}
export type WorkspaceReads = ReturnType<typeof startWorkspaceReads>;

export function getWsClient(pinia = getActivePinia()): CurioWsClient {
  return initTransport(pinia).ws;
}

/** 隔离入口在初始化 Store 前为自己的 Pinia 注入内存传输层。 */
export function setIsolatedTransport(
  transport: CurioTransport | null,
  pinia = getActivePinia(),
): void {
  if (!pinia) return;
  if (transport) transports.set(pinia, transport);
  else transports.delete(pinia);
}

export const setTransportForTest = setIsolatedTransport;
